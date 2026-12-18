import json
from unittest.mock import MagicMock

import pytest

import rotation_lambda.handler as h

ARN = "arn:aws:secretsmanager:us-east-1:111122223333:secret:Oligeks/Prod/Database-AbCdEf"
CUR = {"engine": "postgres", "host": "db", "port": 5432, "dbname": "app", "username": "app_user", "password": "old"}


class NotFound(Exception):
    pass


def fake_client(pending_exists=False, stages=None):
    c = MagicMock()
    c.exceptions.ResourceNotFoundException = NotFound

    def get_secret_value(SecretId, VersionStage, VersionId=None):
        if VersionStage == "AWSPENDING" and not pending_exists:
            raise NotFound()
        pw = "new" if VersionStage == "AWSPENDING" else "old"
        return {"SecretString": json.dumps({**CUR, "password": pw})}

    c.get_secret_value.side_effect = get_secret_value
    c.get_random_password.return_value = {"RandomPassword": "N3wPassw0rd"}
    c.describe_secret.return_value = {
        "RotationEnabled": True,
        "VersionIdsToStages": stages or {"v-old": ["AWSCURRENT"], "tok": ["AWSPENDING"]},
    }
    return c


def test_create_secret_stores_pending_with_new_password():
    c = fake_client()
    h.create_secret(c, ARN, "tok")
    kw = c.put_secret_value.call_args.kwargs
    assert kw["VersionStages"] == ["AWSPENDING"]
    assert json.loads(kw["SecretString"])["password"] == "N3wPassw0rd"
    assert json.loads(kw["SecretString"])["username"] == "app_user"


def test_create_secret_is_idempotent():
    c = fake_client(pending_exists=True)
    h.create_secret(c, ARN, "tok")
    c.put_secret_value.assert_not_called()


def test_set_secret_connects_with_current_and_alters_user():
    c = fake_client(pending_exists=True)
    conn = MagicMock()
    conn.run.side_effect = [[["\"app_user\""]], [["'new'"]], None]
    used = []
    h.set_secret(c, ARN, "tok", connect=lambda cfg: used.append(cfg["password"]) or conn)
    assert used == ["old"]
    assert conn.run.call_args_list[-1].args[0] == "ALTER USER \"app_user\" WITH PASSWORD 'new'"
    conn.close.assert_called_once()


def test_test_secret_uses_pending_credentials():
    c = fake_client(pending_exists=True)
    conn = MagicMock()
    used = []
    h.test_secret(c, ARN, "tok", connect=lambda cfg: used.append(cfg["password"]) or conn)
    assert used == ["new"]
    conn.run.assert_called_with("SELECT 1")


def test_finish_secret_moves_current_label():
    c = fake_client()
    h.finish_secret(c, ARN, "tok")
    c.update_secret_version_stage.assert_called_once_with(
        SecretId=ARN, VersionStage="AWSCURRENT", MoveToVersionId="tok", RemoveFromVersionId="v-old"
    )


def test_finish_secret_noop_when_already_current():
    c = fake_client(stages={"tok": ["AWSCURRENT"]})
    h.finish_secret(c, ARN, "tok")
    c.update_secret_version_stage.assert_not_called()


def test_handler_rejects_when_rotation_disabled():
    c = fake_client()
    c.describe_secret.return_value = {"RotationEnabled": False}
    with pytest.raises(ValueError):
        h.lambda_handler({"SecretId": ARN, "ClientRequestToken": "tok", "Step": "createSecret"}, None, client=c)


def test_handler_rejects_unstaged_token():
    c = fake_client()
    with pytest.raises(ValueError):
        h.lambda_handler({"SecretId": ARN, "ClientRequestToken": "other", "Step": "createSecret"}, None, client=c)


def test_handler_dispatches_step():
    c = fake_client()
    h.lambda_handler({"SecretId": ARN, "ClientRequestToken": "tok", "Step": "createSecret"}, None, client=c)
    c.put_secret_value.assert_called_once()
