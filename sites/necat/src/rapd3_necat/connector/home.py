"""Carrying out in the Authenticator what people asked for in rapd3.

Each change may be asked twice, when an answer was lost, so each first looks whether it
is done already. What the Authenticator's interface leaves to its caller is done here:
a sample keeps its project and group in every change, a puck's list follows its samples,
and a puck filled again is a new puck.
"""

from __future__ import annotations

import logging

from rapd3_necat.connector import records
from rapd3_necat.connector.authenticator import Authenticator, Refused
from rapd3_necat.connector.database import Database, oid
from rapd3_necat.connector.scope import Scope

log = logging.getLogger("rapd3_necat.connector")

GONE = {"$nin": [records.GONE, records.GONE.lower()]}
SAID = {"project_name": "a project", "sample_name": "a sample", "group_name": "a group"}


class Home:
    def __init__(
        self, database: Database, authenticator: Authenticator | None, scope: Scope | None = None
    ):
        self.db, self.auth, self.scope = database, authenticator, scope or Scope()

    # Reading

    def read(self, kind: str, source_id: str) -> dict | None:
        """One record as rapd3 has it, or None if there is none, or it is not one to send."""

        def note(text: str) -> None:
            log.info("%s %s: %s", kind, source_id, text)

        if kind == "membership":
            group_id, _, user_id = source_id.partition(":")
            group = self.db.one("groups", group_id)
            if group is None or not self.scope.keeps(kind, group):
                return None
            return records.membership(group, self.db.one("users", user_id))
        document = self.db.one(records.COLLECTIONS[kind], source_id)
        if document is None or not self.scope.keeps(kind, document):
            return None
        puck = self.db.one("pucks", document.get("puck_id")) if kind == "sample" else None
        return records.record(kind, document, puck_name=(puck or {}).get("puck_name"), note=note)

    # Changing

    def carry_out(self, change: dict) -> tuple[str, dict | None]:
        """Do it. Returns the record's id and its fields as they now are."""
        kind, action, source_id = change["kind"], change["action"], change["source_id"]
        if action == "fetch":
            values = self.read(kind, source_id)
            if values is None:
                raise Refused(f"The Authenticator has no {kind} {source_id}")
            return source_id, values
        if self.auth is None:
            raise Refused("The connector was set up to read only")
        if kind == "membership":
            return self._membership(action, source_id, change)
        if action == "make":
            if self.db.one(records.COLLECTIONS[kind], source_id) is None:
                getattr(self, f"_make_{kind}")(source_id, change["values"], change.get("by") or {})
        elif action == "change":
            now = self.read(kind, source_id)
            if now is None:
                raise Refused(f"The {kind} is no longer in the Authenticator")
            self._unchanged(now, change)
            getattr(self, f"_change_{kind}")(source_id, now, change["values"])
        elif action == "retire" and kind == "sample":
            if self.read(kind, source_id) is not None:
                self.auth.call("DELETE", f"/samples/{source_id}")
            return source_id, None
        else:
            raise Refused(f"A {kind} cannot be {action}d in the Authenticator from rapd3")
        values = self.read(kind, source_id)
        if values is None:
            raise Refused(f"The Authenticator did not keep the {kind}")
        return source_id, values

    def _unchanged(self, now: dict, change: dict) -> None:
        """Refuse a change of something another person has changed since it was asked."""
        for field, wanted in change["values"].items():
            was = (change.get("was") or {}).get(field)
            have = now.get(field)
            if not records.same(have, was) and not records.same(have, wanted):
                raise Refused(f"{field} has been changed in the Authenticator meanwhile: {have}")

    def _by(self, by: dict) -> dict:
        """Who asked, as its creator, if the Authenticator knows them."""
        creator = by.get("id") if by.get("kind") == "person" else None
        known = creator and self.db.one("users", creator)
        return {"creator_id": creator} if known else {}

    def _group(self, group_id: str) -> dict:
        group = self.db.one("groups", group_id)
        if group is None or str(group.get("status") or "").upper() == records.GONE:
            raise Refused("The group is no longer in the Authenticator")
        return group

    def _taken(self, collection: str, field: str, name: str, but: str, **where) -> None:
        query = {field: name, "status": GONE, "_id": {"$ne": oid(but)}, **where}
        if next(iter(self.db.find(collection, query, limit=1)), None):
            raise Refused(f"There is already {SAID[field]} named {name}")

    # Users and groups

    def _make_user(self, source_id: str, values: dict, by: dict) -> None:
        self._email_free(values["email"], source_id)
        self.auth.call("POST", "/users", {"_id": source_id, "group_ids": [], **values})

    def _change_user(self, source_id: str, now: dict, values: dict) -> None:
        if values.get("email"):
            self._email_free(values["email"], source_id)
        self.auth.call("PATCH", f"/users/{source_id}", values)

    def _email_free(self, email: str, but: str) -> None:
        other = self.db.user_by_email(email)
        if other is not None and str(other["_id"]) != but:
            raise Refused("Another user in the Authenticator has this email")

    def _make_group(self, source_id: str, values: dict, by: dict) -> None:
        given = {"_id": source_id, "status": "ACTIVE", **values, **self._by(by)}
        self.auth.call("POST", "/groups", given)

    def _change_group(self, source_id: str, now: dict, values: dict) -> None:
        name = values.get("group_name")
        if name and name != now["group_name"]:
            self._taken("groups", "group_name", name, source_id)
            # It renames by name, in every session, project and user that carries it
            self._taken("groups", "group_name", now["group_name"], source_id)
        self.auth.call("PATCH", f"/groups/{source_id}", values)

    # Memberships, which the Authenticator keeps on the group and the user

    def _membership(self, action: str, source_id: str, change: dict) -> tuple[str, dict | None]:
        values = change["values"]
        if action == "make":
            group_id, user_id = values["group_id"], values["user_id"]
        else:
            group_id, _, user_id = source_id.partition(":")
        source_id = records.membership_id(group_id, user_id)
        user = self.db.one("users", user_id)
        if action == "retire":
            if self.db.one("groups", group_id) is not None and user is not None:
                self._leave(self._group(group_id), user_id)
            return source_id, None
        group = self._group(group_id)
        if user is None:
            raise Refused("The person is no longer in the Authenticator")
        now = records.membership(group, user)
        if action == "change":
            if now is None:
                raise Refused("The person is no longer in the group")
            self._unchanged(now, change)
        wanted = set(values.get("roles") or ["member"])
        self._roles_free(group, user_id, wanted)
        path = f"/groups/{group_id}"
        if now is None:
            members = [str(i) for i in group.get("user_ids") or [] if str(i) != user_id]
            if len(members) != len(group.get("user_ids") or []):
                # Listed by the group alone: taken off, so that adding them sets both
                self.auth.call("PATCH", path, {"user_ids": members})
            self.auth.call("PATCH", path, {"user_ids": [*members, user_id]})
        had = set(records.roles(group, user_id))
        told = {}
        for role in ("pi", "contact"):
            if (role in wanted) != (role in had):
                holds = role in wanted
                told[f"{role}_id"] = user_id if holds else None
                told[f"{role}_name"] = user.get("user_name") if holds else None
        if told:
            self.auth.call("PATCH", path, told)
        if ("admin" in wanted) != ("admin" in had):
            method = "PUT" if "admin" in wanted else "DELETE"
            self.auth.call(method, f"{path}/admins/{user_id}")
        kept = self.read("membership", source_id)
        if kept is None:
            raise Refused("The Authenticator did not keep the membership")
        return source_id, kept

    def _roles_free(self, group: dict, user_id: str, wanted: set[str]) -> None:
        """Before anything is done: whether each role can be given."""
        for role, said in (("pi", "PI"), ("contact", "contact")):
            holder = group.get(f"{role}_id")
            if (
                role in wanted
                and holder
                and str(holder) != user_id
                and self.db.one("users", holder)
            ):
                name = group.get(f"{role}_name") or "someone else"
                raise Refused(f"A group has one {said}, now {name}: take the role from them first")
        new_admin = "admin" in wanted and "admin" not in records.roles(group, user_id)
        if new_admin and not self.auth.has_admins():
            raise Refused("This Authenticator does not know group admins yet")

    def _leave(self, group: dict, user_id: str) -> None:
        members = [str(i) for i in group.get("user_ids") or []]
        told: dict = {}
        if user_id in members:
            told["user_ids"] = [i for i in members if i != user_id]
        for role in ("pi", "contact"):  # which it does not clear by itself
            if str(group.get(f"{role}_id")) == user_id:
                told |= {f"{role}_id": None, f"{role}_name": None}
        if told:
            self.auth.call("PATCH", f"/groups/{group['_id']}", told)

    # Projects

    def _make_project(self, source_id: str, values: dict, by: dict) -> None:
        group = self._group(values["group_id"])
        self._taken(
            "projects", "project_name", values["project_name"], source_id, group_id=group["_id"]
        )
        given = {"_id": source_id, "group_name": group["group_name"], **values, **self._by(by)}
        self.auth.call("POST", "/projects", given)

    def _change_project(self, source_id: str, now: dict, values: dict) -> None:
        name = values.get("project_name")
        if name and name != now["project_name"]:
            where = {"group_id": oid(now["group_id"])}
            self._taken("projects", "project_name", name, source_id, **where)
        self.auth.call("PATCH", f"/projects/{source_id}", values)

    # Samples and the pucks that hold them

    def _make_sample(self, source_id: str, values: dict, by: dict) -> None:
        group = self._group(values["group_id"])
        given = {k: v for k, v in values.items() if k not in ("puck_name", "current")}
        given |= {"_id": source_id, "group_name": group["group_name"], **self._by(by)}
        given |= self._project(values.get("project_id"), group)
        if values.get("puck_name"):
            puck = self._puck(group, values["puck_name"], source_id, by)
            self._position_free(puck, values.get("puck_pos"), source_id)
            given["puck_id"] = str(puck["_id"])
        self.auth.call("POST", "/samples", given)
        if values.get("current") is False:
            self._change_sample(source_id, self.read("sample", source_id), {"current": False})

    def _change_sample(self, source_id: str, now: dict, values: dict) -> None:
        document = self.db.one("samples", source_id)
        group = self._group(now["group_id"])
        given = {k: v for k, v in values.items() if k != "puck_name"}
        # Left out, it would take the sample to the group's DEFAULT project
        project_id = values["project_id"] if "project_id" in values else now.get("project_id")
        given |= {"group_id": now["group_id"], **self._project(project_id, group)}
        old = (str(document.get("puck_id") or ""), str(document.get("puck_pos") or ""))
        new = old
        if "puck_name" in values or "puck_pos" in values:
            name = values.get("puck_name", now.get("puck_name"))
            position = values.get("puck_pos", now.get("puck_pos"))
            if name:
                puck = None
                if records.same(name, now.get("puck_name")):
                    puck = self.db.one("pucks", old[0])
                puck = puck or self._puck(group, name, source_id, {})
                self._position_free(puck, position, source_id)
                new = (str(puck["_id"]), str(position or ""))
            else:
                new = ("", "")
                given["puck_name"] = None
            given |= {"puck_id": new[0] or None, "puck_pos": new[1] or None}
        self.auth.call("PATCH", f"/samples/{source_id}", given)
        if new != old:
            self._list(old, source_id, None)
            self._list(new, source_id, source_id)

    def _project(self, project_id: str | None, group: dict) -> dict:
        """The sample's project, by id and name. None is the group's DEFAULT."""
        if not project_id:
            query = {"group_id": group["_id"], "project_name": "DEFAULT"}
            project = next(iter(self.db.find("projects", query, limit=1)), None)
            if project is None:
                return {}
        else:
            project = self.db.one("projects", project_id)
        if project is None or str(project.get("group_id")) != str(group["_id"]):
            raise Refused("The project is no longer in the Authenticator")
        return {"project_id": str(project["_id"]), "project_name": project["project_name"]}

    def _puck(self, group: dict, name: str, sample_id: str, by: dict) -> dict:
        """The group's puck of this name to put a sample in: the one in use, unless all it
        held has been set aside, as it is being filled again; else a new one."""
        name = name.strip().upper()
        query = {"group_id": group["_id"], "puck_name": name, "current": True, "status": GONE}
        puck = next(iter(self.db.find("pucks", query, sort=[("createdAt", -1)], limit=1)), None)
        if puck is not None:
            held = [
                s.get("current", True)
                for s in self.db.find("samples", {"puck_id": puck["_id"], "status": GONE})
                if str(s["_id"]) != sample_id
            ]
            if not held or any(held):
                return puck
            self.auth.call("PATCH", f"/pucks/{puck['_id']}", {"current": False})
        given = {"group_id": str(group["_id"]), "group_name": group["group_name"]}
        given |= {"puck_name": name, **self._by(by)}
        made = self.auth.call("POST", "/pucks", given)
        return {"_id": oid(made["_id"]), "puck_name": made["puck_name"]}

    def _position_free(self, puck: dict, position, sample_id: str) -> None:
        if not position:
            return
        query = {"puck_id": puck["_id"], "puck_pos": str(position), "current": True}
        query |= {"status": GONE, "_id": {"$ne": oid(sample_id)}}
        if other := next(iter(self.db.find("samples", query, limit=1)), None):
            raise Refused(
                f"Position {position} of {puck['puck_name']} holds {other['sample_name']}"
            )

    def _list(self, place: tuple[str, str], sample_id: str, now: str | None) -> None:
        """Bring a puck's own list of its samples in step with one that moved."""
        puck_id, position = place
        puck = self.db.one("pucks", puck_id) if puck_id and position else None
        if puck is None:
            return
        listed = (puck.get("sample_ids") or {}).get(position)
        if now is None and str(listed) != sample_id:
            return  # another has taken its place
        self.auth.call("PATCH", f"/pucks/{puck_id}", {f"sample_ids.{position}": now})
