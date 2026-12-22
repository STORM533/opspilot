"""Wait for dependencies before migration or worker registration on an empty cluster."""

import os
import sys
import time

import redis
from sqlalchemy import create_engine
from sqlalchemy.exc import SQLAlchemyError

worker = sys.argv[1] == "worker"
engine = create_engine(os.environ["DATABASE_URL"], connect_args={"connect_timeout": 3})
queue = redis.Redis(host="opspilot-redis", socket_connect_timeout=3, socket_timeout=3)
deadline = time.monotonic() + 150
while time.monotonic() < deadline:
    try:
        with engine.connect() as db:
            if worker:
                db.exec_driver_sql("SELECT seen_at FROM worker_heartbeat LIMIT 0")
                queue.ping()
            else:
                db.exec_driver_sql("SELECT 1")
        break
    except (SQLAlchemyError, redis.RedisError):
        time.sleep(2)
else:
    raise SystemExit("Timed out waiting for dependencies")
