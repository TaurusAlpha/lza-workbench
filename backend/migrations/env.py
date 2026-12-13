"""Run schema migrations against the configured PostgreSQL database."""

from alembic import context

from lza_registry.db import registry_engine
from lza_registry.models import Base

engine = registry_engine()
try:
    if context.is_offline_mode():
        context.configure(dialect=engine.dialect, target_metadata=Base.metadata, literal_binds=True)
        with context.begin_transaction():
            context.run_migrations()
    else:
        with engine.connect() as connection:
            context.configure(connection=connection, target_metadata=Base.metadata)
            with context.begin_transaction():
                context.run_migrations()
finally:
    engine.dispose()
