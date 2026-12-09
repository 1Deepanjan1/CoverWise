from coverwise_common.db import Database

from . import settings

database = Database(settings.database_url())
