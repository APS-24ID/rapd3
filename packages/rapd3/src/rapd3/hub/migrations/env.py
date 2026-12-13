"""Alembic's environment for the hub's store. `rapd3.hub.store` runs it, with its connection."""

from alembic import context

from rapd3.hub.models import Base

connection = context.config.attributes["connection"]
context.configure(
    connection=connection,
    target_metadata=Base.metadata,
    render_as_batch=True,  # SQLite changes a table by copying it
)
with context.begin_transaction():
    context.run_migrations()
