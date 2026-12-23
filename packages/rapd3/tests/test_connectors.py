"""Connectors, asked over HTTP as a connector and as the people whose changes it carries."""

from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from rapd3.hub.access import Access
from rapd3.hub.api import API, make_app
from rapd3.hub.hub import Hub
from rapd3.hub.store import open_store
from rapd3.ids import new_id

BY = {"kind": "person", "id": "test"}
NAMED = {"pattern": "[A-Za-z0-9_]+", "said": "letters, digits and _ only", "required": True}
KINDS = {
    "user": {"make": True, "retire": True, "fields": {"user_name": {}, "email": {}, "status": {}}},
    "group": {"fields": {"group_name": {"change": False}, "institution": {}}},
    "membership": {
        "make": True,
        "retire": True,
        "fields": {"user_id": {}, "group_id": {}, "roles": {}},
    },
    "project": {
        "make": True,
        "fields": {"group_id": {}, "project_name": NAMED, "spacegroup": {}, "unit_cell": {}},
    },
    "sample": {
        "make": True,
        "retire": True,
        "fields": {
            "group_id": {},
            "project_id": {},
            "sample_name": NAMED | {"most": 20},
            "puck_name": {},
            "puck_pos": {"choices": [str(n) for n in range(1, 17)]},
            "experiment_mode": {},
            "current": {},
        },
    },
}


@pytest.fixture
def world():
    """A home system with one group, whose admin is Ada, and one project."""
    store = open_store()
    hub = Hub(store)
    out = SimpleNamespace(hub=hub, group=new_id(), project=new_id(), ada=new_id())
    token = hub.connectors.add("home")
    app = make_app(hub, site=None)
    out.home = TestClient(
        app,
        base_url=f"http://127.0.0.1{API}/connector/",
        headers={"Authorization": f"Bearer {token}"},
    )
    said = {"kinds": KINDS, "said": "Example home"}
    assert out.home.put("description", json=said).status_code == 204

    def put(kind, source_id, **values):
        done = out.home.put(f"records/{kind}/{source_id}", json={"values": values})
        assert done.status_code == 200, done.text
        return done.json()["record_id"]

    out.put = put
    # A membership's id is the home's own, and arrives before what it links
    put("membership", f"{out.group}:{out.ada}", **link(out, ["member", "admin"]))
    put("user", out.ada, user_name="Ada", email="ada@example.org", status="ACTIVE")
    put("group", out.group, group_name="Mine", institution="Example University")
    put("project", out.project, group_id=out.group, project_name="lyso")
    out.ask = TestClient(
        make_app(hub, site=None, view_as=out.ada), base_url=f"http://127.0.0.1{API}/"
    )
    yield out
    store.close()


def link(world, roles, user=None):
    return {"user_id": user or world.ada, "group_id": world.group, "roles": roles}


def waiting(world):
    return world.home.get("changes").json()["changes"]


def answer(world, change, accepted=True, **more):
    said = {"accepted": accepted} | more
    return world.home.post(f"changes/{change['change_id']}/answer", json=said)


def test_a_connector_needs_its_token(world):
    app = make_app(world.hub, site=None)
    for headers in ({}, {"Authorization": "Bearer no"}, {"Authorization": "Basic x"}):
        anyone = TestClient(app, base_url=f"http://127.0.0.1{API}/connector/", headers=headers)
        assert anyone.get("changes").status_code == 401
        assert anyone.put("records/group/a", json={"values": {}}).status_code == 401
    about = world.home.get("../connector").json()
    assert about["name"] == "home" and about["interface"] == 1
    assert "sample_name" in about["kinds"]["sample"]["properties"]
    world.hub.connectors.add("home")  # a new token ends the one before
    assert world.home.get("changes").status_code == 401


def test_what_a_description_may_say(world):
    def said(kinds):
        return world.home.put("description", json={"kinds": kinds})

    assert "no kind" in said({"puck": {"fields": {}}}).text
    assert "a group has no colour" in said({"group": {"fields": {"colour": {}}}}).text
    needs = said({"sample": {"make": True, "fields": {"group_id": {}}}})
    assert needs.status_code == 422 and "sample_name" in needs.text
    assert said({"group": {"fields": {"group_name": {"pattern": "("}}}}).status_code == 422
    world.hub.connectors.add("second")
    from rapd3.hub.connectors import Description
    from rapd3.hub.errors import Conflict

    both = Description.model_validate({"kinds": {"group": {"fields": {"group_name": {}}}}})
    with pytest.raises(Conflict, match="home to group already"):
        world.hub.connectors.describe("second", both)


def test_a_change_waits_and_is_made_when_accepted(world):
    path = f"projects/{world.project}"
    asked = world.ask.patch(path, json={"spacegroup": "P212121", "ligand": "NAG"})
    assert asked.status_code == 202
    assert asked.json()["fields"] == ["spacegroup"] and asked.json()["state"] == "waiting"
    now = world.ask.get(path).json()
    assert now["ligand"] == "NAG" and now["spacegroup"] is None  # its own at once, not theirs
    again = world.ask.patch(path, json={"spacegroup": "P1"})
    assert again.status_code == 409 and "still waiting for Example home" in again.text
    (change,) = waiting(world)
    assert change["action"] == "change" and change["source_id"] == world.project
    assert change["values"] == {"spacegroup": "P212121"} and change["was"] == {"spacegroup": None}
    assert change["by"]["id"] == world.ada
    assert waiting(world) == [change]  # until it is answered
    assert answer(world, change).status_code == 200
    assert answer(world, change).status_code == 200  # as when the answer is sent again
    assert answer(world, change, accepted=False, reason="no").status_code == 409
    assert waiting(world) == []
    now = world.ask.get(path).json()
    assert now["spacegroup"] == "P212121" and "project_name" in now["fed"]
    last = world.ask.get(f"{path}/history").json()[-1]
    assert last["by"]["id"] == world.ada and last["by"]["through"] == "home"


def test_a_refusal_says_why_until_it_is_dismissed(world):
    world.ask.patch(f"projects/{world.project}", json={"project_name": "other"})
    (change,) = waiting(world)
    assert answer(world, change, accepted=False).status_code == 422
    answer(world, change, accepted=False, reason="There is a project of this name")
    (seen,) = world.ask.get("change-requests").json()
    assert (seen["state"], seen["reason"]) == ("refused", "There is a project of this name")
    assert seen["name"] == "lyso" and "values" not in seen
    assert world.ask.get(f"projects/{world.project}").json()["project_name"] == "lyso"
    dismissed = world.ask.post(f"change-requests/{seen['change_id']}/dismiss")
    assert dismissed.status_code == 200
    assert world.ask.get("change-requests").json() == []
    assert len(world.ask.get("change-requests", params={"answered": True}).json()) == 1


def test_a_new_record_and_what_hangs_from_it(world):
    ask = world.ask
    new = {"group_id": world.group, "project_name": "new", "ligand": "ATP"}
    project = ask.post("projects", json=new)
    assert project.status_code == 202
    project_id = project.json()["record_id"]
    assert ask.get(f"projects/{project_id}").status_code == 404
    sample = {"group_id": world.group, "project_id": project_id, "sample_name": "a_1"}
    assert ask.post("samples", json=sample).status_code == 202
    first, second = waiting(world)
    assert (first["kind"], first["action"], first["source_id"]) == ("project", "make", project_id)
    assert "ligand" not in first["values"]
    assert second["values"]["project_id"] == project_id
    answer(world, first)
    made = ask.get(f"projects/{project_id}").json()
    assert made["ligand"] == "ATP" and made["source"] == "home"
    assert "ligand" not in made["fed"]
    answer(world, second, values=second["values"] | {"experiment_mode": "auto"})
    made = ask.get("samples").json()["samples"][0]
    assert made["project_id"] == project_id and made["experiment_mode"] == "auto"


def test_a_home_with_ids_of_its_own(world):
    """What waits for a record is told the id the home gave it."""
    added = world.ask.post(
        f"groups/{world.group}/members", json={"email": "bo@example.org", "user_name": "Bo"}
    )
    assert [r["record"] for r in added.json()["waiting"]] == ["user", "membership"]
    user, membership = waiting(world)
    assert user["values"]["status"] == "PROBATION"
    assert answer(world, user, source_id="user-7").status_code == 200
    (membership,) = waiting(world)
    assert membership["values"]["user_id"] == "user-7"
    assert answer(world, membership, source_id=f"{world.group}:user-7").status_code == 200
    members = world.ask.get(f"groups/{world.group}/members").json()
    assert [m["user_name"] for m in members] == ["Ada", "Bo"]


def test_what_hangs_from_a_refused_record_is_refused(world):
    ask = world.ask
    project = ask.post("projects", json={"group_id": world.group, "project_name": "bad"}).json()
    sample = {"group_id": world.group, "project_id": project["record_id"], "sample_name": "a_1"}
    ask.post("samples", json=sample)
    ask.post("samples", json=sample | {"project_id": world.project, "sample_name": "a_2"})
    answer(world, waiting(world)[0], accepted=False, reason="no more projects")
    assert [c["values"]["sample_name"] for c in waiting(world)] == ["a_2"]
    reasons = {r["name"]: r["reason"] for r in ask.get("change-requests").json()}
    assert reasons == {"bad": "no more projects", "a_1": "bad was refused", "a_2": None}


def test_what_the_home_would_refuse_is_refused_here(world):
    ask = world.ask
    new = {"group_id": world.group, "project_id": world.project}
    bad = ask.post("samples", json=new | {"sample_name": "a b"})
    assert bad.status_code == 422 and "letters, digits and _ only (Example home)" in bad.text
    assert ask.post("samples", json=new | {"sample_name": "a" * 21}).status_code == 422
    where = {"sample_name": "a", "puck_name": "EX_1", "puck_pos": "17"}
    assert ask.post("samples", json=new | where).status_code == 422
    locked = world.hub.connectors
    assert locked.requests() == []
    staff = world.hub.records
    from rapd3.hub.errors import Conflict

    with pytest.raises(Conflict, match="Example home keeps group_name"):
        staff.edit("group", world.group, {"group_name": "New"}, by=BY)
    with pytest.raises(Conflict, match="a new group is made in Example home"):
        staff.create("group", {"group_name": "New"}, by=BY)
    with pytest.raises(Conflict, match="says whether this project is retired"):
        staff.retire("project", world.project, by=BY)


def test_a_change_withdrawn_is_not_handed_over(world):
    world.ask.patch(f"projects/{world.project}", json={"spacegroup": "P1"})
    (change,) = waiting(world)
    done = world.ask.post(f"change-requests/{change['change_id']}/withdraw")
    assert done.json()["state"] == "withdrawn" and waiting(world) == []
    # The home had done it by then, so it is so
    assert answer(world, change).json()["state"] == "accepted"
    assert world.ask.get(f"projects/{world.project}").json()["spacegroup"] == "P1"


def test_a_sheet_is_asked_for_and_waited_for(world):
    base = f"groups/{world.group}/sample-sheet"
    rows = [
        {"position": n, "values": {"sample_name": f"a_{n}", "project_name": "new", "ligand": "ATP"}}
        for n in (1, 2)
    ]
    draft = {
        "projects": [{"values": {"project_name": "new"}}],
        "pucks": [{"name": "EX_1", "samples": rows}],
    }
    plan = world.ask.post(f"{base}/check", json=draft).json()
    assert plan["errors"] == 0 and plan["system"] == "Example home" and plan["waiting"] == 0
    save = {"draft": draft, "fingerprint": plan["fingerprint"]}
    saved = world.ask.post(f"{base}/save", json=save).json()
    assert saved["asked"] == 3
    assert world.ask.get("samples").json()["samples"] == []
    again = world.ask.post(f"{base}/save", json=save)
    assert again.status_code == 409 and "3 earlier changes still wait" in again.text
    assert world.ask.get(f"{base}/now").json()["waiting"] == 3
    for change in waiting(world):
        assert answer(world, change).status_code == 200
    now = world.ask.get(f"{base}/now").json()
    assert now["waiting"] == 0 and now["kept"] == {}
    (puck,) = now["draft"]["pucks"]
    assert [(s["position"], s["values"]["ligand"]) for s in puck["samples"]] == [
        (1, "ATP"),
        (2, "ATP"),
    ]

    # Corrected: one emptied, one renamed as the home would not have it, then as it would
    draft = now["draft"]
    draft["projects"], draft["pucks"][0]["samples"] = [], puck["samples"][1:]
    draft["pucks"][0]["samples"][0]["values"]["sample_name"] = "a" * 25
    plan = world.ask.post(f"{base}/check", json=draft).json()
    assert [p["message"] for p in plan["problems"] if p["level"] == "error"] == [
        "longer than 20 (Example home)"
    ]
    draft["pucks"][0]["samples"][0]["values"]["sample_name"] = "a_9"
    plan = world.ask.post(f"{base}/check", json=draft).json()
    assert sorted(i["action"] for i in plan["items"]) == ["change", "retire"]
    save = {"draft": draft, "fingerprint": plan["fingerprint"]}
    assert world.ask.post(f"{base}/save", json=save).json()["asked"] == 2
    assert [c["action"] for c in waiting(world)] == ["retire", "change"]
    for change in waiting(world):
        answer(world, change)
    assert [s["sample_name"] for s in world.ask.get("samples").json()["samples"]] == ["a_9"]


def test_a_dataset_of_a_session_unknown_here_has_it_fetched(world):
    session = new_id()
    kinds = KINDS | {"session": {"fields": {"group_id": {}, "beamline": {}}}}
    world.home.put("description", json={"kinds": kinds})
    for n in (1, 2):
        meta = {"session_id": session, "sample_id": "not an id"}
        world.hub.add_dataset(storage="d", key=f"/{n}", meta=meta)
    (change,) = waiting(world)
    assert (change["action"], change["kind"], change["source_id"]) == ("fetch", "session", session)
    assert world.ask.get("change-requests").json() == []  # no person asked
    assert answer(world, change).status_code == 422
    values = {"group_id": world.group, "beamline": "X"}
    assert answer(world, change, values=values).status_code == 200
    assert len(world.ask.get("datasets").json()["datasets"]) == 2


def test_what_the_home_no_longer_has_is_retired(world):
    other = world.put("project", new_id(), group_id=world.group, project_name="other")
    kept = {"source_ids": [world.project]}
    assert world.home.post("records/project/compare", json=kept).json() == {"retired": [other]}
    assert world.home.post("records/project/compare", json={"source_ids": []}).status_code == 409
    assert world.home.delete(f"records/project/{world.project}").status_code == 204
    assert world.ask.get("projects").json()["projects"] == []


def test_many_records_at_once_each_stand_alone(world):
    good, bad = new_id(), new_id()
    records = {
        good: {"group_id": world.group, "project_name": "a"},
        bad: {"group_id": world.group, "project_name": "b", "colour": "red"},
    }
    done = world.home.put("records/project", json={"records": records})
    assert list(done.json()["refused"]) == [bad] and "colour" in done.json()["refused"][bad]
    names = {p["project_name"] for p in world.ask.get("projects").json()["projects"]}
    assert names == {"lyso", "a"}
    before = world.hub.events_after(0, 500)
    again = {good: records[good], world.project: {"group_id": world.group, "project_name": "c"}}
    assert world.home.put("records/project", json={"records": again}).json() == {"refused": {}}
    news = world.hub.events_after(before[-1]["seq"], 500)
    assert [e["record_id"] for e in news] == [world.project]  # only what differs is written


def test_a_value_the_home_no_longer_gives_is_gone(world):
    path = f"projects/{world.project}"
    world.ask.patch(path, json={"ligand": "ATP"})  # rapd3's own
    named = {"group_id": world.group, "project_name": "lyso"}
    world.put("project", world.project, **named, spacegroup="P1")
    assert world.ask.get(path).json()["spacegroup"] == "P1"
    world.put("project", world.project, **named)
    now = world.ask.get(path).json()
    assert now["spacegroup"] is None and now["ligand"] == "ATP"
    world.ask.patch(path, json={"spacegroup": "P21"})
    (change,) = waiting(world)
    answer(world, change)  # as asked: nothing is said of the rest
    now = world.ask.get(path).json()
    assert now["spacegroup"] == "P21" and now["project_name"] == "lyso"


def test_waiting_for_a_change_ends_when_one_comes(world):
    import threading
    import time

    later = threading.Timer(
        0.7,
        world.hub.records.edit,
        ("project", world.project, {"spacegroup": "P1"}),
        {"by": BY},
    )
    later.start()
    began = time.monotonic()
    assert len(world.home.get("changes", params={"wait": 20}).json()["changes"]) == 1
    assert time.monotonic() - began < 10
    assert world.hub.connectors.all()[0][0].heard


def test_removing_a_connector_refuses_what_waits(world):
    world.ask.patch(f"projects/{world.project}", json={"spacegroup": "P1"})
    world.hub.connectors.remove("home")
    assert world.home.get("changes").status_code == 401
    (left,) = world.ask.get("change-requests").json()
    assert (left["state"], left["reason"]) == ("refused", "its connector was removed")
    # Its records stay, and no one is there to be asked
    refused = world.ask.patch(f"projects/{world.project}", json={"project_name": "b"})
    assert refused.status_code == 409 and "home keeps project_name" in refused.text


def test_a_change_is_seen_and_withdrawn_by_those_who_could_ask(world):
    """A member sees that someone is being added, but cannot withdraw it."""
    max_ = world.put("user", new_id(), user_name="Max", email="max@example.org", status="ACTIVE")
    world.put("membership", f"{world.group}:{max_}", **link(world, ["member"], max_))
    ask = TestClient(
        make_app(world.hub, site=None, view_as=max_), base_url=f"http://127.0.0.1{API}/"
    )
    world.ask.post(f"groups/{world.group}/members", json={"email": "x@y.org", "user_name": "Xi"})
    user, membership = ask.get("change-requests").json()[::-1]
    assert user["name"] == "Xi" and "x@y.org" not in ask.get("change-requests").text
    for one in (user, membership):
        assert ask.post(f"change-requests/{one['change_id']}/withdraw").status_code == 403
    assert world.ask.post(f"change-requests/{user['change_id']}/withdraw").status_code == 200
    assert waiting(world) == []  # nor is Xi's membership asked for any more
    access = Access(world.hub)
    seen = access.events(access.viewer(max_), world.hub.events_after(0, 500))
    told = [e["kind"] for e in seen if e["kind"].startswith("change.")]
    assert told == ["change.asked"] * 2 + ["change.withdrawn", "change.refused"]
