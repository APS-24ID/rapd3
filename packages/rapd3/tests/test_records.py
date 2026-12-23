"""Records of people and samples: made and edited here, or kept up to date by a feed."""

import json

import httpx
import pytest
from fastapi.testclient import TestClient

from rapd3.hub import BadSettings, Hub, NotFound, open_store
from rapd3.hub.api import make_app
from rapd3.hub.errors import Conflict
from rapd3.hub.models import PEOPLE
from rapd3.hub.people import fed_id
from rapd3.ids import is_id, new_id

ME = {"kind": "person", "id": "u1"}


@pytest.fixture
def hub():
    return Hub(open_store())


@pytest.fixture
def records(hub):
    return hub.records


@pytest.fixture
def group(records):
    return records.create("group", {"group_name": "Smith"}, by=ME)


@pytest.fixture
def client(hub) -> httpx.Client:
    return TestClient(make_app(hub, site=None), base_url="http://127.0.0.1/api/v1/")


def _made(kind, group, user=None, **values):
    """Enough to make a record of each kind."""
    return {
        "user": {"user_name": "Ada"},
        "group": {"group_name": "Jones"},
        "membership": {"user_id": user, "group_id": group},
        "session": {"group_id": group, "beamline": "C"},
        "project": {"group_id": group, "project_name": "lysozyme"},
        "sample": {"group_id": group, "sample_name": "x1"},
    }[kind] | values


@pytest.mark.parametrize("kind", PEOPLE)
def test_each_kind_is_kept_as_it_was_made(records, group, kind):
    user = records.create("user", {"user_name": "Bo"}, by=ME).id
    made = records.create(kind, _made(kind, group.id, user), by=ME)
    kept = records.get(kind, made.id)
    assert kept == made and kept.values.items() >= _made(kind, group.id, user).items()
    assert is_id(kept.id) and kept.source is None and kept.fed == [] and kept.retired is None


def test_links_are_object_ids_in_the_database_and_text_outside_it(hub, records, group):
    session = records.create("session", _made("session", group.id), by=ME)
    sample = records.create("sample", _made("sample", group.id, session_ids=[session.id]), by=ME)
    doc = hub.store.db["samples"].find_one({})
    assert str(doc["group_id"]) == group.id and not isinstance(doc["group_id"], str)
    assert not isinstance(doc["session_ids"][0], str)
    assert records.get("sample", sample.id).values["session_ids"] == [session.id]
    assert [s.id for s in records.find("sample", session_ids=session.id)] == [sample.id]


@pytest.mark.parametrize(
    ("kind", "values"),
    [
        ("group", {"group_name": "  "}),
        ("group", {"group_name": "A", "colour": "red"}),
        ("session", {"start_time": "2026-12-22T10:00:00"}),
        ("session", {"start_time": "2026-12-22T10:00:00Z", "end_time": "2026-12-22T09:00:00Z"}),
        ("project", {"unit_cell": {"a": 0, "b": 0, "c": 0, "alpha": 0, "beta": 0, "gamma": 0}}),
        ("sample", {"status": "LOST"}),
        ("sample", {"project_id": "not-an-id"}),
    ],
)
def test_bad_values_are_refused_and_nothing_is_written(records, group, kind, values):
    before = records.hub.event_head()
    with pytest.raises(BadSettings):
        records.create(kind, _made(kind, group.id) | values, by=ME)
    assert records.hub.event_head() == before


def test_a_record_made_here_links_only_to_what_is_here_and_its_groups_own(records, group):
    with pytest.raises(NotFound):
        records.create("project", _made("project", new_id()), by=ME)
    other = records.create("group", {"group_name": "Jones"}, by=ME)
    theirs = records.create("project", _made("project", other.id), by=ME)
    with pytest.raises(Conflict, match="another group"):
        records.create("sample", _made("sample", group.id, project_id=theirs.id), by=ME)
    records.retire("project", theirs.id, by=ME)
    with pytest.raises(Conflict, match="retired"):
        records.create("sample", _made("sample", other.id, project_id=theirs.id), by=ME)


def test_a_user_is_in_a_group_once_and_a_sign_in_is_one_users(records, group):
    user = records.create("user", {"user_name": "Ada", "subject": "s1"}, by=ME)
    membership = {"user_id": user.id, "group_id": group.id, "roles": ["pi", "contact"]}
    records.create("membership", membership, by=ME)
    with pytest.raises(Conflict):
        records.create("membership", membership, by=ME)
    with pytest.raises(Conflict):
        records.create("user", {"user_name": "Bo", "subject": "s1"}, by=ME)


def test_an_edit_keeps_its_history_and_says_which_fields_changed(hub, records, group):
    project = records.create("project", _made("project", group.id), by=ME)
    start = hub.event_head()
    values = {"protein_seq": ["MKV"], "project_name": "lysozyme"}
    records.edit("project", project.id, values, by=ME)
    records.edit("project", project.id, values, by=ME)  # nothing new: nothing written
    records.edit("project", project.id, {"protein_seq": None}, by=ME)
    made, first, second = records.history("project", project.id)
    assert made.action == "created" and made.changes["project_name"] == [None, "lysozyme"]
    assert first.by == ME and first.changes == {"protein_seq": [[], ["MKV"]]}
    assert second.changes == {"protein_seq": [["MKV"], []]}
    events = hub.events_after(start)
    assert [e["kind"] for e in events] == ["record.changed"] * 2
    assert events[0]["record_id"] == project.id and events[0]["fields"] == ["protein_seq"]
    assert "MKV" not in json.dumps(events)  # the log is read more widely than the record


def test_a_persons_space_group_and_element_must_be_real(records, group):
    given = {"spacegroup": "P 21 21 21", "element": "SE", "collection_energy": 12662}
    project = records.create("project", _made("project", group.id, **given), by=ME)
    assert project.values["spacegroup"] == "P212121" and project.values["element"] == "Se"
    for name, kept in {"H 3 2": "R32", "R 3:R": "R3:R", "P 1 21 1": "P21"}.items():
        edited = records.edit("project", project.id, {"spacegroup": name}, by=ME)
        assert edited.values["spacegroup"] == kept
    for bad in ({"spacegroup": "P7"}, {"element": "Xx"}, {"collection_energy": 0}):
        with pytest.raises(BadSettings, match=next(iter(bad))):
            records.edit("project", project.id, bad, by=ME)


def test_a_feeds_odd_space_group_is_kept_and_does_not_stop_other_edits(client, records):
    pid, sent = new_id(), {"group_id": new_id(), "project_name": "x", "spacegroup": "P7"}
    records.feed("necat", "project", pid, sent)
    assert client.patch(f"projects/{pid}", json={"ligand": "NAG"}).json()["spacegroup"] == "P7"


def test_a_record_stays_in_its_group(records, group):
    other = records.create("group", {"group_name": "Jones"}, by=ME)
    project = records.create("project", _made("project", group.id), by=ME)
    with pytest.raises(Conflict, match="group_id"):
        records.edit("project", project.id, {"group_id": other.id}, by=ME)


def test_a_retired_record_is_kept_but_left_out(records, group):
    records.retire("group", group.id, by=ME)
    records.retire("group", group.id, by=ME)
    assert records.find("group") == []
    assert [g.id for g in records.find("group", include_retired=True)] == [group.id]
    with pytest.raises(Conflict):
        records.edit("group", group.id, {"institution": "X"}, by=ME)
    records.restore("group", group.id, by=ME)
    assert [c.action for c in records.history("group", group.id)] == [
        "created",
        "retired",
        "restored",
    ]


# Feeds


def test_a_feed_keeps_the_fields_it_sends_and_the_rest_are_edited_here(records):
    gid, pid = new_id(), new_id()
    sent = {"group_id": gid, "project_name": "lysozyme"}
    project = records.feed("necat", "project", pid, sent)  # its group has not come yet
    assert project.id == pid and project.fed == ["group_id", "project_name"]
    with pytest.raises(Conflict, match="project_name"):
        records.edit("project", pid, {"project_name": "mine"}, by=ME)
    with pytest.raises(Conflict):
        records.retire("project", pid, by=ME)
    records.edit("project", pid, {"protein_seq": ["MKV"]}, by=ME)
    after = records.feed("necat", "project", pid, sent | {"project_name": "HEWL"})
    assert after.values["project_name"] == "HEWL" and after.values["protein_seq"] == ["MKV"]
    assert [c.by["kind"] for c in records.history("project", pid)] == ["feed", "person", "feed"]


def test_a_feed_that_sends_the_same_again_writes_nothing(hub, records):
    gid = new_id()
    records.feed("necat", "group", gid, {"group_name": "Smith"})
    head = hub.event_head()
    records.feed("necat", "group", gid, {"group_name": "Smith"})
    assert hub.event_head() == head and len(records.history("group", gid)) == 1


def test_a_feed_never_touches_a_record_that_is_not_its_own(records, group):
    with pytest.raises(Conflict):
        records.feed("necat", "group", group.id, {"group_name": "Taken"})
    records.feed("a", "group", "5" * 24, {"group_name": "A"})
    with pytest.raises(Conflict):
        records.feed("b", "group", "5" * 24, {"group_name": "B"})


def test_a_feed_with_ids_of_another_form_links_its_records_in_any_order(records):
    sample = records.feed(
        "ispyb",
        "sample",
        "s/7",
        {"group_id": "g1", "sample_name": "x", "session_ids": ["mx-1"]},
    )
    group = records.feed("ispyb", "group", "g1", {"group_name": "Smith"})
    session = records.feed("ispyb", "session", "mx-1", {"group_id": "g1"})
    assert sample.values["group_id"] == group.id == fed_id("group", "ispyb", "g1")
    assert sample.values["session_ids"] == [session.id] and is_id(sample.id)
    assert sample.source_id == "s/7"


def test_what_a_feed_removes_is_retired_and_comes_back_if_it_returns(records):
    gid = new_id()
    assert records.feed_removed("necat", "group", gid) is None
    records.feed("necat", "group", gid, {"group_name": "Smith"})
    records.feed_removed("necat", "group", gid)
    assert records.get("group", gid).retired
    records.feed("necat", "group", gid, {"group_name": "Smith"})
    assert records.get("group", gid).retired is None


def test_a_full_comparison_retires_what_is_missing_but_not_everything(records, group):
    kept, gone = new_id(), new_id()
    for gid in (kept, gone):
        records.feed("necat", "group", gid, {"group_name": "Smith"})
    with pytest.raises(Conflict):  # a failed read, not an empty site
        records.feed_compared("necat", "group", [])
    assert records.feed_compared("necat", "group", [kept]) == [gone]
    assert {g.id for g in records.find("group")} == {kept, group.id}


# A project's datasets


def test_a_projects_datasets_are_those_of_its_samples(hub, records, group):
    project = records.create("project", _made("project", group.id), by=ME)
    sample = records.create("sample", _made("sample", group.id, project_id=project.id), by=ME)
    mine, _ = hub.add_dataset(storage="d", key="/a", meta={"sample_id": sample.id})
    hub.add_dataset(storage="d", key="/b", meta={"sample_id": new_id()})
    assert [d.id for d in hub.find_datasets(project_id=project.id)] == [mine.id]
    assert hub.find_datasets(project_id=new_id()) == []


# Over HTTP


def test_records_over_http(client):
    group = client.post("groups", json={"group_name": "Smith"}).json()
    gid = group["group_id"]
    made = client.post("projects", json={"group_id": gid, "project_name": "lysozyme"})
    assert made.status_code == 201
    one = f"projects/{made.json()['project_id']}"
    assert client.patch(one, json={"min_res": 1.5, "ligand": "NAG"}).json()["min_res"] == 1.5
    changed = client.patch(one, json={"ligand": ""}).json()  # blank is no value
    assert changed["ligand"] is None and changed["min_res"] == 1.5
    assert client.get(one).json() == changed
    assert [c["action"] for c in client.get(f"{one}/history").json()] == [
        "created",
        "changed",
        "changed",
    ]
    assert client.get(f"{one}/history").json()[0]["by"] == {"kind": "person", "id": "local"}
    assert client.get("projects", params={"group_id": gid}).json()["projects"] == [changed]
    assert client.get("projects", params={"group_id": new_id()}).json()["projects"] == []
    assert client.post(f"{one}/retire").json()["retired"]
    assert client.get("projects").json()["projects"] == []
    assert client.patch(one, json={"ligand": "x"}).status_code == 409
    assert client.get(f"groups/{new_id()}").status_code == 404
    assert client.post("groups", json={"group_name": "A", "colour": "red"}).status_code == 422


def test_a_list_comes_in_pages(client):
    ids = [client.post("groups", json={"group_name": n}).json()["group_id"] for n in "abc"]
    first = client.get("groups", params={"limit": 2}).json()
    assert [g["group_id"] for g in first["groups"]] == ids[:0:-1]
    rest = client.get("groups", params={"limit": 2, "before": first["next"]}).json()
    assert [g["group_id"] for g in rest["groups"]] == ids[:1] and rest["next"] is None


def test_people_are_not_served(hub, client):
    """Until sign-in is on, whoever reaches the hub reads it (`people_api.py`)."""
    hub.records.create("user", {"user_name": "Ada", "email": "ada@example.org"}, by=ME)
    assert client.get("users").status_code == 403
    assert client.get("memberships").status_code == 404
    assert "ada" not in client.get("events").text.lower()
