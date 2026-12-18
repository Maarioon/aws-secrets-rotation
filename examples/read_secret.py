"""How an application reads the rotated database secret."""
import json
import time

import boto3

SECRET_ID = "Oligeks/Prod/Database"
_cache = {"value": None, "at": 0.0}


def get_db_config(force_refresh: bool = False, ttl: int = 300) -> dict:
    """Return the DB config. Call with force_refresh=True after an authentication failure."""
    if force_refresh or _cache["value"] is None or time.time() - _cache["at"] > ttl:
        resp = boto3.client("secretsmanager").get_secret_value(SecretId=SECRET_ID)
        _cache.update(value=json.loads(resp["SecretString"]), at=time.time())
    return _cache["value"]
