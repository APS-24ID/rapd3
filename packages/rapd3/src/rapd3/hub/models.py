"""The hub's records, as kept in MongoDB (ADR 0015).

Each kind of record is a dataclass with its collection, the attribute kept as the
document's `_id`, the attributes that hold object ids, and its shape version.
In Python every id is its 24-hex string; in MongoDB a valid one is a BSON object
id, the same id the outlet's records and remote use (ADR 0001). Times are ISO 8601
UTC strings with milliseconds, which sort as times.

Searched fields are top-level fields; whole documents (a result, a partial
summary, an event's body) are kept as they are. Result files stay on disk, named
by the result document with their sha256.
"""

from dataclasses import dataclass, field, fields
from typing import Any, ClassVar

from bson import ObjectId

from rapd3.hub.people import (
    Fields,
    GroupFields,
    MembershipFields,
    ProjectFields,
    SampleFields,
    SessionFields,
    UserFields,
)


def oid(value):
    """An id as MongoDB keeps it: an object id if it is one, otherwise as given."""
    if isinstance(value, str) and ObjectId.is_valid(value) and len(value) == 24:
        return ObjectId(value)
    return value


def plain(value):
    if isinstance(value, list):
        return [plain(v) for v in value]
    return str(value) if isinstance(value, ObjectId) else value


class Record:
    collection: ClassVar[str]
    primary: ClassVar[str] = "id"  # the attribute kept as `_id`
    ids: ClassVar[frozenset[str]] = frozenset()  # attributes that hold object ids
    shape: ClassVar[int] = 1  # the version of the document's shape (`v`)

    @property
    def pk(self):
        return getattr(self, self.primary)

    def to_doc(self) -> dict:
        doc: dict[str, Any] = {"_id": self.encode_value(self.primary, self.pk), "v": self.shape}
        for f in fields(self):
            if f.name != self.primary:
                doc[f.name] = self.encode_value(f.name, getattr(self, f.name))
        return doc

    @classmethod
    def from_doc(cls, doc: dict):
        known = {f.name for f in fields(cls)}
        values = {k: plain(v) if k in cls.ids else v for k, v in doc.items() if k in known}
        values[cls.primary] = plain(doc["_id"])
        return cls(**values)

    @classmethod
    def encode_value(cls, name: str, value):
        if name in cls.ids:
            if isinstance(value, dict):  # an operator, such as {"$in": [...]}
                return {
                    op: [oid(v) for v in arg] if isinstance(arg, list) else oid(arg)
                    for op, arg in value.items()
                }
            if isinstance(value, list):
                return [oid(v) for v in value]
            return oid(value)
        return value

    @classmethod
    def encode(cls, query: dict) -> dict:
        """A filter written with the record's attribute names, as MongoDB takes it."""
        out = {}
        for name, value in query.items():
            if name.startswith("$"):
                out[name] = value
            else:
                out["_id" if name == cls.primary else name] = cls.encode_value(name, value)
        return out


@dataclass(kw_only=True)
class Location:
    """Where a dataset is: a named storage location and a key within it (decision 27)."""

    storage: str
    key: str
    original: bool = True
    added: str | None = None


@dataclass(kw_only=True)
class Dataset(Record):
    """A dataset with its own rapd3 id, given at its first signal (decision 29). Its
    locations are kept inside it; no two datasets hold the same location."""

    collection: ClassVar[str] = "datasets"
    ids: ClassVar[frozenset[str]] = frozenset({"id"})

    id: str
    created: str
    # A repeated signal is matched on the sender's source and its own dataset id.
    source: str | None = None
    source_dataset_id: str | None = None
    kind: str = "run"  # run or snapshot
    state: str = "complete"
    first: int | None = None
    last: int | None = None
    meta: dict = field(default_factory=dict)
    locations: list[Location] = field(default_factory=list)

    def to_doc(self) -> dict:
        doc = super().to_doc()
        doc["locations"] = [
            {"storage": loc.storage, "key": loc.key, "original": loc.original, "added": loc.added}
            for loc in self.locations
        ]
        return doc

    @classmethod
    def from_doc(cls, doc: dict) -> "Dataset":
        found = super().from_doc(doc)
        found.locations = [Location(**loc) for loc in doc.get("locations", [])]
        return found


@dataclass(kw_only=True)
class Job(Record):
    """One job, always in exactly one stated condition (`JOB_STATES`)."""

    collection: ClassVar[str] = "jobs"
    ids: ClassVar[frozenset[str]] = frozenset(
        {"id", "dataset_id", "waits_for", "result_id", "supersedes"}
    )

    id: str
    dataset_id: str | None = None
    question: str
    pipeline: str
    settings: dict = field(default_factory=dict)
    requester: dict = field(default_factory=dict)
    priority: int = 0
    standard: bool = False
    state: str
    attempt: int = 1
    worker: str | None = None
    waits_for: str | None = None
    time_limit_s: float
    cancel_requested: str | None = None
    queued_at: str
    started_at: str | None = None
    ended_at: str | None = None
    step: str | None = None
    reason: str | None = None
    partial: dict | None = None
    # why no worker has taken it: {"why": "busy" | "none_can", "message", "workers"}
    waiting: dict | None = None
    # files besides images, by the names the pipeline needs: [{"as", "kind": "result",
    # "job_id", "role"} or {"as", "kind": "project_file", "project_id", "name"}]
    inputs: list | None = None
    result_id: str | None = None
    # the result this job is run to correct: its own result supersedes that one
    supersedes: str | None = None


@dataclass(kw_only=True)
class Result(Record):
    """An accepted result: the whole document, and the fields people search by."""

    collection: ClassVar[str] = "results"
    ids: ClassVar[frozenset[str]] = frozenset({"id", "job_id", "dataset_id"})

    id: str
    job_id: str
    attempt: int
    dataset_id: str | None = None
    question: str
    outcome: str  # succeeded or negative
    record_hash: str
    created: str
    document: dict
    space_group_number: int | None = None
    d_high: float | None = None
    percent_possible: float | None = None
    negative_reason: str | None = None


@dataclass(kw_only=True)
class Share(Record):
    """A link that opens one result for someone with no account (`shares.py`)."""

    collection: ClassVar[str] = "shares"
    ids: ClassVar[frozenset[str]] = frozenset({"id", "result_id"})

    id: str
    result_id: str
    mode: str  # view, or download
    token_hash: str  # sha256 of its token
    by: dict
    made: str
    expires: str
    ended: str | None = None
    ended_by: dict | None = None
    opened: int = 0
    downloaded: int = 0
    last_used: str | None = None


@dataclass(kw_only=True)
class Event(Record):
    """The ordered event log: the source of truth for every live feed (section 10).
    Its `_id` is its place in the log, given in the order transactions commit."""

    collection: ClassVar[str] = "events"
    primary: ClassVar[str] = "seq"
    ids: ClassVar[frozenset[str]] = frozenset({"dataset_id", "job_id"})

    seq: int
    at: str
    kind: str
    dataset_id: str | None = None
    job_id: str | None = None
    body: dict = field(default_factory=dict)


@dataclass(kw_only=True)
class LedgerEntry(Record):
    """The ledger of accepted results' record hashes, chained (ADR 0007)."""

    collection: ClassVar[str] = "ledger"
    primary: ClassVar[str] = "seq"

    seq: int
    record_hash: str
    prev_entry_hash: str | None = None
    entry_hash: str
    time: str


@dataclass(kw_only=True)
class ProjectFile(Record):
    """A file of a project, such as the model DIMPLE places: kept by the hub, never changed.

    A different file under a name already used is refused, so provenance that names
    a project file by project and name always names the same bytes. Projects
    themselves are records from M2; until then a project id is just an id.
    """

    collection: ClassVar[str] = "project_files"
    ids: ClassVar[frozenset[str]] = frozenset({"id", "project_id"})

    id: str
    project_id: str
    name: str
    kind: str  # model, sequence, free_set or other
    # the project file this one is kept for: a reference free set names its model
    goes_with: str | None = None
    sha256: str
    size: int
    added: str


@dataclass(kw_only=True)
class Worker(Record):
    """A worker the hub knows: added by staff, described by its last `worker.ready`."""

    collection: ClassVar[str] = "workers"
    primary: ClassVar[str] = "name"
    ids: ClassVar[frozenset[str]] = frozenset({"job_id"})

    name: str
    added: str
    removed: str | None = None
    # idle (said ready), busy (holds a job), offline (stopped, or its heartbeat lapsed)
    state: str = "offline"
    ready: dict | None = None  # what it takes and has
    ready_at: str | None = None
    idle_since: str | None = None
    job_id: str | None = None
    # sha256 of its HTTP token, good only for the job it holds (ADR 0014)
    token_hash: str | None = None
    # sha256 of its Redis password, which Redis accepts as `#<hash>`, so the hub can
    # make the worker's user again if Redis forgets it; the password is not kept
    bus_secret_hash: str | None = None
    # sha256 of a one-time token by which it joins from another machine, and when
    # that token stops working
    join_hash: str | None = None
    join_expires: str | None = None


@dataclass(kw_only=True)
class Anticipation(Record):
    """A dataset a sender says is coming, before any frame (signalling note, 3.1). Not
    a dataset: it is matched to one when collecting starts, and withdrawn or expired
    otherwise."""

    collection: ClassVar[str] = "anticipations"
    ids: ClassVar[frozenset[str]] = frozenset({"id"})

    id: str
    received: str
    expires: str
    source: str | None = None
    source_dataset_id: str | None = None
    sender_ref: str | None = None
    storage: str | None = None
    key: str | None = None
    kind: str | None = None
    body: dict = field(default_factory=dict)


@dataclass(kw_only=True)
class Picture(Record):
    """A picture of the crystal, taken at the beamline before a collection (ADR 0024).
    Known by the beamline's record, the point and when it was taken; which dataset it
    belongs to is worked out when it is read. Never changed. Its bytes are apart, in
    `PictureFile`, so that a list reads none."""

    collection: ClassVar[str] = "pictures"
    ids: ClassVar[frozenset[str]] = frozenset({"id"})

    id: str
    received: str
    taken_at: str
    record_id: str
    beamline: str | None = None
    point: int | None = None  # of a multipoint record, from 0
    session_id: str | None = None
    sample_id: str | None = None
    mount_seq: int | None = None  # the beamline's count of mounts
    series_unique_id: str | None = None
    action: str | None = None  # what was collected, in the beamline's word
    kind: str | None = None  # and in rapd3's; none for one it does not record
    omega: float | None = None
    kappa: float | None = None
    phi: float | None = None
    zoom: float | None = None
    um_per_px: list | None = None  # across and down
    beam_px: list | None = None  # from the top left
    sample_um: list | None = None
    dark: bool | None = None  # as the beamline marks it
    name: str | None = None  # its file's, at the beamline
    media_type: str
    width: int
    height: int
    size: int


@dataclass(kw_only=True)
class PictureFile(Record):
    """A picture's bytes, under the picture's id."""

    collection: ClassVar[str] = "picture_files"
    ids: ClassVar[frozenset[str]] = frozenset({"id"})

    id: str
    content: bytes


@dataclass(kw_only=True)
class PeopleRecord(Record):
    """A record of people and samples: what every kind shares. Its own fields are
    `values`, checked by `fields_model` (`people.py`) and kept at the top of the
    document, where they are searched."""

    kind: ClassVar[str]
    fields_model: ClassVar[type[Fields]]

    id: str
    created: str
    updated: str
    # The feed it came from and the feed's own id for it; none if made in rapd3
    source: str | None = None
    source_id: str | None = None
    # The fields the feed sends: it keeps those, and rapd3 may edit the rest
    fed: list[str] = field(default_factory=list)
    # When its feed removed it, or someone here did. Kept, never deleted.
    retired: str | None = None
    values: dict = field(default_factory=dict)

    def to_doc(self) -> dict:
        doc = super().to_doc()
        values = doc.pop("values")
        return doc | {k: self.encode_value(k, v) for k, v in values.items()}

    @classmethod
    def from_doc(cls, doc: dict):
        found = super().from_doc(doc)
        found.values = {
            k: plain(doc[k]) if k in cls.ids else doc[k]
            for k in cls.fields_model.model_fields
            if k in doc
        }
        return found


class User(PeopleRecord):
    collection = "users"
    kind = "user"
    fields_model = UserFields
    ids = frozenset({"id"})


class Group(PeopleRecord):
    collection = "groups"
    kind = "group"
    fields_model = GroupFields
    ids = frozenset({"id"})


class Membership(PeopleRecord):
    collection = "memberships"
    kind = "membership"
    fields_model = MembershipFields
    ids = frozenset({"id", "user_id", "group_id"})


class Session(PeopleRecord):
    collection = "beam_sessions"  # `sessions` holds who is signed in (sign_in.py)
    kind = "session"
    fields_model = SessionFields
    ids = frozenset({"id", "group_id", "support_id"})


class Project(PeopleRecord):
    collection = "projects"
    kind = "project"
    fields_model = ProjectFields
    ids = frozenset({"id", "group_id", "session_ids"})


class Sample(PeopleRecord):
    collection = "samples"
    kind = "sample"
    fields_model = SampleFields
    ids = frozenset({"id", "group_id", "project_id", "session_ids"})


@dataclass(kw_only=True)
class Change(Record):
    """One change to a record of people or samples: its history, never changed itself."""

    collection: ClassVar[str] = "record_changes"
    ids: ClassVar[frozenset[str]] = frozenset({"id", "record_id"})

    id: str
    record: str  # the record's kind
    record_id: str
    at: str
    by: dict  # {"kind": "person" or "feed", "id", ...}
    action: str  # created, changed, retired or restored
    changes: dict = field(default_factory=dict)  # field: [before, after]


@dataclass(kw_only=True)
class SheetUpload(Record):
    """A sample sheet as it was uploaded, and what saving it did."""

    collection: ClassVar[str] = "sheet_uploads"
    ids: ClassVar[frozenset[str]] = frozenset({"id", "group_id"})

    id: str
    group_id: str
    at: str
    by: dict
    name: str
    sha256: str
    content: bytes
    counts: dict = field(default_factory=dict)


@dataclass(kw_only=True)
class Connector(Record):
    """A program that brings an outside system's records in, and carries changes back
    (`connectors.py`, ADR 0021). Its name is the `source` of the records it sends."""

    collection: ClassVar[str] = "connectors"
    primary: ClassVar[str] = "name"

    name: str
    added: str
    removed: str | None = None
    token_hash: str | None = None  # sha256 of its token
    description: dict = field(default_factory=dict)  # as `connectors.Description`
    described: str | None = None
    heard: str | None = None  # when it last asked for changes


@dataclass(kw_only=True)
class ChangeRequest(Record):
    """A change asked of the system a record lives in, kept with its answer."""

    collection: ClassVar[str] = "change_requests"
    ids: ClassVar[frozenset[str]] = frozenset({"id", "record_id", "group_id"})

    id: str
    connector: str
    record: str  # the record's kind
    record_id: str  # for one to be made, the id it is to have
    action: str  # make, change, retire, restore, or fetch: one the hub lacks
    system: str | None = None  # the home's name, for people, when it was asked
    name: str | None = None  # what the record is called, for a person
    group_id: str | None = None
    values: dict = field(default_factory=dict)  # the home's fields, as asked for
    was: dict = field(default_factory=dict)  # and as they were, of a change
    own: dict = field(default_factory=dict)  # rapd3's own fields of a record to be made
    by: dict
    at: str
    state: str = "waiting"  # then accepted, refused or withdrawn
    reason: str | None = None
    answered: str | None = None
    seen: str | None = None  # when someone dismissed its refusal


PEOPLE: dict[str, type[PeopleRecord]] = {
    c.kind: c for c in (User, Group, Membership, Session, Project, Sample)
}

RECORDS: tuple[type[Record], ...] = (
    *PEOPLE.values(),
    Change,
    SheetUpload,
    Connector,
    ChangeRequest,
    Dataset,
    Job,
    Result,
    Share,
    Event,
    LedgerEntry,
    ProjectFile,
    Worker,
    Anticipation,
    Picture,
    PictureFile,
)
