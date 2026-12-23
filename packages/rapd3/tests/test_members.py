"""A group's members, over HTTP: what staff, a group's admin and its members may do."""

from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from rapd3.hub.api import API, make_app
from rapd3.hub.hub import Hub
from rapd3.hub.store import open_store

BY = {"kind": "person", "id": "test"}


@pytest.fixture
def world():
    """A group with a PI, an admin and a plain member; another group; and staff."""
    store = open_store()
    hub = Hub(store)
    out = SimpleNamespace(hub=hub, users={}, ask={})
    out.group = hub.records.create("group", {"group_name": "Mine"}, by=BY).id
    out.other = hub.records.create("group", {"group_name": "Theirs"}, by=BY).id
    for name, group, roles in (
        ("Pia", out.group, ["member", "pi"]),
        ("Ada", out.group, ["member", "admin"]),
        ("Max", out.group, ["member"]),
        ("Oda", out.other, ["member", "admin"]),
        ("Stan", None, None),
    ):
        values = {"user_name": name, "email": f"{name.lower()}@example.org", "staff": not group}
        user = hub.records.create("user", values, by=BY).id
        out.users[name] = user
        if group:
            link = {"user_id": user, "group_id": group, "roles": roles}
            hub.records.create("membership", link, by=BY)
        app = make_app(hub, site=None, view_as=user)
        out.ask[name] = TestClient(app, base_url=f"http://127.0.0.1{API}/")
    out.members = f"groups/{out.group}/members"
    yield out
    store.close()


def names(world, who="Stan"):
    return {m["user_name"]: m["roles"] for m in world.ask[who].get(world.members).json()}


def test_members_see_each_other_and_admins_see_emails(world):
    assert names(world, "Max") == {
        "Ada": ["admin", "member"],
        "Max": ["member"],
        "Pia": ["pi", "member"],
    }
    assert [m["user_name"] for m in world.ask["Max"].get(world.members).json()][-1] == "Max"
    emails = lambda who: {  # noqa: E731
        m["user_name"]: m["email"] for m in world.ask[who].get(world.members).json()
    }
    assert emails("Max") == {"Ada": None, "Max": "max@example.org", "Pia": None}
    assert all(emails("Ada").values()) and all(emails("Stan").values())
    assert world.ask["Oda"].get(world.members).status_code == 403


def test_only_an_admin_or_staff_changes_the_members(world):
    new = {"email": "oda@example.org"}
    max_ = f"{world.members}/{world.users['Max']}"
    for who in ("Max", "Pia", "Oda"):
        ask = world.ask[who]
        assert ask.post(world.members, json=new).status_code == 403
        assert ask.patch(max_, json={"roles": ["admin"]}).status_code == 403
        assert ask.delete(max_).status_code == 403
    ada = world.ask["Ada"]
    assert ada.post(world.members, json=new).json() == {"waiting": []}
    assert ada.patch(max_, json={"roles": ["contact"]}).status_code == 200
    assert names(world)["Oda"] == ["member"] and names(world)["Max"] == ["contact", "member"]
    assert ada.delete(max_).status_code == 200
    assert "Max" not in names(world)
    assert world.ask["Max"].get(world.members).status_code == 403
    again = ada.post(world.members, json={"email": "MAX@example.org", "roles": ["admin"]})
    assert again.status_code == 201 and names(world)["Max"] == ["admin", "member"]
    twice = ada.post(world.members, json={"email": "max@example.org"})
    assert twice.status_code == 409 and "already" in twice.text


def test_the_pi_is_the_staffs_to_set(world):
    ada, stan = world.ask["Ada"], world.ask["Stan"]
    pia, max_ = (f"{world.members}/{world.users[n]}" for n in ("Pia", "Max"))
    for refused in (
        ada.patch(max_, json={"roles": ["pi"]}),
        ada.patch(pia, json={"roles": ["member"]}),
        ada.delete(pia),
        ada.post(world.members, json={"email": "oda@example.org", "roles": ["pi"]}),
    ):
        assert refused.status_code == 403 and "beamline staff" in refused.text
    assert ada.patch(pia, json={"roles": ["pi", "admin"]}).status_code == 200
    assert stan.patch(max_, json={"roles": ["pi"]}).status_code == 200


def test_a_group_keeps_an_admin_unless_staff_say_otherwise(world):
    ada = world.ask["Ada"]
    me = f"{world.members}/{world.users['Ada']}"
    for last in (ada.delete(me), ada.patch(me, json={"roles": ["member"]})):
        assert last.status_code == 409 and "only admin" in last.text
    ada.patch(f"{world.members}/{world.users['Max']}", json={"roles": ["admin"]})
    assert ada.patch(me, json={"roles": ["member"]}).status_code == 200
    assert ada.delete(f"{world.members}/{world.users['Max']}").status_code == 403  # at once
    assert world.ask["Stan"].delete(f"{world.members}/{world.users['Max']}").status_code == 200


def test_someone_new_is_made_a_user_on_probation(world):
    ada = world.ask["Ada"]
    new = {"email": "nia@example.org"}
    unknown = ada.post(world.members, json=new)
    assert unknown.status_code == 404 and "give their name" in unknown.text
    assert ada.post(world.members, json=new | {"user_name": "Nia"}).status_code == 201
    nia = next(m for m in ada.get(world.members).json() if m["user_name"] == "Nia")
    assert nia["status"] == "PROBATION"
    by_staff = {"email": "bea@example.org", "user_name": "Bea"}
    assert world.ask["Stan"].post(world.members, json=by_staff).status_code == 201
    bea = next(m for m in ada.get(world.members).json() if m["user_name"] == "Bea")
    assert bea["status"] == "ACTIVE"
    for bad in ({}, {"email": "not an email"}):
        assert ada.post(world.members, json=bad).status_code == 422
    assert ada.post(world.members, json={"user_id": world.users["Oda"]}).status_code == 403


def test_users_are_the_staffs_but_each_may_correct_their_name(world):
    ada, stan = world.ask["Ada"], world.ask["Stan"]
    me, max_ = (f"users/{world.users[n]}" for n in ("Ada", "Max"))
    assert ada.get("users").status_code == 403 and ada.get(max_).status_code == 403
    assert ada.post("users", json={"user_name": "X"}).status_code == 403
    assert ada.patch(me, json={"user_name": "Ada Example"}).status_code == 200
    for theirs in ({"email": "x@example.org"}, {"staff": True}, {"status": "ACTIVE"}):
        assert ada.patch(me, json=theirs).status_code == 403, theirs
    assert ada.patch(max_, json={"user_name": "Y"}).status_code == 403
    assert [u["user_name"] for u in stan.get("users", params={"search": "max@"}).json()["users"]]
    assert stan.patch(max_, json={"staff": True}).status_code == 200
    assert stan.get(f"{max_}/groups").json() == [
        {"group_id": world.group, "group_name": "Mine", "roles": ["member"]}
    ]


def test_staff_do_not_lock_themselves_out(world):
    stan = world.ask["Stan"]
    me = f"users/{world.users['Stan']}"
    assert stan.patch(me, json={"staff": False}).status_code == 403
    assert stan.patch(me, json={"staff": None}).status_code == 403
    assert stan.post(f"{me}/retire").status_code == 403


def test_an_admin_corrects_a_groups_institution_only(world):
    ada = world.ask["Ada"]
    group = f"groups/{world.group}"
    assert ada.patch(group, json={"institution": "Example University"}).status_code == 200
    assert ada.patch(group, json={"group_name": "New"}).status_code == 403
    assert world.ask["Max"].patch(group, json={"institution": "X"}).status_code == 403
    assert ada.post(f"{group}/retire").status_code == 403
    me = ada.get("me").json()["person"]["groups"]
    assert me == [{"group_id": world.group, "group_name": "Mine", "admin": True}]


def test_a_search_takes_text_as_it_is(world):
    stan = world.ask["Stan"]
    found = lambda text: [  # noqa: E731
        g["group_name"] for g in stan.get("groups", params={"search": text}).json()["groups"]
    ]
    assert found("mIn") == ["Mine"] and found(".*") == []


def test_without_sign_in_no_one_is_shown_who_people_are(world):
    anyone = TestClient(make_app(world.hub, site=None), base_url=f"http://127.0.0.1{API}/")
    assert anyone.get(world.members).status_code == 403
    assert anyone.post(world.members, json={"email": "a@example.org"}).status_code == 403
    assert anyone.get(f"users/{world.users['Ada']}/groups").status_code == 403
