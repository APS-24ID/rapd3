"""The sample sheet: read, checked, saved and downloaded (sample sheet note, section 6).

Every workbook here is made by the tests, of invented names.
"""

import base64
import io
import zipfile
from datetime import date

import pytest
from fastapi.testclient import TestClient
from openpyxl import Workbook, load_workbook

from rapd3.hub import sheet
from rapd3.hub.api import make_app
from rapd3.hub.errors import BadSettings, Conflict, NotFound
from rapd3.hub.hub import Hub
from rapd3.hub.models import Change
from rapd3.hub.sheet import Draft, Puck, Row, SampleRow
from rapd3.hub.store import open_store
from rapd3.ids import new_id

ME = {"kind": "person", "id": "u1"}


@pytest.fixture
def hub():
    store = open_store()
    yield Hub(store)
    store.close()


@pytest.fixture
def gid(hub):
    return hub.records.create("group", {"group_name": "Example"}, by=ME).id


def draft(projects=(), pucks=(), **kw) -> Draft:
    """`projects`: dicts of values. `pucks`: (name, {position: values})."""
    return Draft(
        projects=[Row(values=p, id=i) for i, p in map(_split, projects)],
        pucks=[
            Puck(
                name=name,
                samples=[
                    SampleRow(position=n, values=v, id=i)
                    for n, (i, v) in ((n, _split(s)) for n, s in samples.items())
                ],
            )
            for name, samples in pucks
        ],
        **kw,
    )


def _split(values: dict):
    return values.get("id"), {k: v for k, v in values.items() if k != "id"}


def one(name="lyso_1", project="lysozyme", **kw) -> dict:
    return {"sample_name": name, "project_name": project, "experiment_mode": "auto"} | kw


LYSO = {"project_name": "lysozyme"}


def save(hub, gid, d, **kw):
    return hub.entry.save(gid, d, hub.entry.check(gid, d).fingerprint, by=ME, **kw).plan


def errors(plan) -> list[tuple]:
    return [(p.where, p.field, p.message) for p in plan.problems if p.level == "error"]


def samples(hub, **kw) -> dict:
    return {s.values["sample_name"]: s for s in hub.records.find("sample", **kw)}


def did(plan) -> set:
    return {(i.name, i.action) for i in plan.items if i.kind == "sample"}


def change(content: bytes, edits: dict) -> bytes:
    """A sheet with some cells typed over: {(tab, cell): value}."""
    book = load_workbook(io.BytesIO(content))
    for (tab, cell), value in edits.items():
        book[tab][cell] = value
    out = io.BytesIO()
    book.save(out)
    return out.getvalue()


# Reading


def test_a_blank_sheet_holds_nothing(hub, gid):
    found = sheet.read(sheet.write())
    assert found.version == "1.3" and not found.projects and not found.ignored
    assert len(found.pucks) == 7 and all(p.name is None for p in found.pucks)
    plan = hub.entry.check(gid, found)
    assert not plan.items and not plan.problems and plan.left_out == 0


def test_a_filled_sheet_is_read_by_its_headings():
    content = change(
        sheet.write(),
        {
            ("Projects", "A3"): "lysozyme",
            ("Projects", "R3"): "1E10, 2ABC",
            ("Puck1", "A2"): "abc-1",
            ("Puck1", "C4"): "lyso_1",
            ("Puck1", "E4"): "lysozyme",
        },
    )
    found = sheet.read(content)
    (project,) = found.projects
    assert project.row == 3 and project.values["pdbs"] == "1E10, 2ABC"
    assert found.pucks[0].name == "abc-1" and found.columns["Puck1"]["sample_name"] == "C"
    assert [(s.position, s.row) for s in found.pucks[0].samples if s.values["sample_name"]] == [
        (3, 4)
    ]


@pytest.mark.parametrize(("version", "read"), [("1.0.0", "1.0.0"), (1.2, "1.2"), (None, None)])
def test_older_sheets_are_read(hub, gid, version, read):
    book = Workbook()
    projects = book.active
    projects.title = "Projects"
    projects.append(["Data Collection Related Information"])
    projects.append(["project_name", "Pdbs", "Colour"])
    projects.append(["lysozyme", "1ABC", "red"])
    puck = book.create_sheet("P1")
    puck.append(["puck_name", "puck_pos", "sample_name", "experiment_mode", "project_name"])
    puck.append(["ABC1", 1, 171, "manual", "lysozyme"])
    lists = book.create_sheet("Sheet2")
    lists["A2"], lists["A3"] = "version", version
    out = io.BytesIO()
    book.save(out)
    found = sheet.read(out.getvalue())
    assert found.version == read and found.ignored == ["Projects: Colour"]
    assert found.projects[0].values == {"project_name": "lysozyme", "pdbs": "1ABC"}
    # A column the sheet has not got is not given; a name that is a number is a name
    assert "ligand" not in found.pucks[0].samples[0].values
    assert found.pucks[0].samples[0].values["sample_name"] == "171"
    said = [p.message for p in hub.entry.check(gid, found).problems if p.level == "warning"]
    assert "not kept: Projects: Colour" in said
    assert any("no version" in s for s in said) == (version is None)


def test_what_excel_changed_by_itself_is_an_error(hub, gid):
    content = change(
        sheet.write(),
        {
            ("Projects", "A3"): "lysozyme",
            ("Projects", "R3"): 1e10,
            ("Projects", "Q3"): 4,
            ("Puck1", "A2"): "ABC1",
            ("Puck1", "C2"): date(2026, 3, 4),
            ("Puck1", "E2"): "lysozyme",
        },
    )
    plan = hub.entry.check(gid, sheet.read(content))
    found = {(p.tab, p.cell): p for p in plan.problems if p.level == "error"}
    assert "number" in found["Projects", "R3"].message
    assert found["Projects", "R3"].read == "10000000000"
    assert "ligand" in found["Projects", "Q3"].message
    assert "date" in found["Puck1", "C2"].message and found["Puck1", "C2"].read == "2026-03-04"
    assert plan.left_out == 2


def test_what_is_not_a_sheet_is_refused(monkeypatch):
    other = io.BytesIO()
    Workbook().save(other)
    for content, said in (
        (b"hello", "not an .xlsx"),
        (b"\xd0\xcf\x11\xe0" + b"x" * 100, "old .xls"),
        (other.getvalue(), "not a sample sheet"),
        (change(sheet.write(), {("Sheet2", "A3"): 2.0}), "version 2"),
    ):
        with pytest.raises(BadSettings, match=said):
            sheet.read(content)
    monkeypatch.setattr(sheet, "UNPACKED", 1000)
    with pytest.raises(BadSettings, match="unpacked"):
        sheet.read(sheet.write())


def test_a_sheet_with_an_entity_bomb_is_refused():
    out = io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(sheet.write())) as was, zipfile.ZipFile(out, "w") as z:
        for name in was.namelist():
            content = was.read(name)
            if name == "xl/workbook.xml":
                bomb = b'<!DOCTYPE x [<!ENTITY a "aaaa"><!ENTITY b "&a;&a;">]>'
                start = content.index(b"<workbook")
                content = content[:start] + bomb + content[start:]
            z.writestr(name, content)
    with pytest.raises(BadSettings, match="cannot|can be read"):
        sheet.read(out.getvalue())


# Checking


def test_checking_writes_nothing_and_saving_writes_what_was_checked(hub, gid):
    head = hub.event_head()
    d = draft([LYSO | {"min_res": 2.5}], [("abc 1", {1: one(), 4: one("lyso_2", ligand="nag")})])
    plan = hub.entry.check(gid, d)
    assert hub.event_head() == head and not plan.errors
    assert [i.action for i in plan.items] == ["create"] * 3
    hub.entry.save(gid, d, plan.fingerprint, by=ME)
    made = samples(hub)
    assert made["lyso_2"].values["puck_name"] == "ABC_1"
    assert made["lyso_2"].values["puck_pos"] == "4" and made["lyso_2"].values["ligand"] == "NAG"
    (project,) = hub.records.find("project")
    assert made["lyso_1"].values["project_id"] == project.id
    assert project.values["min_res"] == 2.5


def test_a_plan_that_has_changed_is_not_saved(hub, gid):
    d = draft([LYSO])
    plan = hub.entry.check(gid, d)
    hub.records.create("project", LYSO | {"group_id": gid}, by=ME)
    with pytest.raises(Conflict, match="check it again"):
        hub.entry.save(gid, d, plan.fingerprint, by=ME)


@pytest.mark.parametrize(
    ("values", "field", "said"),
    [
        ({"collection_energy": 1.0}, "collection_energy", "wavelength"),
        ({"collection_energy": "high"}, "collection_energy", "number"),
        ({"spacegroup": "P7"}, "spacegroup", "space group"),
        ({"element": "Xx"}, "element", "element"),
        ({"min_res": -1}, "min_res", "resolution"),
        ({"min_res": "nan"}, "min_res", "resolution"),
        ({"collection_type": "Odd"}, "collection_type", "Native"),
        ({"pdbs": "1ABC, lyso"}, "pdbs", "lyso"),
        ({"protein_seq": "MKV-1"}, "protein_seq", "one letter"),
        ({"unit_cell.a": 78, "unit_cell.b": 78}, "unit_cell.c", "also needs"),
        ({"unit_cell.a": "nan"}, "unit_cell.a", "between"),
        (
            {"spacegroup": "P321", "unit_cell.a": 9, "unit_cell.b": 9, "unit_cell.c": 9}
            | {"unit_cell.gamma": 90},
            "unit_cell.gamma",
            "needs 120",
        ),
    ],
)
def test_a_projects_values_must_make_sense(hub, gid, values, field, said):
    plan = hub.entry.check(gid, draft([LYSO | values], [("A", {1: one()})]))
    found = errors(plan)
    assert (found[0][0], found[0][1]) == ("projects/0", field) and said in found[0][2]
    # and its samples wait for it
    assert found[-1][0] == "pucks/0/0" and plan.left_out == 2 and not plan.items


def test_a_projects_values_are_kept_in_one_form(hub, gid):
    given = {
        "collection_type": "Native",
        "collection_strategy": "Multiple point",
        "spacegroup": "H3",
        "element": "SE",
        "pdbs": "1abc;2ABC",
        "protein_seq": ">one\nMK\nV\n>two\nGG*",
        "unit_cell.a": 80,
        "unit_cell.b": "80",
        "unit_cell.c": 37.25,
    }
    plan = save(hub, gid, draft([LYSO | given]))
    assert any("taken from the space group R3" in p.message for p in plan.problems)
    values = hub.records.find("project")[0].values
    assert values["collection_type"] == "NATIVE"
    assert values["collection_strategy"] == "MULTIPLE POINT"
    assert (values["spacegroup"], values["element"]) == ("R3", "Se")
    assert values["pdbs"] == ["1ABC", "2ABC"] and values["protein_seq"] == ["MKV", "GG"]
    assert values["unit_cell"] == {
        "a": 80,
        "b": 80,
        "c": 37.25,
        "alpha": 90,
        "beta": 90,
        "gamma": 120,
    }


def test_a_samples_values_must_make_sense(hub, gid):
    rows = {
        1: one("lyso 1"),
        2: one("ok_1", "lysozime"),
        3: one("ok_2", experiment_mode="fast"),
        4: one("ok_3", sample_priority=0),
        5: one("ok_4"),
        6: one("ok_4"),
        7: {"comments": "whose?"},
        8: {"sample_name": "Empty", "comments": "dropped"},
        9: one("ok_5", None),
        17: one("ok_6"),
    }
    plan = hub.entry.check(gid, draft([LYSO], [("A", rows)]))
    found = {where.rpartition("/")[2]: said for where, _, said in errors(plan)}
    assert set(found) == {"0", "1", "2", "3", "5", "6", "8", "9"}
    assert "lyso_1?" in found["0"] and "Did you mean lysozyme?" in found["1"]
    assert "position 5 of A" in found["5"] and "16 positions" in found["9"]
    assert did(plan) == {("ok_4", "create")}


def test_a_pucks_name_must_be_there_and_be_its_own(hub, gid):
    pucks = [("", {1: one("a")}), ("A", {1: one("b")}), ("a", {1: one("c")}), ("A/1", {})]
    plan = hub.entry.check(gid, draft([LYSO], pucks))
    assert [(w, f) for w, f, _ in errors(plan)] == [(f"pucks/{n}", "puck_name") for n in (0, 2, 3)]
    assert plan.left_out == 2


def test_good_rows_are_saved_alone_only_if_asked(hub, gid):
    d = draft([LYSO], [("A", {1: one(), 2: one("bad name")})])
    with pytest.raises(BadSettings, match="1 problems"):
        save(hub, gid, d)
    assert not hub.records.find("project")
    save(hub, gid, d, leave_out=True)
    assert set(samples(hub)) == {"lyso_1"}


# Matching, and uploading again


def test_the_same_again_writes_nothing_and_a_typed_blank_leaves_a_value(hub, gid):
    d = draft([LYSO | {"ligand": "NAG"}], [("A", {1: one(comments="thin")})])
    save(hub, gid, d)
    head = hub.event_head()
    blank = draft([LYSO | {"ligand": None}], [("A", {1: one(comments=None)})])
    for again in (d, blank):
        assert {i.action for i in save(hub, gid, again).items} == {"same"}
    assert hub.event_head() == head


def test_several_projects_of_a_name_need_an_id(hub, gid):
    ids = [hub.records.create("project", LYSO | {"group_id": gid}, by=ME).id for _ in "ab"]
    plan = hub.entry.check(gid, draft([LYSO], [("A", {1: one()})]))
    assert [w for w, _, _ in errors(plan)] == ["projects/0", "pucks/0/0"]
    plan = save(hub, gid, draft([LYSO | {"id": ids[1]}], [("A", {1: one()})]))
    assert samples(hub)["lyso_1"].values["project_id"] == ids[1]


def test_another_groups_records_are_not_found_nor_told_of(hub, gid):
    other = hub.records.create("group", {"group_name": "Others"}, by=ME).id
    theirs = hub.records.create("project", {"project_name": "secret", "group_id": other}, by=ME)
    plan = hub.entry.check(gid, draft([LYSO | {"id": theirs.id}], [("A", {1: one("a", "secret")})]))
    assert plan.errors == 2 and "secret" not in str(errors(plan))
    assert plan.names == {}
    with pytest.raises(BadSettings, match="another group"):
        hub.entry.check(gid, draft([LYSO], group_id=other))
    with pytest.raises(NotFound):
        hub.entry.check(new_id(), draft([LYSO]))


def test_correcting_a_puck_moves_adds_and_retires(hub, gid):
    save(hub, gid, draft([LYSO], [("A", {1: one("a"), 2: one("b"), 3: one("c")})]))
    was = samples(hub)
    plan = save(hub, gid, draft([], [("A", {2: one("a"), 3: one("d")})]))
    assert plan.pucks[0].filling == "same"
    assert did(plan) == {("a", "change"), ("d", "create"), ("b", "retire"), ("c", "retire")}
    now = samples(hub)
    assert set(now) == {"a", "d"} and now["a"].id == was["a"].id
    assert now["a"].values["puck_pos"] == "2"


def test_a_sample_can_be_kept_though_not_listed(hub, gid):
    save(hub, gid, draft([LYSO], [("A", {1: one("a"), 2: one("b")})]))
    d = draft([], [("A", {1: one("a")})])
    d.pucks[0].keep = [samples(hub)["b"].id]
    assert did(save(hub, gid, d)) == {("a", "same")} and set(samples(hub)) == {"a", "b"}


def test_a_sample_with_data_is_never_retired(hub, gid):
    save(hub, gid, draft([LYSO], [("A", {1: one("a"), 2: one("b"), 3: one("c")})]))
    was = samples(hub)
    hub.add_dataset(storage="d", key="/a", meta={"sample_id": was["a"].id})
    hub.records.edit("sample", was["b"].id, {"status": "SCREENED"}, by=ME)
    d = draft([], [("A", {2: one("d")})])
    d.pucks[0].filling = "same"
    plan = hub.entry.check(gid, d)
    assert [w for w, _, said in errors(plan) if "holds b, which stays" in said] == ["pucks/0/0"]
    d.pucks[0].samples = []
    plan = save(hub, gid, d)
    assert did(plan) == {("c", "retire")} and set(samples(hub)) == {"a", "b"}
    assert sum("it has data" in p.message for p in plan.problems) == 2


def test_data_that_came_after_the_check_stops_the_save(hub, gid):
    save(hub, gid, draft([LYSO], [("A", {1: one("a"), 2: one("b")})]))
    d = draft([], [("A", {1: one("a")})])
    d.pucks[0].filling = "same"
    plan = hub.entry.check(gid, d)
    assert ("b", "retire") in did(plan)
    hub.add_dataset(storage="d", key="/b", meta={"sample_id": samples(hub)["b"].id})
    with pytest.raises(Conflict):
        hub.entry.save(gid, d, plan.fingerprint, by=ME)
    assert set(samples(hub)) == {"a", "b"}


def test_a_puck_with_data_is_taken_as_filled_again(hub, gid):
    save(hub, gid, draft([LYSO], [("A", {1: one("a"), 2: one("b")})]))
    was = samples(hub)
    hub.add_dataset(storage="d", key="/a", meta={"sample_id": was["a"].id})
    plan = save(hub, gid, draft([], [("A", {1: one("a"), 2: one("c")})]))
    assert plan.pucks[0].suggested == "new" and plan.pucks[0].with_data == 1
    assert any("choose the present filling" in p.message for p in plan.problems)
    assert did(plan) >= {("a", "set_aside"), ("b", "set_aside"), ("a", "create"), ("c", "create")}
    old = hub.records.get("sample", was["a"].id)
    assert old.values["current"] is False and old.retired is None


def test_a_row_with_an_error_does_not_cost_the_sample_at_its_position(hub, gid):
    save(hub, gid, draft([LYSO], [("A", {1: one("a"), 2: one("b")})]))
    d = draft([], [("A", {1: one("bad name"), 2: one("a")})])
    plan = save(hub, gid, d, leave_out=True)
    # a would move to 2, where b was, and b goes: neither depends on the bad row
    assert did(plan) == {("a", "change"), ("b", "retire")}
    d = draft([], [("A", {2: one("bad name")})])
    plan = save(hub, gid, d, leave_out=True)
    assert did(plan) == set() and set(samples(hub)) == {"a"}


def test_samples_change_places_only_together(hub, gid):
    save(hub, gid, draft([LYSO], [("A", {1: one("a"), 2: one("b")})]))
    swap = draft([], [("A", {1: one("b"), 2: one("a", ligand="x" * 300)})])
    plan = hub.entry.check(gid, swap)
    assert plan.errors == 2 and not plan.items  # b cannot go where a has to stay
    save(hub, gid, draft([], [("A", {1: one("b"), 2: one("a")})]))
    assert samples(hub)["b"].values["puck_pos"] == "1"


def test_fields_a_feed_keeps_are_reported_and_the_rest_saved(hub, gid):
    pid = new_id()
    feed = {"group_id": gid, "project_name": "lysozyme", "min_res": 2.0}
    group = hub.records.feed("site", "group", new_id(), {"group_name": "Fed"})
    hub.records.feed("site", "project", pid, feed | {"group_id": group.id})
    d = draft([LYSO | {"min_res": 3, "ligand": "NAG"}])
    plan = save(hub, group.id, d)
    assert any(p.field == "min_res" and "kept by site" in p.message for p in plan.problems)
    values = hub.records.get("project", pid).values
    assert values["min_res"] == 2.0 and values["ligand"] == "NAG"


def test_samples_can_be_put_in_a_session(hub, gid):
    session = hub.records.create("session", {"group_id": gid}, by=ME)
    save(hub, gid, draft([LYSO], [("A", {1: one()})], session_id=session.id))
    assert samples(hub)["lyso_1"].values["session_ids"] == [session.id]
    with pytest.raises(NotFound):
        hub.entry.check(gid, draft([LYSO], session_id=new_id()))


def test_a_sample_without_a_position_is_reported(hub, gid):
    content = change(
        sheet.write(),
        {
            ("Projects", "A3"): "lysozyme",
            ("Puck1", "A2"): "A",
            ("Puck1", "B3"): None,
            ("Puck1", "C3"): "a",
            ("Puck1", "E3"): "lysozyme",
        },
    )
    plan = hub.entry.check(gid, sheet.read(content))
    assert [(p.cell, p.message) for p in plan.problems if p.level == "error"] == [
        ("B3", "a sample needs a position")
    ]


def test_a_sample_no_sheet_can_show_is_not_retired_for_being_absent(hub, gid):
    save(hub, gid, draft([LYSO], [("A", {1: one("a")})]))
    pid = hub.records.find("project")[0].id
    for name, position in (("twin", "1"), ("odd", "x")):
        values = {"group_id": gid, "sample_name": name, "project_id": pid}
        hub.records.create("sample", values | {"puck_name": "A", "puck_pos": position}, by=ME)
    plan = save(hub, gid, draft([], [("A", {1: one("a", None)})]))  # a typed blank clears nothing
    assert did(plan) == {("a", "same")} and set(samples(hub)) == {"a", "twin", "odd"}


# Downloading


def filled(hub, gid) -> bytes:
    project = LYSO | {
        "min_res": 2.55,
        "spacegroup": "P43212",
        "ligand": "NAG",
        "pdbs": "1E10",
        "comments": "=1+1",
        "unit_cell.a": 78.123,
        "unit_cell.b": 78.123,
        "unit_cell.c": 37.0,
    }
    pucks = [("A", {1: one("a", conditions="8% PEG"), 2: one("b")}), ("B", {5: one("c")})]
    save(hub, gid, draft([project], pucks))
    return hub.entry.download(gid)


def test_a_downloaded_sheet_uploaded_again_changes_nothing(hub, gid):
    content = filled(hub, gid)
    found = sheet.read(content)
    assert found.taken and found.projects[0].id and found.projects[0].values["comments"] == "=1+1"
    assert found.projects[0].values["unit_cell.a"] == 78.123
    plan = hub.entry.check(gid, found)
    assert not plan.errors and {i.action for i in plan.items} == {"same"}
    assert len(plan.items) == 4
    book = load_workbook(io.BytesIO(content))
    assert book["rapd3"].sheet_state == "hidden" and book["rapd3"]["A2"].value is None
    assert book["A"]["A3"].value.startswith("=")  # the puck's name fills itself in


def test_ids_are_believed_only_in_a_sheet_from_rapd3():
    cells = {("Projects", "A3"): "lysozyme", ("Projects", "AA3"): new_id()}
    assert sheet.read(change(sheet.write(), cells)).projects[0].id is None


def test_a_downloaded_sheets_edits_are_known_by_id(hub, gid):
    was = None
    content = filled(hub, gid)
    was = samples(hub)
    edited = change(
        content,
        {
            ("Projects", "A3"): "HEWL",  # renamed
            ("Projects", "Q3"): None,  # cleared
            ("A", "C2"): "a_renamed",
            ("A", "E2"): "HEWL",
            ("A", "I2"): None,
        },
    )
    plan = save(hub, gid, sheet.read(edited))
    (project,) = hub.records.find("project")
    assert project.values["project_name"] == "HEWL" and project.values.get("ligand") is None
    assert project.values["min_res"] == 2.55
    now = samples(hub)
    assert now["a_renamed"].id == was["a"].id and now["a_renamed"].values["conditions"] is None
    assert {i.action for i in plan.items} == {"change", "same"}


def test_a_sample_moved_to_another_puck_by_its_id_is_not_retired(hub, gid):
    found = sheet.read(filled(hub, gid))
    a, b = (next(p for p in found.pucks if p.name == n) for n in "AB")
    moved = a.samples.pop(1)
    b.samples = [s for s in b.samples if s.position != 2] + [moved]
    was = samples(hub)["b"].id
    plan = save(hub, gid, found)
    assert did(plan) == {("a", "same"), ("b", "change"), ("c", "same")}
    assert samples(hub)["b"].id == was and samples(hub)["b"].values["puck_name"] == "B"


def test_what_both_changed_since_the_download_is_asked_about(hub, gid):
    ticks = iter(f"2026-01-01T00:{n // 60:02}:{n % 60:02}.000+00:00" for n in range(3000))
    hub.clock = lambda: next(ticks)
    found = sheet.read(filled(hub, gid))
    row = found.projects[0]
    hub.records.edit("project", row.id, {"min_res": 3.0, "ligand": "ATP"}, by=ME)
    row.values["min_res"] = 1.5
    plan = hub.entry.check(gid, found)
    (problem,) = [p for p in plan.problems if p.level == "error" and p.where == "projects/0"]
    assert problem.field == "min_res" and "3" in problem.message and "1.5" in problem.message
    for take, kept in (("theirs", 3.0), ("mine", 1.5)):
        row.take = {"min_res": take}
        save(hub, gid, found)
        values = hub.records.get("project", row.id).values
        # the ligand, changed only in rapd3, stays as it was changed
        assert values["min_res"] == kept and values["ligand"] == "ATP"


# From the command line


def test_a_sheet_from_the_command_line(hub, gid, tmp_path, monkeypatch, capsys):
    from rapd3 import cli
    from rapd3.hub import client as hub_client

    test = TestClient(make_app(hub, site=None), base_url="http://127.0.0.1/api/v1/")

    def connect(self, *args, **kw):
        self.http = test

    # The test client takes an address without a leading / as below its base
    ask_hub = test.request
    monkeypatch.setattr(test, "request", lambda m, path, **kw: ask_hub(m, path.lstrip("/"), **kw))

    monkeypatch.setattr(hub_client.HubClient, "__init__", connect)
    path = tmp_path / "mine.xlsx"
    ask = ["--group", gid, "--hub", "http://127.0.0.1"]

    def run(*args) -> tuple[int, str]:
        code = cli.main(["samples", *args])
        return code or 0, capsys.readouterr().out

    assert run("download", str(path), "--blank", *ask)[0] == 0
    assert run("download", str(path), *ask)[0] == 1  # never over a file
    cells = {("Projects", "A3"): "lysozyme", ("Puck1", "A2"): "A", ("Puck1", "C2"): "bad name"}
    path.write_bytes(change(path.read_bytes(), cells | {("Puck1", "E2"): "lysozyme"}))
    code, out = run("check", str(path), *ask)
    assert code == 1 and "Puck1!C2" in out and "bad_name?" in out
    assert run("save", str(path), *ask)[0] == 1 and not samples(hub)
    path.write_bytes(change(path.read_bytes(), {("Puck1", "C2"): "good_name"}))
    assert run("check", str(path), *ask)[0] == 0 and not samples(hub)
    code, out = run("save", str(path), *ask)
    assert code == 0 and set(samples(hub)) == {"good_name"}


# Over HTTP


def test_a_sheet_over_http(hub, gid):
    client = TestClient(make_app(hub, site=None), base_url="http://127.0.0.1/api/v1/")
    base = f"groups/{gid}/sample-sheet"
    blank = client.get(f"{base}/download", params={"blank": True})
    assert blank.headers["content-type"] == sheet.TYPE
    content = change(
        blank.content,
        {
            ("Projects", "A3"): "lysozyme",
            ("Puck1", "A2"): "A",
            ("Puck1", "C2"): "lyso_1",
            ("Puck1", "E2"): "lysozyme",
        },
    )
    d = client.post(f"{base}/read", content=content).json()
    plan = client.post(f"{base}/check", json=d).json()
    assert plan["errors"] == 0 and [i["action"] for i in plan["items"]] == ["create", "create"]
    file = {"name": "mine.xlsx", "content": base64.b64encode(content).decode()}
    body = {"draft": d, "fingerprint": plan["fingerprint"], "file": file}
    saved = client.post(f"{base}/save", json=body)
    assert saved.status_code == 200
    assert client.post(f"{base}/save", json=body).status_code == 409  # not twice
    (upload,) = client.get(f"{base}/uploads").json()
    assert upload["upload_id"] == saved.json()["upload_id"] and upload["name"] == "mine.xlsx"
    assert upload["counts"] == {"projects create": 1, "samples create": 1}
    assert client.get(f"{base}/uploads/{upload['upload_id']}").content == content
    changes = hub.store.read(lambda tx: tx.find(Change, {"record": "sample"}))
    assert changes[0].by == {"kind": "person", "id": "local", "sheet": upload["upload_id"]}
    assert client.post(f"{base}/read", content=b"x").status_code == 422
    assert client.post(f"groups/{new_id()}/sample-sheet/read", content=content).status_code == 404
    assert client.get(f"{base}/download", params={"puck": "Z"}).status_code == 404


# The draft a page starts from


def test_the_draft_of_now_saved_again_changes_nothing(hub, gid):
    filled(hub, gid)
    now = hub.entry.now(gid)
    assert now.positions == 16 and "P212121" in now.choices["spacegroup"]
    plan = hub.entry.check(gid, now.draft)
    assert plan.items and {i.action for i in plan.items} == {"same"} and not plan.errors


def test_the_draft_of_now_has_the_pucks_asked_for(hub, gid):
    save(hub, gid, draft([LYSO], [("P1", {1: one("a")}), ("P2", {3: one("b")})]))
    hub.records.create("sample", {"group_id": gid, "sample_name": "loose"}, by=ME)
    now = hub.entry.now(gid, pucks=["p2", "NONE"])
    assert [(p.name, [s.position for s in p.samples]) for p in now.draft.pucks] == [("P2", [3])]
    assert [u.sample_name for u in now.unplaced] == ["loose"]


def test_a_value_cleared_in_the_draft_of_now_is_cleared(hub, gid):
    save(hub, gid, draft([LYSO], [("P1", {1: one("a", ligand="NAG")})]))
    now = hub.entry.now(gid)
    now.draft.pucks[0].samples[0].values["ligand"] = None
    save(hub, gid, now.draft)
    assert samples(hub)["a"].values["ligand"] is None


def test_the_draft_of_now_says_what_another_system_keeps(hub):
    group = hub.records.feed("site", "group", new_id(), {"group_name": "Fed"})
    values = {"group_id": group.source_id, "project_name": "p", "unit_cell": None}
    record = hub.records.feed("site", "project", new_id(), values)
    now = hub.entry.now(record.values["group_id"])
    assert {"project_name", "unit_cell.a", "unit_cell.gamma"} <= set(now.kept[record.id])
    assert "ligand" not in now.kept[record.id]
    assert now.keepers == {record.id: "site"}


def test_a_problem_suggests_what_was_meant(hub, gid):
    plan = hub.entry.check(gid, draft([LYSO], [("P1", {1: one("lyso 1", project="lysozime")})]))
    assert {p.field: p.suggest for p in plan.problems if p.suggest} == {
        "sample_name": "lyso_1",
        "project_name": "lysozyme",
    }


def test_the_draft_of_now_over_http(hub, gid):
    save(hub, gid, draft([LYSO], [("P1", {1: one("a")})]))
    client = TestClient(make_app(hub, site=None))
    got = client.get(f"/api/v1/groups/{gid}/sample-sheet/now", params={"puck": "P1"})
    assert got.status_code == 200
    base = f"/api/v1/groups/{gid}/sample-sheet"
    assert client.post(f"{base}/check", json=got.json()["draft"]).json()["errors"] == 0


def test_a_value_changed_on_both_sides_is_a_choice_between_them(hub, gid):
    save(hub, gid, draft([LYSO, {"project_name": "insulin"}], [("P1", {1: one("a")})]))
    now = hub.entry.now(gid)
    record = samples(hub)["a"]
    insulin = next(p for p in now.draft.projects if p.values["project_name"] == "insulin")
    hub.records.edit("sample", record.id, {"project_id": insulin.id, "ligand": "BEN"}, by=ME)
    row = now.draft.pucks[0].samples[0]
    row.values["ligand"] = "NAG"
    problem = next(p for p in hub.entry.check(gid, now.draft).problems if p.both)
    assert (problem.field, problem.both) == ("ligand", ["BEN", "NAG"])
    row.take["ligand"] = "mine"
    save(hub, gid, now.draft)
    assert samples(hub)["a"].values["ligand"] == "NAG"
