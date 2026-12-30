"""NE-CAT's connector, between a hub and a stand-in for the Authenticator.

The stand-in does what the Authenticator was read to do, oddities included. To check
both against the Authenticator's own code, run it on an empty database of its own and
name it: RAPD3_TEST_AUTHENTICATOR="http://127.0.0.1:3099 KEY mongodb://... DATABASE".
Every test then empties that database, so it refuses a name without `test` in it.
"""

import json
import os
import re
import threading
import time
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import httpx
import pytest
from bson import ObjectId
from fastapi.testclient import TestClient
from pymongo import MongoClient, ReturnDocument, monitoring

from rapd3.hub.api import API, make_app
from rapd3.hub.hub import Hub as Rapd3
from rapd3.hub.store import open_store
from rapd3_necat.cli import main
from rapd3_necat.connector import records
from rapd3_necat.connector.authenticator import Authenticator, Away
from rapd3_necat.connector.config import load
from rapd3_necat.connector.database import WATCHED, Database, Lost, Streams
from rapd3_necat.connector.follow import Connector, Hub
from rapd3_necat.connector.home import Home
from rapd3_necat.connector.scope import Only, Scope
from rapd3_necat.sender.config import ConfigError

STAFF = {"kind": "person", "id": "test"}
LINKS = re.compile(r"(^_id|_id)$")


class StandIn:
    """The Authenticator's answers, for what the connector asks of it."""

    def __init__(self, db, admins: bool = True):
        self.db, self.admins, self.away = db, admins, False
        self.asked: list[str] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        if self.away:
            raise httpx.ConnectError("refused")
        if request.headers.get("x-api-key") != "key":
            return httpx.Response(401, json={"message": "Unauthorized"})
        path = request.url.path.strip("/").split("/")
        self.asked.append(f"{request.method} {path[0]}")
        body = self._typed(json.loads(request.content)) if request.content else {}
        if "admins" in path:
            if not self.admins:
                return httpx.Response(404, json={"message": "Cannot PUT"})
            return self._answer(self._admin(request.method, path))
        name = {"POST": "make", "PATCH": "change", "DELETE": "drop"}[request.method]
        args = [ObjectId(path[1])] if len(path) > 1 else []
        return self._answer(getattr(self, f"{name}_{path[0]}")(*args, body))

    def _answer(self, out) -> httpx.Response:
        if isinstance(out, str):
            return httpx.Response(200, json={"status": "error", "error": {"message": out}})
        data = json.loads(json.dumps(out, default=str))
        return httpx.Response(200, json={"status": "success", "data": data})

    def _typed(self, body: dict) -> dict:
        def ids(v):
            return ObjectId(v) if isinstance(v, str) and ObjectId.is_valid(v) else v

        out = {}
        for k, v in body.items():
            if LINKS.search(k) or k.startswith("sample_ids."):
                v = ids(v)
            elif k.endswith("_ids"):
                v = [ids(i) for i in v]
            out[k] = v
        return out

    def _new(self, collection: str, body: dict, **defaults) -> dict:
        document = defaults | body | {"createdAt": datetime.now(UTC)}
        self.db[collection].insert_one(document)
        return document

    def _set(self, collection: str, key, body: dict) -> dict | None:
        after = ReturnDocument.AFTER
        return self.db[collection].find_one_and_update(
            {"_id": key}, {"$set": body}, return_document=after
        )

    def make_users(self, body):
        return self._new("users", body, status="PROBATION", staff=False, group_ids=[])

    def change_users(self, key, body):
        return self._set("users", key, body) or "User not found"

    def make_groups(self, body):
        if self.db.groups.find_one({"group_name": body["group_name"]}):
            return f"Group {body['group_name']} already exists"
        group = self._new("groups", body, user_ids=[], admin_ids=[])
        given = {"group_id": group["_id"], "group_name": body["group_name"]}
        self._new("projects", given, project_name="DEFAULT", status="CREATED")
        return group

    def change_groups(self, key, body):
        old = self.db.groups.find_one({"_id": key})
        new = self._set("groups", key, body)
        if "user_ids" in body:  # it keeps users in step, but neither PI nor contact
            for i in set(body["user_ids"]) - set(old["user_ids"]):
                self.db.users.update_one({"_id": i}, {"$addToSet": {"group_ids": key}})
            for i in set(old["user_ids"]) - set(body["user_ids"]):
                self.db.users.update_one({"_id": i}, {"$pull": {"group_ids": key}})
                self.db.groups.update_one({"_id": key}, {"$pull": {"admin_ids": i}})
        return new

    def _admin(self, method, path):
        if not ObjectId.is_valid(path[1]):
            return "Not a valid id"
        how = "$addToSet" if method == "PUT" else "$pull"
        self.db.groups.update_one(
            {"_id": ObjectId(path[1])}, {how: {"admin_ids": ObjectId(path[3])}}
        )
        return {}

    def make_projects(self, body):
        same = {"group_id": body["group_id"], "project_name": body["project_name"]}
        if self.db.projects.find_one(same):
            return f"Project {body['project_name']} already exists."
        return self._new("projects", body, ligand="none", element="none", status="CREATED")

    def change_projects(self, key, body):
        return self._set("projects", key, body) or "Project not found"

    def _named_lately(self, group_id, name):
        since = datetime.now(UTC) - timedelta(days=7)
        query = {"group_id": group_id, "sample_name": name, "current": True}
        return self.db.samples.find_one(
            query | {"status": {"$ne": "DELETED"}, "createdAt": {"$gt": since}}
        )

    def make_samples(self, body):
        if self._named_lately(body["group_id"], body["sample_name"]):
            return "Sample already created"
        if puck := self.db.pucks.find_one({"_id": body.get("puck_id")}):
            body["puck_name"] = puck["puck_name"]
        sample = self._new("samples", body, status="CREATED", current=True)
        if puck and body.get("puck_pos"):
            self._set("pucks", puck["_id"], {f"sample_ids.{body['puck_pos']}": sample["_id"]})
        return sample

    def change_samples(self, key, body):
        old = self.db.samples.find_one({"_id": key})
        if not body.get("project_id"):  # moved without a word
            default = {"group_id": body.get("group_id"), "project_name": "DEFAULT"}
            if project := self.db.projects.find_one(default):
                body["project_id"] = project["_id"]
        name = body.get("sample_name")
        if name and name != old["sample_name"] and self._named_lately(body["group_id"], name):
            return "Sample already exists"
        return self._set("samples", key, body)

    def drop_samples(self, key, _):
        old = self.db.samples.find_one({"_id": key})
        if old["status"] != "CREATED":
            return "Sample cannot be deleted"
        if old.get("puck_id"):
            self._set("pucks", old["puck_id"], {f"sample_ids.{old['puck_pos']}": None})
        return self._set("samples", key, {"status": "DELETED", "current": False})

    def make_pucks(self, body):
        body["puck_name"] = body["puck_name"].upper()
        same = {"group_id": body["group_id"], "puck_name": body["puck_name"], "current": True}
        if self.db.pucks.find_one(same):
            return "Puck already created"
        empty = {str(n): None for n in range(1, 17)}
        return self._new("pucks", body, sample_ids=empty, status="CREATED", current=True)

    def change_pucks(self, key, body):
        return self._set("pucks", key, body)


@pytest.fixture
def world(mongod, mongo_database):
    """The Authenticator with a group, its PI and a member, a project and a filled puck;
    and a hub, joined by the connector."""
    real = os.environ.get("RAPD3_TEST_AUTHENTICATOR")
    if real:
        url, key, mongo, name = real.split()
        assert "test" in name, "this database is emptied by the tests"
        client = MongoClient(mongo)
        for collection in (*WATCHED, "deletedusers", "counters"):
            client[name][collection].delete_many({})
        stand, auth = None, Authenticator(url, key)
    else:
        mongo, name = mongod.url, f"{mongo_database}_auth"
        client = MongoClient(mongo)
        for collection in WATCHED:
            client[name].create_collection(collection)
        stand = StandIn(client[name])
        http = httpx.Client(
            transport=httpx.MockTransport(stand), base_url="http://a", headers={"x-api-key": "key"}
        )
        auth = Authenticator("", "", http=http)
    db = client[name]
    out = SimpleNamespace(db=db, stand=stand, auth=auth, url=mongo, name=name)
    out.group, out.pi, out.ada, out.bo, out.project, out.puck, out.sample = (
        ObjectId() for _ in range(7)
    )
    out.default = ObjectId()
    then = datetime(2026, 1, 5, 9, tzinfo=UTC)
    made = {"createdAt": then}
    db.groups.insert_one(
        {
            "_id": out.group,
            "group_name": "Example",
            "short_name": "example",
            "inst_short": "exu",
            "institution": "Example University",
            "status": "active",
            "user_ids": [out.pi, out.ada],
            "pi_id": out.pi,
            "pi_name": "Pia",
            "contact_id": None,
            "dewar_names": ["left out"],
        }
    )
    for key, user, groups in (
        (out.pi, "Pia", [out.group]),
        (out.ada, "Ada", [out.group]),
        (out.bo, "Bo", []),
    ):
        db.users.insert_one(
            {
                "_id": key,
                "user_name": user,
                "email": f"{user}@Example.org",
                "status": "ACTIVE",
                "staff": False,
                "group_ids": groups,
                "group_names": ["Example"] * len(groups),
                "pass": "HASH-of-a-password",
                "pass_history": ["HASH-before"],
                "phone": "555",
            }
        )
    place = {"group_id": out.group, "group_name": "Example"}
    db.projects.insert_many(
        [
            {"_id": out.default, "project_name": "DEFAULT", "status": "CREATED", **place},
            {
                "_id": out.project,
                "project_name": "lyso",
                "status": "CREATED",
                "ligand": "none",
                "element": "Se",
                "pdbs": [""],
                "protein_seq": ["MKV"],
                "collection_type": "Native",
                "unit_cell": dict.fromkeys(("a", "b", "c", "alpha", "beta", "gamma"), 0),
                "min_res": 0,
                **place,
            },
        ]
    )
    held = {str(n): None for n in range(1, 17)} | {"1": out.sample}
    puck = {"puck_name": "EX-1", "current": True, "status": "CREATED", "sample_ids": held}
    db.pucks.insert_one({"_id": out.puck, **puck, **place, **made})
    db.samples.insert_one(
        {
            "_id": out.sample,
            "sample_name": "a_1",
            "project_id": out.project,
            "puck_id": out.puck,
            "puck_name": "EX-1",
            "puck_pos": "1",
            "status": "CREATED",
            "current": True,
            "comments": ["first"],
            **place,
            **made,
        }
    )
    db.sessions.insert_one(
        {
            "_id": ObjectId(),
            "session_number": 7,
            "beamline": "X",
            "start_time": then,
            "end_time": then + timedelta(days=1),
            "status": "created",
            **place,
        }
    )
    store = open_store()
    out.rapd3 = Rapd3(store)
    token = out.rapd3.connectors.add("authenticator")
    out.http = TestClient(
        make_app(out.rapd3, site=None),
        base_url=f"http://127.0.0.1{API}/connector/",
        headers={"Authorization": f"Bearer {token}"},
    )
    out.home = Home(Database(mongo, name), auth)
    out.connector = Connector(out.home, Hub("", "", http=out.http))
    out.http.put("description", json=records.description(True)).raise_for_status()
    out.sent = out.connector.compare_all()

    def ask(kind, action, *args, **kw):
        """Ask as staff, have it carried out, and give what became of it."""
        done = getattr(out.rapd3.records, action)(kind, *args, by=STAFF, **kw)
        out.connector.carry_changes()
        (one,) = out.rapd3.connectors.requests(record_id=done.record_id, open_only=False, limit=1)
        return one

    def values(kind, key):
        return out.rapd3.records.get(kind, str(key)).values

    out.ask, out.values = ask, values
    yield out
    store.close()
    client.close()


def test_every_record_arrives_as_rapd3_keeps_it(world):
    assert dict(world.sent) == {
        "user": 3,
        "group": 1,
        "membership": 2,
        "session": 1,
        "project": 2,
        "sample": 1,
    }
    project = world.values("project", world.project)
    assert project["element"] == "Se" and project["collection_type"] == "NATIVE"
    for blank in ("ligand", "unit_cell", "min_res"):
        assert project[blank] is None, blank
    assert project["pdbs"] == [] and project["protein_seq"] == ["MKV"]
    sample = world.values("sample", world.sample)
    assert (sample["puck_name"], sample["puck_pos"]) == ("EX-1", "1")
    assert sample["project_id"] == str(world.project) and sample["comments"] == ["first"]
    (session,) = world.rapd3.records.find("session")
    assert session.values["start_time"] == "2026-01-05T09:00:00.000+00:00"
    assert session.values["status"] == "CREATED"
    members = {m["user_name"]: m["roles"] for m in world.rapd3.members.of(str(world.group), None)}
    assert members == {"Pia": ["pi", "member"], "Ada": ["member"]}


def test_a_membership_needs_both_ends(world):
    world.db.groups.update_one({"_id": world.group}, {"$push": {"user_ids": world.bo}})
    assert world.connector.compare_all()["membership"] == 2
    world.db.users.update_one({"_id": world.ada}, {"$set": {"group_ids": []}})
    assert world.connector.compare_all()["membership"] == 1
    assert [m["user_name"] for m in world.rapd3.members.of(str(world.group), None)] == ["Pia"]


def test_what_is_left_out_is_noted():
    noted = []
    group = str(ObjectId())
    take = lambda kind, **d: records.record(kind, d, note=noted.append)  # noqa: E731
    assert take("sample", sample_name="a") is None and "without a group" in noted[-1]
    assert take("sample", group_id=group, sample_name="a", status="DELETED") is None
    odd = take("sample", group_id=group, sample_name="a", status="lost")
    assert "status" not in odd and "LOST" in noted[-1]
    cell = {"a": 10, "b": 10, "c": 10, "alpha": 90, "beta": 90, "gamma": 0}
    assert "unit_cell" not in take("project", group_id=group, project_name="p", unit_cell=cell)
    assert "unit cell" in noted[-1]


def test_no_password_hash_is_ever_read(world):
    """The database is asked for `users` only without them (ADR 0009)."""

    class Listener(monitoring.CommandListener):
        def __init__(self):
            self.asked, self.answers = [], []

        def started(self, event):
            command = event.command
            if command.get("find") == "users" or command.get("aggregate") == "users":
                self.asked.append(command)

        def succeeded(self, event):
            self.answers.append(str(event.reply))

        def failed(self, event):
            pass

    listener = Listener()
    client = MongoClient(world.url, event_listeners=[listener])
    home = Home(Database("", world.name, client=client), world.auth)
    streams = Streams(home.db)
    connector = Connector(home, world.connector.hub)
    connector.compare_all()
    world.db.users.update_one({"_id": world.ada}, {"$set": {"pass": "HASH-new", "phone": "1"}})
    changed = _changes(streams)
    assert ("users", str(world.ada)) in changed
    connector.send_changed(changed)
    home.db.user_by_email("ADA@example.org")
    streams.close()
    assert len(listener.asked) >= 4 and "HASH" not in "".join(listener.answers)
    for command in listener.asked:
        if "find" in command:
            fields = command["projection"]
            assert fields.get("pass") == 0 or (1 in fields.values() and "pass" not in fields)
    client.close()


def _changes(streams, tries=100):
    out = set()
    for _ in range(tries):
        out |= streams.changed()
        if out:
            return out
        time.sleep(0.05)
    raise AssertionError("no change came")


def test_what_changes_there_is_followed(world):
    streams = Streams(world.home.db)

    def follow():
        world.connector.send_changed(_changes(streams))

    world.db.pucks.update_one({"_id": world.puck}, {"$set": {"puck_name": "EX-2"}})
    follow()
    assert world.values("sample", world.sample)["puck_name"] == "EX-2"
    world.db.groups.update_one({"_id": world.group}, {"$set": {"contact_id": world.ada}})
    follow()
    assert "contact" in _member(world, "Ada")["roles"]
    world.db.groups.update_one({"_id": world.group}, {"$pull": {"user_ids": world.ada}})
    follow()
    assert _member(world, "Ada") is None
    world.db.projects.delete_one({"_id": world.project})
    follow()
    assert world.rapd3.records.get("project", str(world.project)).retired
    world.db.users.delete_one({"_id": world.pi})
    follow()
    assert world.rapd3.members.of(str(world.group), None) == []
    streams.close()


def _member(world, name):
    found = world.rapd3.members.of(str(world.group), None)
    return next((m for m in found if m["user_name"] == name), None)


# Projects


def test_a_project_is_made_changed_and_kept(world):
    group = str(world.group)
    new = {"group_id": group, "project_name": "new", "spacegroup": "P21", "ligand": "ATP"}
    made = world.ask("project", "create", new)
    assert made.state == "accepted", made.reason
    there = world.db.projects.find_one({"_id": ObjectId(made.record_id)})
    assert there["group_name"] == "Example" and there["ligand"] == "ATP"
    assert world.values("project", made.record_id)["spacegroup"] == "P21"
    cell = {"a": 40, "b": 50, "c": 60, "alpha": 90, "beta": 95.5, "gamma": 90}
    changed = world.ask(
        "project", "edit", made.record_id, {"unit_cell": cell, "ligand": None, "pdbs": ["1abc"]}
    )
    assert changed.state == "accepted", changed.reason
    there = world.db.projects.find_one({"_id": ObjectId(made.record_id)})
    assert there["unit_cell"]["beta"] == 95.5 and there["spacegroup"] == "P21"
    assert world.values("project", made.record_id)["ligand"] is None
    again = world.ask("project", "create", new)
    assert again.state == "refused" and "already a project named new" in again.reason
    renamed = world.ask("project", "edit", made.record_id, {"project_name": "lyso"})
    assert renamed.state == "refused"


def test_what_changed_meanwhile_is_not_overwritten(world):
    world.db.projects.update_one({"_id": world.project}, {"$set": {"spacegroup": "P1"}})
    late = world.ask("project", "edit", str(world.project), {"spacegroup": "P21"})
    assert late.state == "refused" and "meanwhile: P1" in late.reason
    assert world.db.projects.find_one({"_id": world.project})["spacegroup"] == "P1"


def test_asked_twice_a_record_is_made_once(world):
    """As when the answer to the first was lost."""
    group, key = str(world.group), str(ObjectId())
    for kind, values in (
        ("project", {"group_id": group, "project_name": "once"}),
        ("sample", {"group_id": group, "sample_name": "once", "puck_name": "EX-9"}),
        ("user", {"user_name": "Cy", "email": "cy@example.org", "status": "PROBATION"}),
    ):
        change = {"kind": kind, "action": "make", "source_id": key, "values": values, "was": {}}
        first, second = (world.home.carry_out(change) for _ in range(2))
        assert first == second and first[0] == key
        assert world.db[records.COLLECTIONS[kind]].count_documents({"_id": ObjectId(key)}) == 1


# Samples and pucks


def _new_sample(world, name, position, puck="EX-1", **more):
    new = {"group_id": str(world.group), "sample_name": name, "puck_name": puck}
    return world.ask("sample", "create", new | {"puck_pos": position} | more)


def test_a_sample_goes_in_its_puck(world):
    made = _new_sample(world, "a_2", "2", "ex-1", project_id=str(world.project))
    assert made.state == "accepted", made.reason
    assert world.values("sample", made.record_id)["puck_name"] == "EX-1"
    puck = world.db.pucks.find_one({"_id": world.puck})
    assert puck["sample_ids"]["2"] == ObjectId(made.record_id)
    held = _new_sample(world, "a_3", "2")
    assert held.state == "refused" and "Position 2 of EX-1 holds a_2" in held.reason
    other = _new_sample(world, "b_1", "1", "EX-7", conditions="cold")
    assert other.state == "accepted", other.reason
    there = world.db.samples.find_one({"_id": ObjectId(other.record_id)})
    assert there["project_id"] == world.default and there["conditions"] == "cold"
    assert world.values("sample", other.record_id)["project_id"] == str(world.default)


def test_a_change_of_a_sample_leaves_the_rest_of_it(world):
    """Its project above all, which the Authenticator would change without a word."""
    done = world.ask("sample", "edit", str(world.sample), {"comments": ["x", "y"]})
    assert done.state == "accepted", done.reason
    there = world.db.samples.find_one({"_id": world.sample})
    assert there["project_id"] == world.project and there["puck_id"] == world.puck
    assert there["comments"] == ["x", "y"] and there["sample_name"] == "a_1"


def test_a_sample_moves_and_the_pucks_follow(world):
    where = {"puck_name": "EX-5", "puck_pos": "4"}
    done = world.ask("sample", "edit", str(world.sample), where)
    assert done.state == "accepted", done.reason
    there = world.db.samples.find_one({"_id": world.sample})
    puck = world.db.pucks.find_one({"puck_name": "EX-5"})
    assert there["puck_id"] == puck["_id"] and there["puck_pos"] == "4"
    assert puck["sample_ids"]["4"] == world.sample
    assert world.db.pucks.find_one({"_id": world.puck})["sample_ids"]["1"] is None
    out = world.ask("sample", "edit", str(world.sample), {"puck_name": None, "puck_pos": None})
    assert out.state == "accepted", out.reason
    assert world.values("sample", world.sample)["puck_name"] is None
    assert world.db.pucks.find_one({"_id": puck["_id"]})["sample_ids"]["4"] is None


def test_a_puck_filled_again_is_a_new_puck(world):
    """What was in it is set aside and stays with the puck it was in."""
    aside = world.ask("sample", "edit", str(world.sample), {"current": False})
    assert aside.state == "accepted", aside.reason
    made = _new_sample(world, "b_1", "1")
    assert made.state == "accepted", made.reason
    second = _new_sample(world, "b_2", "2")
    pucks = list(world.db.pucks.find({"puck_name": "EX-1"}))
    assert sorted(p["current"] for p in pucks) == [False, True]
    new = next(p for p in pucks if p["current"])
    assert new["sample_ids"]["1"] == ObjectId(made.record_id)
    assert new["sample_ids"]["2"] == ObjectId(second.record_id)
    assert world.db.samples.find_one({"_id": world.sample})["puck_id"] == world.puck


def test_a_sample_is_retired_unless_it_was_used(world):
    gone = world.ask("sample", "retire", str(world.sample))
    assert gone.state == "accepted", gone.reason
    assert world.db.samples.find_one({"_id": world.sample})["status"] == "DELETED"
    assert world.rapd3.records.get("sample", str(world.sample)).retired
    back = world.ask("sample", "restore", str(world.sample))
    assert back.state == "refused"
    used = _new_sample(world, "a_2", "2")
    world.db.samples.update_one(
        {"_id": ObjectId(used.record_id)}, {"$set": {"status": "COLLECTED"}}
    )
    kept = world.ask("sample", "retire", used.record_id)
    assert kept.state == "refused" and "cannot be deleted" in kept.reason


# Groups, users and memberships


def test_a_member_is_added_given_roles_and_removed(world):
    group, bo = str(world.group), str(world.bo)
    members = world.rapd3.members
    members.add(group, email="bo@example.org", roles=["member"], by=STAFF)
    world.connector.carry_changes()
    assert _member(world, "Bo")["roles"] == ["member"]
    there = world.db.users.find_one({"_id": world.bo})
    assert there["group_ids"] == [world.group] and there["group_names"] in (["Example"], [])
    members.set_roles(group, bo, ["contact", "admin"], by=STAFF)
    world.connector.carry_changes()
    assert _member(world, "Bo")["roles"] == ["admin", "contact", "member"]
    kept = world.db.groups.find_one({"_id": world.group})
    assert kept["contact_id"] == world.bo and kept["admin_ids"] == [world.bo]
    assert kept["pi_id"] == world.pi  # who has not been touched
    members.remove(group, bo, by=STAFF)
    world.connector.carry_changes()
    assert _member(world, "Bo") is None
    kept = world.db.groups.find_one({"_id": world.group})
    assert kept["contact_id"] is None and kept["admin_ids"] == []
    assert world.db.users.find_one({"_id": world.bo})["group_ids"] == []
    members.add(group, email="bo@example.org", roles=["admin"], by=STAFF)
    world.connector.carry_changes()
    assert _member(world, "Bo")["roles"] == ["admin", "member"]


def test_a_group_has_one_pi(world):
    world.rapd3.members.set_roles(str(world.group), str(world.ada), ["pi"], by=STAFF)
    world.connector.carry_changes()
    (refused,) = world.rapd3.connectors.requests()
    assert "one PI, now Pia" in refused.reason
    assert world.db.groups.find_one({"_id": world.group})["pi_id"] == world.pi


def test_an_authenticator_without_admins_says_so(world):
    if world.stand is None:
        pytest.skip("it has them")
    world.stand.admins = False
    add = {"email": "bo@example.org", "by": STAFF}
    world.rapd3.members.add(str(world.group), roles=["admin"], **add)
    world.connector.carry_changes()
    (refused,) = world.rapd3.connectors.requests()
    assert "does not know group admins" in refused.reason
    assert world.db.groups.find_one({"_id": world.group})["user_ids"] == [world.pi, world.ada]


def test_someone_new_is_made_a_user_and_a_member(world):
    world.rapd3.members.add(
        str(world.group), email="nia@example.org", user_name="Nia", roles=["member"], by=STAFF
    )
    world.connector.carry_changes()
    assert world.rapd3.connectors.requests() == []
    assert _member(world, "Nia")["email"] == "nia@example.org"
    there = world.db.users.find_one({"email": "nia@example.org"})
    assert not there.get("pass") and there["group_ids"] == [world.group]
    user = {"user_name": "Ada Two", "email": "ADA@example.org"}
    same = world.ask("user", "create", user)
    assert same.state == "refused" and "has this email" in same.reason


def test_a_group_is_made_and_renamed(world):
    new = {
        "group_name": "Second",
        "short_name": "second",
        "inst_short": "exu",
        "institution": "Example University",
    }
    made = world.ask("group", "create", new)
    assert made.state == "accepted", made.reason
    twin = world.ask("group", "create", new)
    assert twin.state == "refused" and "exists" in twin.reason
    renamed = world.ask("group", "edit", made.record_id, {"group_name": "Third"})
    assert renamed.state == "accepted", renamed.reason
    clash = world.ask("group", "edit", made.record_id, {"group_name": "Example"})
    assert clash.state == "refused" and "already a group" in clash.reason


# The connector itself


def test_while_the_authenticator_is_away_a_change_waits(world):
    if world.stand is None:
        pytest.skip("it is there")
    world.stand.away = True
    world.rapd3.records.edit("project", str(world.project), {"spacegroup": "P1"}, by=STAFF)
    with pytest.raises(Away):
        world.connector.carry_changes()
    assert world.rapd3.connectors.requests()[0].state == "waiting"
    world.stand.away = False
    world.connector.carry_changes()
    assert world.values("project", world.project)["spacegroup"] == "P1"


def test_an_answer_rapd3_cannot_take_holds_nothing_up(world, monkeypatch):
    whole = world.home.carry_out

    def odd(change):
        source_id, values = whole(change)
        return source_id, values | {"min_res": -1}

    monkeypatch.setattr(world.home, "carry_out", odd)
    done = world.ask("project", "edit", str(world.project), {"spacegroup": "P1"})
    assert done.state == "accepted"
    assert world.values("project", world.project)["spacegroup"] == "P1"


def test_a_missing_session_is_fetched(world):
    key = ObjectId()
    world.rapd3.add_dataset(storage="d", key="/1", meta={"session_id": str(key)})
    world.db.sessions.insert_one({"_id": key, "group_id": world.group, "session_number": 8})
    world.connector.carry_changes()
    assert world.values("session", key)["session_number"] == 8


def test_it_runs_until_told_to_stop(world):
    stop = threading.Event()
    thread = threading.Thread(target=world.connector.run, args=(stop,), daemon=True)
    thread.start()
    try:
        deadline = time.monotonic() + 30
        time.sleep(1)
        world.db.projects.update_one({"_id": world.project}, {"$set": {"project_name": "seen"}})
        world.rapd3.records.edit("sample", str(world.sample), {"conditions": "wet"}, by=STAFF)
        while time.monotonic() < deadline:
            if (
                world.values("project", world.project)["project_name"] == "seen"
                and world.values("sample", world.sample)["conditions"] == "wet"
            ):
                break
            time.sleep(0.1)
        else:
            raise AssertionError("neither way in 30 s")
    finally:
        stop.set()
        thread.join(20)
    assert not thread.is_alive()


def test_read_only_nothing_can_be_asked(world):
    described = records.description(False)
    world.http.put("description", json=described).raise_for_status()
    from rapd3.hub.errors import Conflict

    with pytest.raises(Conflict, match="the Authenticator keeps spacegroup"):
        world.rapd3.records.edit("project", str(world.project), {"spacegroup": "P1"}, by=STAFF)
    assert not any(k["make"] or k["retire"] for k in described["kinds"].values())


def test_the_settings(tmp_path, world, capsys):
    from pathlib import Path

    example = Path(__file__).parents[1] / "examples" / "connector.toml"
    config = load(example)
    assert config.authenticator and config.database == "remote"
    url = tmp_path / "url"
    url.write_text(world.url)
    url.chmod(0o644)
    site = tmp_path / "c.toml"
    site.write_text(
        f'[rapd3]\nurl = "http://x"\ntoken_file = "t"\n'
        f'[database]\nurl_file = "{url}"\nname = "{world.name}"\n'
    )
    assert main(["connector", "look", "--config", str(site)]) == 2
    assert "chmod 600" in capsys.readouterr().err
    url.chmod(0o600)
    assert main(["connector", "look", "--config", str(site)]) == 0
    said = capsys.readouterr().out
    assert "membership: 2" in said and "HASH" not in said
    site.write_text(site.read_text() + "colour = 1\n")
    with pytest.raises(ConfigError, match="colour"):
        load(site)


@pytest.fixture
def two(world):
    """Another group, with a project and a sample of its own and the only recent sessions:
    on beamline Y, and on X. The first group's session is an old one on X."""
    world.other, world.recent, world.elsewhere = ObjectId(), ObjectId(), ObjectId()
    place = {"group_id": world.other, "group_name": "Other"}
    names = {"group_name": "Other", "short_name": "other", "inst_short": "o", "institution": "O"}
    world.db.groups.insert_one(
        {"_id": world.other, "status": "ACTIVE", "user_ids": [world.bo], **names}
    )
    world.db.users.update_one({"_id": world.bo}, {"$set": {"group_ids": [world.other]}})
    world.db.projects.insert_one({"_id": ObjectId(), "project_name": "p", **place})
    world.db.samples.insert_one({"_id": ObjectId(), "sample_name": "s_1", **place})
    recent = {"start_time": datetime(2026, 11, 1, tzinfo=UTC), "status": "CREATED", **place}
    world.db.sessions.insert_many(
        [
            {"_id": world.recent, "session_number": 8, "beamline": "Y", **recent},
            {"_id": world.elsewhere, "session_number": 9, "beamline": "X", **recent},
        ]
    )
    return world


def _only(world, **kw):
    """What a connector with these limits sends to an empty rapd3, by kind."""
    home = Home(world.home.db, None, Scope(Only(**kw)))
    world.sent = {}

    class Listens:
        def call(self, method, path, body=None):
            if method == "PUT":
                world.sent.setdefault(path.split("/")[-1], set()).update(body["records"])
                return {"refused": {}}
            return {"retired": []}

    world.limited = Connector(home, Listens())
    return {k: n for k, n in world.limited.compare_all().items() if n}


NOVEMBER = datetime(2026, 11, 1, tzinfo=UTC)


def test_only_some_sessions_bring_only_their_groups(two):
    everything = {"user": 3, "group": 2, "membership": 3, "session": 3, "project": 3, "sample": 2}
    assert _only(two) == everything
    found = _only(two, beamlines=("Y",), since=NOVEMBER)
    assert found == {"user": 1, "group": 1, "membership": 1, "session": 1, "project": 1} | {
        "sample": 1
    }
    assert two.sent["session"] == {str(two.recent)} and two.sent["user"] == {str(two.bo)}
    assert two.sent["group"] == {str(two.other)}
    assert _only(two, since=NOVEMBER)["session"] == 2
    assert _only(two, beamlines=("X",))["group"] == 2
    assert _only(two, beamlines=("Z",)) == {}
    without = _only(two, beamlines=("Y",), since=NOVEMBER, people=False)
    assert without == {"group": 1, "session": 1, "project": 1, "sample": 1}


def test_what_is_not_kept_is_not_sent_when_it_changes_nor_fetched(two):
    _only(two, beamlines=("Y",), since=NOVEMBER, people=False)
    home = two.limited.home
    assert home.read("session", str(two.recent)) and home.read("group", str(two.other))
    for kind, key in (
        ("session", two.elsewhere),
        ("group", two.group),
        ("project", two.project),
        ("sample", two.sample),
        ("user", two.bo),
        ("membership", f"{two.other}:{two.bo}"),
    ):
        assert home.read(kind, str(key)) is None, kind


def test_a_new_session_brings_its_group_with_all_it_has(two):
    _only(two, beamlines=("Y",), since=NOVEMBER, people=False)
    changed = {("sessions", str(two.recent))}
    two.limited.send_changed(changed)  # the same groups: nothing to start again for
    new = {"group_id": two.group, "session_number": 10, "beamline": "Y", "start_time": NOVEMBER}
    key = two.db.sessions.insert_one(new).inserted_id
    with pytest.raises(Lost):
        two.limited.send_changed({("sessions", str(key))})
    assert two.limited.compare_all()["project"] == 3
    assert str(two.sample) in two.sent["sample"]


def test_the_limits_are_checked(tmp_path):
    site = tmp_path / "c.toml"
    start = '[rapd3]\nurl = "http://x"\ntoken_file = "t"\n[database]\nurl_file = "u"\nname = "n"\n'
    site.write_text(start)
    assert load(site).only == Only()
    site.write_text(start + '[only]\nbeamlines = ["Y"]\nsince = 2026-11-01\npeople = false\n')
    assert load(site).only == Only(("Y",), NOVEMBER, False)
    for wrong, said in (
        ('beamlines = "Y"', "beamlines"),
        ('since = "2026-11-01"', "since"),
        ('people = "no"', "people"),
        ("beamline = 1", "unknown"),
    ):
        site.write_text(f"{start}[only]\n{wrong}\n")
        with pytest.raises(ConfigError, match=said):
            load(site)
