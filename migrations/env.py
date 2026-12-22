from alembic import context

from backend.config import Settings
from backend.database import database
from backend.models import Base


def migrate(connection):
    context.configure(connection=connection, target_metadata=Base.metadata)
    with context.begin_transaction():
        context.run_migrations()


provided = context.config.attributes.get("connection")
if provided is None:
    engine = database(Settings().database_url)
    with engine.connect() as connection:
        migrate(connection)
    engine.dispose()
else:
    migrate(provided)
