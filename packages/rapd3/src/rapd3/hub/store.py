"""Opening the hub's store, and bringing its schema up to date.

The schema is changed only by migrations (`rapd3/hub/migrations/versions`), run
when the store is opened, so upgrading rapd3 upgrades the store. SQLite is set
for one writer process: write-ahead logging, foreign keys on, and every
transaction taking the write lock at its start, so that two writes never
interleave (the ledger's chain depends on it).
"""

from pathlib import Path

from alembic import command
from alembic.config import Config
from alembic.runtime.migration import MigrationContext
from alembic.script import ScriptDirectory
from sqlalchemy import Engine, create_engine, event
from sqlalchemy.orm import sessionmaker

MIGRATIONS = Path(__file__).with_name("migrations")
WRITE = "rapd3_write"  # the execution option that marks a transaction that writes


def _config(connection=None) -> Config:
    config = Config()
    config.set_main_option("script_location", str(MIGRATIONS))
    if connection is not None:
        config.attributes["connection"] = connection
    return config


def engine_for(url: str) -> Engine:
    engine = create_engine(url)
    if engine.dialect.name == "sqlite":

        @event.listens_for(engine, "connect")
        def _connect(dbapi_connection, _record):
            dbapi_connection.isolation_level = None  # transactions begun below, not by sqlite3
            cursor = dbapi_connection.cursor()
            for pragma in (
                "journal_mode=WAL",
                "foreign_keys=ON",
                "busy_timeout=5000",
                "synchronous=NORMAL",
            ):
                cursor.execute(f"PRAGMA {pragma}")
            cursor.close()

        @event.listens_for(engine, "begin")
        def _begin(connection):
            # A write takes the lock at its start; a read does not wait for writers.
            write = connection.get_execution_options().get(WRITE)
            connection.exec_driver_sql("BEGIN IMMEDIATE" if write else "BEGIN")

    return engine


def upgrade(engine: Engine) -> None:
    with engine.connect().execution_options(**{WRITE: True}) as connection, connection.begin():
        command.upgrade(_config(connection), "head")


def current_revision(engine: Engine) -> str | None:
    with engine.connect() as connection:
        return MigrationContext.configure(connection).get_current_revision()


def head_revision() -> str:
    return ScriptDirectory.from_config(_config()).get_current_head()


def open_store(path: Path | str) -> sessionmaker:
    """A session factory on the store at `path` (a file, or a database URL), migrated."""
    url = str(path) if "://" in str(path) else f"sqlite:///{Path(path).resolve()}"
    if url.startswith("sqlite:///"):
        Path(url.removeprefix("sqlite:///")).parent.mkdir(parents=True, exist_ok=True)
    engine = engine_for(url)
    upgrade(engine)
    return sessionmaker(engine, expire_on_commit=False)
