from coverwise_common import config
from coverwise_common.db import Database

database = Database(config.database_url("notification"))
