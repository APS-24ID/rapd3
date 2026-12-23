"""A group's members: who they are, and adding, changing and removing them.

A group's **admins** look after its members; staff look after every group. An admin
may add someone, by their email, make a member a contact or an admin, and remove one.
The PI is for staff to name, and a group is not left by its last admin except by
staff, so that someone there can always act.

Someone new to rapd3 is made a user as they are added, on probation until staff make
them active. rapd3 keeps no passwords: they sign in through the site's own provider.
"""

import re
from typing import TYPE_CHECKING

from pymongo import ASCENDING

from rapd3.hub.access import Forbidden, Viewer
from rapd3.hub.errors import BadSettings, Conflict, NotFound
from rapd3.hub.models import ChangeRequest, Group, Membership, PeopleRecord, User
from rapd3.hub.store import Tx

if TYPE_CHECKING:
    from rapd3.hub.hub import Hub

ORDER = ("pi", "admin", "contact", "member")
EMAIL = re.compile(r"[^@\s]+@[^@\s]+\.[^@\s]+")
Done = PeopleRecord | ChangeRequest


def _roles(roles: list[str]) -> list[str]:
    """Everyone in a group is a member of it, whatever else they are."""
    return [r for r in ("member", "pi", "contact", "admin") if r == "member" or r in roles]


class Members:
    def __init__(self, hub: "Hub"):
        self.hub = hub

    def of(self, group_id: str, viewer: Viewer | None) -> list[dict]:
        """The group's members by name, its PI and admins first. Their emails are for
        its admins, staff, and each person's own."""
        full = viewer is None or viewer.manages(group_id)

        def body(tx: Tx) -> list[dict]:
            self._group(tx, group_id)
            found = tx.find(
                Membership, {"group_id": group_id, "retired": None}, sort=[("id", ASCENDING)]
            )
            out = []
            for membership in found:
                user = tx.get(User, membership.values["user_id"])
                if user is None or user.retired:
                    continue
                seen = full or user.id == viewer.id
                out.append(
                    {
                        "user_id": user.id,
                        "user_name": user.values["user_name"],
                        "email": user.values.get("email") if seen else None,
                        "status": user.values["status"] if seen else None,
                        "roles": sorted(membership.values["roles"], key=ORDER.index),
                    }
                )
            return sorted(
                out,
                key=lambda m: (min(map(ORDER.index, m["roles"])) > 1, m["user_name"].lower()),
            )

        return self.hub._read(body)

    def groups_of(self, user_id: str) -> list[dict]:
        """The groups in use that a user is in, by name."""

        def body(tx: Tx) -> list[dict]:
            if tx.get(User, user_id) is None:
                raise NotFound(f"no user {user_id}")
            out = []
            for m in tx.find(Membership, {"user_id": user_id, "retired": None}):
                group = tx.get(Group, m.values["group_id"])
                if group is not None and not group.retired:
                    name = group.values["group_name"]
                    roles = sorted(m.values["roles"], key=ORDER.index)
                    out.append({"group_id": group.id, "group_name": name, "roles": roles})
            return sorted(out, key=lambda g: g["group_name"].lower())

        return self.hub._read(body)

    def add(
        self,
        group_id: str,
        *,
        email: str | None = None,
        user_id: str | None = None,
        user_name: str | None = None,
        roles: list[str],
        by: dict,
        viewer: Viewer | None = None,
    ) -> list[Done]:
        """Add someone: a user by id (for staff) or by email, or someone new by name and
        email. Gives each record made or changed, or asked for."""
        email, roles = (email or "").strip(), _roles(roles)
        if not user_id and not EMAIL.fullmatch(email):
            raise BadSettings("give the person's email")
        if user_id and viewer is not None and not viewer.staff:
            raise Forbidden("give the person's email")
        records = self.hub.records

        def body(tx: Tx) -> list[Done]:
            self._group(tx, group_id, in_use=True)
            self._may(tx, viewer, group_id, None, set(), set(roles))
            done: list[Done] = []
            user = tx.get(User, user_id) if user_id else self._by_email(tx, email)
            if user is None and user_id:
                raise NotFound(f"no user {user_id}")
            if user is not None and user.retired:
                raise Conflict("this person's account has been retired: ask beamline staff")
            if user is None:
                if self._asked(tx, email):
                    raise Conflict("this person has just been asked for, and is waiting")
                if not (user_name or "").strip():
                    raise NotFound("rapd3 knows no one by this email: give their name to add them")
                staff = viewer is None or viewer.staff
                new = {
                    "user_name": user_name,
                    "email": email,
                    "status": "ACTIVE" if staff else "PROBATION",
                }
                user = records.create_in(tx, "user", new, by=by, group_id=group_id)
                done.append(user)
            made = isinstance(user, ChangeRequest)
            wanted = {"user_id": user.record_id if made else user.id, "group_id": group_id}
            held = tx.find_one(Membership, wanted)
            if held is None:
                values = wanted | {"roles": roles}
                done.append(records.create_in(tx, "membership", values, by=by))
            elif held.retired:
                again = {"roles": roles}
                done.append(
                    records.retire_in(tx, "membership", held.id, False, by=by, values=again)
                )
            else:
                raise Conflict(f"{user.values['user_name']} is in this group already")
            return done

        return self.hub._write(body)

    def set_roles(
        self, group_id: str, user_id: str, roles: list[str], *, by: dict, viewer=None
    ) -> Done:
        roles = _roles(roles)

        def body(tx: Tx) -> Done:
            held = self._held(tx, group_id, user_id)
            self._may(tx, viewer, group_id, held, set(held.values["roles"]), set(roles))
            return self.hub.records.edit_in(tx, "membership", held.id, {"roles": roles}, by=by)

        return self.hub._write(body)

    def remove(self, group_id: str, user_id: str, *, by: dict, viewer=None) -> Done:
        def body(tx: Tx) -> Done:
            held = self._held(tx, group_id, user_id)
            self._may(tx, viewer, group_id, held, set(held.values["roles"]), set())
            return self.hub.records.retire_in(tx, "membership", held.id, True, by=by)

        return self.hub._write(body)

    # Inside

    def _may(self, tx: Tx, viewer, group_id: str, held, was: set[str], now: set[str]) -> None:
        """Whether someone may change a member's roles so; none for one who leaves."""
        if viewer is None or viewer.staff:
            return
        if not viewer.manages(group_id):
            raise Forbidden("this is for the group's admins and beamline staff")
        if "pi" in was ^ now:
            raise Forbidden("the group's PI is set by beamline staff")
        if "admin" in was - now:
            others = tx.find(Membership, {"group_id": group_id, "retired": None, "roles": "admin"})
            if all(m.id == held.id for m in others):
                raise Conflict("this is the group's only admin: make someone else one first")

    def _group(self, tx: Tx, group_id: str, *, in_use: bool = False) -> Group:
        group = tx.get(Group, group_id)
        if group is None:
            raise NotFound(f"no group {group_id}")
        if in_use and group.retired:
            raise Conflict("this group is retired")
        return group

    def _held(self, tx: Tx, group_id: str, user_id: str) -> Membership:
        self._group(tx, group_id)
        held = tx.find_one(Membership, {"group_id": group_id, "user_id": user_id, "retired": None})
        if held is None:
            raise NotFound("this person is not in the group")
        return held

    def _by_email(self, tx: Tx, email: str) -> User | None:
        """The user of an email, whatever its capitals: one in use before one retired."""
        same = {"$regex": f"^{re.escape(email)}$", "$options": "i"}
        found = tx.find(User, {"email": same}, sort=[("id", ASCENDING)])
        in_use = [u for u in found if not u.retired]
        if len(in_use) > 1:
            raise Conflict("more than one user has this email: ask beamline staff")
        return next(iter(in_use or found), None)

    def _asked(self, tx: Tx, email: str) -> bool:
        waiting = tx.find(ChangeRequest, {"record": "user", "action": "make", "state": "waiting"})
        return any((r.values.get("email") or "").lower() == email.lower() for r in waiting)
