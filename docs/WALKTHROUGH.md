# Hands-on walkthrough: automatic database password rotation with AWS Secrets Manager

A database password that never changes is a liability: it is in old laptops, old logs and the memory of people who have left. This project stores the password in Secrets Manager and **rotates it automatically every 30 days** with a Lambda function, without downtime and without anyone seeing the new value. You will read the rotation protocol, run its tests (which need no AWS), deploy it, and see how an application should read a rotating secret.

Time: about 90 minutes. You need Python 3.11+, Terraform 1.5+, the AWS CLI and an AWS **lab** account. A real database is needed only if you want to watch an actual rotation (an RDS PostgreSQL instance reachable from the Lambda).

---

## Step 1. The four-step rotation protocol (the core idea)

Secrets Manager keeps several **versions** of a secret and labels them with *stages*. `AWSCURRENT` is what applications read. During rotation a new version gets `AWSPENDING`. Secrets Manager invokes your Lambda four times with `Step` set to one of:

| Step | What the Lambda does | If it crashes and is retried |
|---|---|---|
| `createSecret` | Generate a new password and store it as the `AWSPENDING` version | Safe: if a pending version already exists it does nothing |
| `setSecret` | Log in to the database with the **current** credentials and change the user's password to the pending one | Safe: setting the same password again is harmless |
| `testSecret` | Log in with the **pending** credentials and run `SELECT 1` | Safe: read-only |
| `finishSecret` | Move the `AWSCURRENT` label from the old version to the new one | Safe: if already current it does nothing |

Because every step is **idempotent**, an interruption at any point can simply be retried and a half-finished rotation never leaves you with an unknown password: the pending password is always stored in Secrets Manager *before* the database is changed. Be aware of the trade-off of this **single-user** strategy: once `setSecret` runs, the database user's old password stops working, and applications only see the new one after `finishSecret` (usually seconds later). Clients holding an old cached password must refresh it; see Step 6.

---

## Step 2. Read the handler (`rotation_lambda/handler.py`)

`lambda_handler(event, context, client=None)`:

1. Reads `SecretId`, `ClientRequestToken` (the version being rotated) and `Step` from the event. The optional `client` argument exists so tests can pass a fake instead of AWS.
2. Calls `describe_secret` and refuses to continue unless `RotationEnabled` is true, the token has stages, and it is `AWSPENDING` (if it is already `AWSCURRENT` it logs and returns: the rotation had already completed).
3. Dispatches to one of four functions through a dictionary.

The four functions:

- `create_secret`: reads `AWSCURRENT`, tries to read `AWSPENDING` for this token (if found, returns). Otherwise asks `get_random_password` for 32 characters excluding the characters in `EXCLUDED` (`/@"\'` `:;$` and space, which break connection strings and SQL quoting), copies the current JSON with only `password` replaced, and stores it with `VersionStages=["AWSPENDING"]`.
- `set_secret`: connects as the current user, and uses the **database's own** `quote_ident` and `quote_literal` functions to build `ALTER USER "app_user" WITH PASSWORD 'new'`. Quoting by the database avoids SQL injection from a password that contains quotes. `connect` is a parameter so tests can inject a fake connection.
- `test_secret`: connects with the pending credentials and runs `SELECT 1`.
- `finish_secret`: finds the version currently labelled `AWSCURRENT`; if it is not the token, calls `update_secret_version_stage` moving the label to the token and removing it from the old version.

`_connect` imports `pg8000` (a pure-Python PostgreSQL driver) **inside** the function, so unit tests run without the driver or a database.

---

## Step 3. Run the tests (no AWS needed)

```powershell
git clone https://github.com/Maarioon/aws-secrets-rotation.git
cd aws-secrets-rotation
python -m venv .venv; .\.venv\Scripts\Activate.ps1
pip install -r rotation_lambda/requirements-dev.txt
pytest -q
```

Read `rotation_lambda/test_handler.py` as a specification. It builds a `fake_client()` (a `MagicMock` that answers `get_secret_value` with the old password for `AWSCURRENT` and the new one for `AWSPENDING`) and checks, one behaviour per test:

| Test | Behaviour proved |
|---|---|
| `test_create_secret_stores_pending_with_new_password` | The pending version is labelled `AWSPENDING`, has the generated password, and keeps the same username |
| `test_create_secret_is_idempotent` | A second call stores nothing |
| `test_set_secret_connects_with_current_and_alters_user` | It logs in with the **old** password and the last statement is the exact `ALTER USER "app_user" WITH PASSWORD 'new'` |
| `test_test_secret_uses_pending_credentials` | It logs in with the **new** password and runs `SELECT 1` |
| `test_finish_secret_moves_current_label` | The label moves from `v-old` to the token |
| `test_finish_secret_noop_when_already_current` | No second move |
| `test_handler_rejects_when_rotation_disabled` | Fails fast if rotation is not enabled |

Exercise: change `PasswordLength=32` to `8`, run the tests (they still pass because the fake returns a fixed value), then write a test that asserts `get_random_password` was called with `PasswordLength=32`. That is how you lock in a requirement.

---

## Step 4. Package the Lambda

The Lambda needs `pg8000` bundled with the handler:

```powershell
make package     # or run the three commands in the Makefile by hand
```

The target installs `rotation_lambda/requirements.txt` into `build/pkg`, copies `handler.py` there, and zips everything into `build/rotation.zip` using `python -m zipfile` (no `zip` tool needed). On Windows without `make`, run the same commands from PowerShell, or use WSL.

---

## Step 5. Understand and deploy the infrastructure (`terraform/`)

| Resource | Why |
|---|---|
| Secret `Oligeks/Prod/Database` | JSON with `engine`, `host`, `port`, `dbname`, `username`, `password`. Rename the secret for your own project |
| Rotation configuration | Rotate every 30 days, and rotate immediately on creation (proves the machinery works before anyone depends on it) |
| Lambda `Oligeks-Prod-Database-Rotation` | The handler above |
| Lambda permission `AllowSecretsManagerInvocation` | Only `secretsmanager.amazonaws.com`, only for this secret's ARN, may invoke it. Without it, Secrets Manager cannot call your function |
| IAM role `Oligeks-App-Secrets-Reader` | `secretsmanager:GetSecretValue` on that one secret and nothing else |

For the Lambda to rotate a real database it must run in the database's VPC with a security group that allows it to reach port 5432 and an endpoint or NAT route to Secrets Manager. Read `terraform/` for what is configured and set the variables for your environment.

```powershell
cd terraform
terraform init
terraform validate
terraform plan -out tfplan
aws sts get-caller-identity
terraform apply tfplan
```

Then trigger a rotation and watch it:

```powershell
aws secretsmanager rotate-secret --secret-id Oligeks/Prod/Database
aws secretsmanager describe-secret --secret-id Oligeks/Prod/Database --query VersionIdsToStages
aws logs tail /aws/lambda/Oligeks-Prod-Database-Rotation --since 10m
```

In the logs you should see the four steps in order. `VersionIdsToStages` should end with exactly one version labelled `AWSCURRENT` (the new one) and the old one labelled `AWSPREVIOUS`.

---

## Step 6. Consume a rotating secret correctly (`examples/read_secret.py`)

```python
def get_db_config(force_refresh=False, ttl=300): ...
```

It caches the secret for 5 minutes (so you do not call Secrets Manager on every request, which costs money and adds latency) and accepts `force_refresh=True`. The rule for applications: **when authentication fails, refresh the secret once and retry**. Right after a rotation your cached password is stale and the database will reject it. Fetching the secret again returns the new `AWSCURRENT` value, so a single refresh-and-retry makes rotation almost invisible to users. For zero failed logins at all, use the alternating-users strategy described in Step 7.

---

## Step 7. Operate it

- Alarm on Lambda errors for the rotation function. A failed rotation leaves the old password working; it is an alert, not an outage.
- Keep the secret's resource policy and the reader role narrow. Only the application role may read it.
- Rotate on a shorter schedule once you trust it. Rotation frequency is a one-line change.
- The single-user strategy used here makes the old password invalid as soon as `setSecret` runs (existing open connections stay open, new logins with the old password fail). If that is unacceptable, use the **alternating-users** strategy (two database users; rotate one at a time).

## Step 8. Clean up

```powershell
terraform destroy
```

Secrets Manager deletes secrets after a recovery window (default 30 days) unless you force deletion; that is a safety feature.

## Troubleshooting

| Symptom | Cause | Fix |
|---|---|---|
| `rotation is not enabled` | Rotation rules missing | Check the rotation configuration resource |
| Lambda times out in `setSecret` | No network path to the database | Put the Lambda in the DB's VPC; check security groups |
| `AccessDenied` for the Lambda | Execution role lacks Secrets Manager permissions | Grant `GetSecretValue`, `PutSecretValue`, `DescribeSecret`, `UpdateSecretVersionStage`, `GetRandomPassword` on the secret |
| App fails right after rotation | Cached old password | Implement refresh-and-retry from `read_secret.py` |
