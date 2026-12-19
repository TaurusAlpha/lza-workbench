"""Run schema migrations against the configured PostgreSQL database."""

import sys

from alembic import context
from alembic.script.revision import RevisionError
from alembic.util.exc import CommandError

from lza_registry.db import registry_engine
from lza_registry.models import Base

_REMOVED_REVISION_GUIDANCE = """\
Database schema revision error: the existing database references a removed Alembic revision.
During greenfield development, schema changes are consolidated into the single `0001_registry`
baseline, and normal startup never resets the database automatically.

To recover a local development stack:
  Run `make reset` from the repository root to recreate the local PostgreSQL volume,
  regenerate `deploy/.env`, and rebuild the stack.
  Note: resetting invalidates existing worker credentials and requires re-enrollment.

For a non-disposable database, inspect `alembic_version` or restore a matching backup instead.
"""


def run_migrations() -> None:
    """Execute migrations and provide actionable guidance if a revision was removed."""
    try:
        context.run_migrations()
    except CommandError as exc:
        if isinstance(exc.__cause__, RevisionError) or "Can't locate revision" in str(exc):
            print(_REMOVED_REVISION_GUIDANCE, file=sys.stderr)
        raise


engine = registry_engine()
try:
    if context.is_offline_mode():
        context.configure(dialect=engine.dialect, target_metadata=Base.metadata, literal_binds=True)
        with context.begin_transaction():
            run_migrations()
    else:
        with engine.connect() as connection:
            context.configure(connection=connection, target_metadata=Base.metadata)
            with context.begin_transaction():
                run_migrations()
finally:
    engine.dispose()
