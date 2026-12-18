"""Single-user PostgreSQL rotation for AWS Secrets Manager."""
import json
import logging

import boto3

log = logging.getLogger()
log.setLevel(logging.INFO)

EXCLUDED = "/@\"\\'`:;$ "


def lambda_handler(event, _context, client=None):
    client = client or boto3.client("secretsmanager")
    arn, token, step = event["SecretId"], event["ClientRequestToken"], event["Step"]

    meta = client.describe_secret(SecretId=arn)
    if not meta.get("RotationEnabled"):
        raise ValueError(f"rotation is not enabled for {arn}")
    versions = meta["VersionIdsToStages"]
    if token not in versions:
        raise ValueError(f"version {token} has no stage for {arn}")
    if "AWSCURRENT" in versions[token]:
        log.info("version %s already AWSCURRENT", token)
        return
    if "AWSPENDING" not in versions[token]:
        raise ValueError(f"version {token} is not AWSPENDING")

    {"createSecret": create_secret, "setSecret": set_secret, "testSecret": test_secret, "finishSecret": finish_secret}[step](client, arn, token)


def _get(client, arn, stage, token=None):
    kw = {"SecretId": arn, "VersionStage": stage}
    if token:
        kw["VersionId"] = token
    return json.loads(client.get_secret_value(**kw)["SecretString"])


def create_secret(client, arn, token):
    current = _get(client, arn, "AWSCURRENT")
    try:
        _get(client, arn, "AWSPENDING", token)
        log.info("createSecret: pending version already exists")
        return
    except client.exceptions.ResourceNotFoundException:
        pass
    new_pw = client.get_random_password(PasswordLength=32, ExcludeCharacters=EXCLUDED)["RandomPassword"]
    current["password"] = new_pw
    client.put_secret_value(SecretId=arn, ClientRequestToken=token, SecretString=json.dumps(current), VersionStages=["AWSPENDING"])


def _connect(cfg):
    import pg8000.native  # imported lazily: only needed inside the VPC runtime

    return pg8000.native.Connection(
        user=cfg["username"], password=cfg["password"], host=cfg["host"],
        port=int(cfg.get("port", 5432)), database=cfg.get("dbname", "postgres"), timeout=5,
    )


def set_secret(client, arn, token, connect=_connect):
    current, pending = _get(client, arn, "AWSCURRENT"), _get(client, arn, "AWSPENDING", token)
    conn = connect(current)
    try:
        ident = conn.run("SELECT quote_ident(:u)", u=pending["username"])[0][0]
        literal = conn.run("SELECT quote_literal(:p)", p=pending["password"])[0][0]
        conn.run(f"ALTER USER {ident} WITH PASSWORD {literal}")
    finally:
        conn.close()


def test_secret(client, arn, token, connect=_connect):
    conn = connect(_get(client, arn, "AWSPENDING", token))
    try:
        conn.run("SELECT 1")
    finally:
        conn.close()


def finish_secret(client, arn, token):
    meta = client.describe_secret(SecretId=arn)
    current_version = next((v for v, s in meta["VersionIdsToStages"].items() if "AWSCURRENT" in s), None)
    if current_version == token:
        return
    client.update_secret_version_stage(
        SecretId=arn, VersionStage="AWSCURRENT", MoveToVersionId=token, RemoveFromVersionId=current_version
    )
