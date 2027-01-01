"""What staff and a group's members may see and do (`access.py`), asked over HTTP."""

import re
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from rapd3.hub.access import Access
from rapd3.hub.api import API, CONNECTOR_PATHS, LINK_PATHS, WORKER_PATHS, make_app
from rapd3.hub.hub import Hub
from rapd3.hub.store import open_store
from rapd3.ids import new_id

ME = {"kind": "person", "id": "u1"}
RULE = {"kind": "rule", "id": "r@1.0"}


@pytest.fixture
def hub(stubs):
    store = open_store()
    yield Hub(store, pipelines=lambda n: stubs[n])
    store.close()


@pytest.fixture
def world(hub, tmp_path):
    """Two groups, each with a session, a project, a sample, a dataset and a job; a
    member of the first, and someone of the staff."""
    make = lambda kind, **v: hub.records.create(kind, v, by=ME).id  # noqa: E731
    out = SimpleNamespace(hub=hub)
    for name in ("mine", "theirs"):
        g = make("group", group_name=name)
        s = make("session", group_id=g, beamline="X")
        p = make("project", group_id=g, project_name=f"p-{name}")
        x = make("sample", group_id=g, project_id=p, sample_name=f"x-{name}")
        meta = {"session_id": s, "sample_id": x, "beamline": "X"}
        d, _ = hub.add_dataset(storage="d", key=f"/{name}", meta=meta)
        j = hub.queue_job(pipeline="stub-reduce", dataset_id=d.id, requester=RULE)
        ids = {"group": g, "session": s, "project": p, "sample": x, "dataset": d.id, "job": j.id}
        setattr(out, name, SimpleNamespace(**ids))
    out.loose = hub.add_dataset(storage="d", key="/loose")[0].id  # of no session
    out.odd = hub.add_dataset(storage="d", key="/odd", meta={"session_id": "mx-1"})[0].id
    out.ada = make("user", user_name="Ada Example")
    out.membership = make("membership", user_id=out.ada, group_id=out.mine.group)
    staff = make("user", user_name="Stan Example", staff=True)

    def client(user):
        app = make_app(hub, site=None, view_as=user, storages={"projects": tmp_path})
        return TestClient(app, base_url=f"http://127.0.0.1{API}/")

    out.member, out.staff = client(out.ada), client(staff)
    return out


def test_me_says_whose_view_it_is(world):
    me = world.member.get("me").json()
    assert me["view_as"] and not me["sign_in"]
    assert me["person"] == {
        "sub": world.ada,
        "name": "Ada Example",
        "email": None,
        "staff": False,
        "groups": [{"group_id": world.mine.group, "group_name": "mine", "admin": False}],
    }
    assert world.staff.get("me").json()["person"]["staff"] is True


def test_lists_hold_only_the_members_groups(world):
    for kind in ("group", "session", "project", "sample", "dataset"):
        page = world.member.get(f"{kind}s").json()[f"{kind}s"]
        assert [r[f"{kind}_id"] for r in page] == [getattr(world.mine, kind)]
        assert len(world.staff.get(f"{kind}s").json()[f"{kind}s"]) == (
            4 if kind == "dataset" else 2
        )
    rows = world.member.get("processing").json()["datasets"]
    assert [r["dataset"]["dataset_id"] for r in rows] == [world.mine.dataset]


def test_a_list_asked_for_anothers_things_is_empty(world):
    theirs = world.theirs
    for path, asked in (
        ("sessions", {"group_id": theirs.group}),
        ("projects", {"group_id": theirs.group}),
        ("samples", {"project_id": theirs.project}),
        ("samples", {"session_id": theirs.session}),
        ("datasets", {"session_id": theirs.session}),
        ("processing", {"sample_id": theirs.sample}),
        ("processing", {"project_id": theirs.project}),
    ):
        got = world.member.get(path, params=asked).json()
        assert next(iter(v for k, v in got.items() if k != "next")) == [], path


def test_pages_of_a_limited_list_miss_nothing(world):
    more = [
        world.hub.records.create("project", {"group_id": g, "project_name": n}, by=ME).id
        for n in "ab"
        for g in (world.mine.group, world.theirs.group)
    ]
    seen, before = [], None
    while True:
        page = world.member.get(
            "projects", params={"limit": 1} | ({"before": before} if before else {})
        )
        seen += [p["project_id"] for p in page.json()["projects"]]
        before = page.json()["next"]
        if before is None:
            break
    assert seen == [more[2], more[0], world.mine.project]


def test_one_thing_is_read_by_its_groups_members_and_staff(world):
    def paths(of):
        return [
            f"groups/{of.group}",
            f"sessions/{of.session}",
            f"projects/{of.project}",
            f"projects/{of.project}/history",
            f"projects/{of.project}/files",
            f"samples/{of.sample}",
            f"datasets/{of.dataset}",
            f"datasets/{of.dataset}/processing",
            f"jobs/{of.job}",
            f"events?dataset_id={of.dataset}",
            f"events?job_id={of.job}",
            f"groups/{of.group}/sample-sheet/download",
        ]

    for path in paths(world.mine):
        assert world.member.get(path).status_code == 200, path
    for path in paths(world.theirs):
        refused = world.member.get(path)
        assert refused.status_code == 403 and "do not have access" in refused.text, path
        assert world.staff.get(path).status_code == 200, path


def test_a_dataset_with_no_known_session_is_for_staff(world):
    for dataset in (world.loose, world.odd):
        assert world.member.get(f"datasets/{dataset}").status_code == 403
        assert world.staff.get(f"datasets/{dataset}").status_code == 200


def test_what_is_not_there_is_not_found(world):
    for path in (f"datasets/{new_id()}", f"projects/{new_id()}", f"results/{new_id()}"):
        assert world.member.get(path).status_code == 404
        assert world.staff.get(path).status_code == 404


def test_a_member_changes_only_their_groups_projects_and_samples(world):
    mine, theirs, member = world.mine, world.theirs, world.member
    new = {"project_name": "new"}
    made = member.post("projects", json=new | {"group_id": mine.group})
    assert made.status_code == 201
    history = member.get(f"projects/{made.json()['project_id']}/history").json()
    assert history[0]["by"] == {"kind": "person", "id": world.ada, "name": "Ada Example"}
    assert member.post("projects", json=new | {"group_id": theirs.group}).status_code == 403
    assert member.patch(f"projects/{mine.project}", json={"ligand": "NAG"}).status_code == 200
    assert member.patch(f"projects/{theirs.project}", json={"ligand": "NAG"}).status_code == 403
    assert member.post(f"samples/{theirs.sample}/retire").status_code == 403
    for path, body in (
        ("groups", {"group_name": "x"}),
        ("sessions", {"group_id": mine.group}),
        ("datasets", {"storage": "d", "key": "/n"}),
        (f"jobs/{mine.job}/cancel", {}),
    ):
        assert member.post(path, json=body).status_code == 403, path
    sheet = {"projects": [{"values": new}]}
    for group, code in ((mine.group, 200), (theirs.group, 403)):
        assert member.post(f"groups/{group}/sample-sheet/check", json=sheet).status_code == code
    assert member.put(f"projects/{mine.project}/files/a.pdb", content=b"x").status_code == 200
    assert member.put(f"projects/{theirs.project}/files/a.pdb", content=b"x").status_code == 403


def test_the_staffs_addresses_are_refused(world):
    for path in ("status", "queue", "jobs", "infrastructure", "pool/workers", "ledger", "events"):
        assert world.member.get(path).status_code == 403, path
        assert world.staff.get(path).status_code == 200, path


def test_every_address_is_the_staffs_unless_it_has_a_rule(world):
    """What a member may use, in full: an address added to the hub joins this list, or
    is refused, by someone's choice."""
    access = Access(world.hub)
    opened = set()
    for path, methods in make_app(world.hub, site=None).openapi()["paths"].items():
        if path in WORKER_PATHS | CONNECTOR_PATHS | LINK_PATHS:
            continue
        path = path.removeprefix(API)
        example = re.sub(r"\{[^}]*\}", "a", path)
        for method in map(str.upper, methods):
            if any(method in m and p.match(example) for m, p, _ in access.rules):
                opened.add(f"{method} {path}")
    people = {
        f"GET /{k}s{rest}"
        for k in ("group", "session", "project", "sample")
        for rest in ("", "/{record_id}", "/{record_id}/history")
    }
    changes = {
        f"{call.replace('*', k)}"
        for k in ("projects", "samples")
        for call in (
            "POST /*",
            "PATCH /*/{record_id}",
            "POST /*/{record_id}/retire",
            "POST /*/{record_id}/restore",
        )
    }
    sheets = "/groups/{group_id}/sample-sheet"
    assert opened == people | changes | {
        "GET /me",
        "GET /datasets",
        "GET /datasets/{dataset_id}",
        "GET /datasets/{dataset_id}/processing",
        "GET /datasets/{dataset_id}/pictures",
        "GET /sessions/{record_id}/timeline",
        "GET /pictures/{picture_id}/file",
        "GET /processing",
        "GET /jobs/{job_id}",
        "GET /results/{result_id}",
        "GET /results/{result_id}/context",
        "GET /results/{result_id}/summary",
        "GET /results/{result_id}/files/{name}",
        "GET /results/{result_id}/shares",
        "POST /results/{result_id}/shares",
        "POST /results/{result_id}/shares/{share_id}/end",
        "GET /projects/{project_id}/files",
        "GET /projects/{project_id}/files/{name}",
        "PUT /projects/{project_id}/files/{name}",
        "GET /events",
        "GET /events/stream",
        "PATCH /groups/{record_id}",
        "GET /groups/{group_id}/members",
        "POST /groups/{group_id}/members",
        "PATCH /groups/{group_id}/members/{user_id}",
        "DELETE /groups/{group_id}/members/{user_id}",
        "GET /users/{record_id}",
        "PATCH /users/{record_id}",
        "GET /change-requests",
        "POST /change-requests/{change_id}/withdraw",
        "POST /change-requests/{change_id}/dismiss",
        f"POST {sheets}/read",
        f"POST {sheets}/check",
        f"POST {sheets}/save",
        f"GET {sheets}/now",
        f"GET {sheets}/download",
        f"GET {sheets}/uploads",
        f"GET {sheets}/uploads/{{upload_id}}",
    }


def test_a_stream_carries_only_the_members_events(world):
    access = Access(world.hub)
    viewer = access.viewer(world.ada)
    events = world.hub.events_after(0, 500)
    seen = access.events(viewer, events)
    assert {e["dataset_id"] for e in seen} == {world.mine.dataset, None}
    mine = {*vars(world.mine).values(), world.membership}
    assert all(e["record_id"] in mine for e in seen if e.get("record"))
    assert not any(e.get("record") == "user" for e in seen)
    assert {e["record"] for e in seen if e.get("record")} == {
        "group",
        "membership",
        "session",
        "project",
        "sample",
    }


def test_leaving_a_group_is_felt_at_once(world):
    path = f"projects/{world.mine.project}"
    assert world.member.get(path).status_code == 200
    world.hub.records.retire("membership", world.membership, by=ME)
    assert world.member.get(path).status_code == 403
    assert world.member.get("projects").json()["projects"] == []
    world.hub.records.retire("user", world.ada, by=ME)
    assert world.member.get("projects").status_code == 403


def test_view_as_is_never_with_sign_in(hub):
    with pytest.raises(ValueError, match="without sign-in"):
        make_app(hub, site=None, view_as=new_id(), sign_in=object())
