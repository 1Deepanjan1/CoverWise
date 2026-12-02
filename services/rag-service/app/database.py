from coverwise_common import config
from coverwise_common.db import Database

# Local dev: data/rag.db (SQLite + FTS5). Integration/Azure: PostgreSQL with the pgvector extension.
database = Database(config.database_url("rag"))
IS_POSTGRES = database.engine.dialect.name == "postgresql"
