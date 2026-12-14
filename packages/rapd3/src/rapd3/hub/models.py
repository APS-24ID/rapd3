"""The hub's store: its tables, written against SQLAlchemy 2 (rebuild note, section 5.3).

SQLite by default, on the hub host's own disk. Nothing here is SQLite-only, so
PostgreSQL stays possible: JSON columns are the generic type, times are ISO 8601
UTC strings, which sort as times, and ids are object ids as text.

Searched or joined fields are columns; whole documents (a result, a partial
summary, an event's body) are JSON. Result files stay on disk, named by the
result document with their sha256.
"""

from sqlalchemy import JSON, Boolean, Float, ForeignKey, Index, Integer, String, UniqueConstraint
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship

ID = String(24)
TIME = String(32)


class Base(DeclarativeBase):
    pass


class Dataset(Base):
    """A dataset with its own rapd3 id, given at its first signal (decision 29)."""

    __tablename__ = "datasets"

    id: Mapped[str] = mapped_column(ID, primary_key=True)
    created: Mapped[str] = mapped_column(TIME)
    # A repeated signal is matched on the sender's source and its own dataset id.
    source: Mapped[str | None] = mapped_column(String(200))
    source_dataset_id: Mapped[str | None] = mapped_column(String(200))
    kind: Mapped[str] = mapped_column(String(20), default="run")  # run or snapshot
    state: Mapped[str] = mapped_column(String(20), default="complete")
    first: Mapped[int | None] = mapped_column(Integer)
    last: Mapped[int | None] = mapped_column(Integer)
    meta: Mapped[dict] = mapped_column(JSON, default=dict)

    locations: Mapped[list["Location"]] = relationship(
        back_populates="dataset", order_by="Location.id", cascade="all, delete-orphan"
    )

    __table_args__ = (UniqueConstraint("source", "source_dataset_id"),)


class Location(Base):
    """Where a dataset is: a named storage location and a key within it (decision 27)."""

    __tablename__ = "dataset_locations"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    dataset_id: Mapped[str] = mapped_column(ForeignKey("datasets.id"))
    storage: Mapped[str] = mapped_column(String(100))
    key: Mapped[str] = mapped_column(String(1000))
    original: Mapped[bool] = mapped_column(Boolean, default=True)
    added: Mapped[str] = mapped_column(TIME)

    dataset: Mapped[Dataset] = relationship(back_populates="locations")

    __table_args__ = (UniqueConstraint("storage", "key"),)


class Job(Base):
    """One job, always in exactly one stated condition (`JOB_STATES`)."""

    __tablename__ = "jobs"

    id: Mapped[str] = mapped_column(ID, primary_key=True)
    dataset_id: Mapped[str | None] = mapped_column(ForeignKey("datasets.id"))
    question: Mapped[str] = mapped_column(String(50))
    pipeline: Mapped[str] = mapped_column(String(100))
    settings: Mapped[dict] = mapped_column(JSON)
    requester: Mapped[dict] = mapped_column(JSON)
    priority: Mapped[int] = mapped_column(Integer, default=0)
    standard: Mapped[bool] = mapped_column(Boolean, default=False)
    state: Mapped[str] = mapped_column(String(20))
    attempt: Mapped[int] = mapped_column(Integer, default=1)
    worker: Mapped[str | None] = mapped_column(String(100))
    waits_for: Mapped[str | None] = mapped_column(ForeignKey("jobs.id"))
    time_limit_s: Mapped[float] = mapped_column(Float)
    cancel_requested: Mapped[str | None] = mapped_column(String(500))
    queued_at: Mapped[str] = mapped_column(TIME)
    started_at: Mapped[str | None] = mapped_column(TIME)
    ended_at: Mapped[str | None] = mapped_column(TIME)
    step: Mapped[str | None] = mapped_column(String(100))
    reason: Mapped[str | None] = mapped_column(String(2000))
    partial: Mapped[dict | None] = mapped_column(JSON)
    # why no worker has taken it: {"why": "busy" | "none_can", "message", "workers"}
    waiting: Mapped[dict | None] = mapped_column(JSON)
    # files besides images, by the names the pipeline needs: [{"as", "kind": "result",
    # "job_id", "role"} or {"as", "kind": "project_file", "project_id", "name"}]
    inputs: Mapped[list | None] = mapped_column(JSON)
    result_id: Mapped[str | None] = mapped_column(ID)

    __table_args__ = (Index("ix_jobs_state_priority", "state", "priority", "queued_at"),)


class Result(Base):
    """An accepted result: the whole document, and the fields people search by."""

    __tablename__ = "results"

    id: Mapped[str] = mapped_column(ID, primary_key=True)
    job_id: Mapped[str] = mapped_column(ForeignKey("jobs.id"))
    attempt: Mapped[int] = mapped_column(Integer)
    dataset_id: Mapped[str | None] = mapped_column(ForeignKey("datasets.id"))
    question: Mapped[str] = mapped_column(String(50))
    outcome: Mapped[str] = mapped_column(String(20))  # succeeded or negative
    record_hash: Mapped[str] = mapped_column(String(64), unique=True)
    created: Mapped[str] = mapped_column(TIME)
    document: Mapped[dict] = mapped_column(JSON)
    space_group_number: Mapped[int | None] = mapped_column(Integer)
    d_high: Mapped[float | None] = mapped_column(Float)
    percent_possible: Mapped[float | None] = mapped_column(Float)
    negative_reason: Mapped[str | None] = mapped_column(String(100))


class Event(Base):
    """The ordered event log: the source of truth for every live feed (section 10)."""

    __tablename__ = "events"

    seq: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    at: Mapped[str] = mapped_column(TIME)
    kind: Mapped[str] = mapped_column(String(50))
    dataset_id: Mapped[str | None] = mapped_column(ID, index=True)
    job_id: Mapped[str | None] = mapped_column(ID, index=True)
    body: Mapped[dict] = mapped_column(JSON)


class LedgerEntry(Base):
    """The ledger of accepted results' record hashes, chained (ADR 0007)."""

    __tablename__ = "ledger"

    seq: Mapped[int] = mapped_column(Integer, primary_key=True)
    record_hash: Mapped[str] = mapped_column(String(64), unique=True)
    prev_entry_hash: Mapped[str | None] = mapped_column(String(64))
    entry_hash: Mapped[str] = mapped_column(String(64))
    time: Mapped[str] = mapped_column(TIME)


class ProjectFile(Base):
    """A file of a project, such as the model DIMPLE places: kept by the hub, never changed.

    A different file under a name already used is refused, so provenance that names
    a project file by project and name always names the same bytes. Projects
    themselves are records from M2; until then a project id is just an id.
    """

    __tablename__ = "project_files"

    project_id: Mapped[str] = mapped_column(ID, primary_key=True)
    name: Mapped[str] = mapped_column(String(200), primary_key=True)
    kind: Mapped[str] = mapped_column(String(20))  # model, sequence, free_set or other
    # the project file this one is kept for: a reference free set names its model
    goes_with: Mapped[str | None] = mapped_column(String(200), nullable=True)
    sha256: Mapped[str] = mapped_column(String(64))
    size: Mapped[int] = mapped_column(Integer)
    added: Mapped[str] = mapped_column(TIME)


class Worker(Base):
    """A worker the hub knows: added by staff, described by its last `worker.ready`."""

    __tablename__ = "workers"

    name: Mapped[str] = mapped_column(String(100), primary_key=True)
    added: Mapped[str] = mapped_column(TIME)
    removed: Mapped[str | None] = mapped_column(TIME)
    # idle (said ready), busy (holds a job), offline (stopped, or its heartbeat lapsed)
    state: Mapped[str] = mapped_column(String(20), default="offline")
    ready: Mapped[dict | None] = mapped_column(JSON)  # what it takes and has
    ready_at: Mapped[str | None] = mapped_column(TIME)
    idle_since: Mapped[str | None] = mapped_column(TIME)
    job_id: Mapped[str | None] = mapped_column(ID)
    # sha256 of its HTTP token, good only for the job it holds (ADR 0014)
    token_hash: Mapped[str | None] = mapped_column(String(64))
    # sha256 of its Redis password, which Redis accepts as `#<hash>`, so the hub can
    # make the worker's user again if Redis forgets it; the password is not kept
    bus_secret_hash: Mapped[str | None] = mapped_column(String(64))
    # sha256 of a one-time token by which it joins from another machine, and when
    # that token stops working
    join_hash: Mapped[str | None] = mapped_column(String(64))
    join_expires: Mapped[str | None] = mapped_column(TIME)


class Anticipation(Base):
    """A dataset a sender says is coming, before any frame (signalling note, 3.1). Not
    a dataset: it is matched to one when collecting starts, and withdrawn or expired
    otherwise."""

    __tablename__ = "anticipations"

    id: Mapped[str] = mapped_column(ID, primary_key=True)
    received: Mapped[str] = mapped_column(TIME)
    expires: Mapped[str] = mapped_column(TIME)
    source: Mapped[str | None] = mapped_column(String(200))
    source_dataset_id: Mapped[str | None] = mapped_column(String(200))
    sender_ref: Mapped[str | None] = mapped_column(String(200))
    storage: Mapped[str | None] = mapped_column(String(100))
    key: Mapped[str | None] = mapped_column(String(1000))
    kind: Mapped[str | None] = mapped_column(String(20))
    body: Mapped[dict] = mapped_column(JSON, default=dict)
