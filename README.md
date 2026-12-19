# aws-secrets-rotation

> **New here? Start with the [step-by-step guide](docs/STEP-BY-STEP.md)** and the **[hands-on walkthrough](docs/WALKTHROUGH.md).** The guide walks through prerequisites, setup, building each component, deploying, verifying, troubleshooting and adapting the project to your own.

Database credentials for the Oligeks production service live in AWS Secrets Manager, rotate automatically every 30 days, and are readable by exactly one role. Applications fetch the secret at start-up; nobody pastes a database password into a config file or a chat.

![Architecture](docs/architecture.svg)

## What is provisioned

| Resource | Name | Purpose |
|---|---|---|
| Secret | `Oligeks/Prod/Database` | JSON: `engine, host, port, dbname, username, password` |
| Rotation | every 30 days, rotate immediately on creation | Managed by the rotation Lambda |
| Lambda | `Oligeks-Prod-Database-Rotation` | Single-user Postgres rotation (create / set / test / finish) |
| IAM role | `Oligeks-App-Secrets-Reader` | `secretsmanager:GetSecretValue` on **that secret only** |
| Lambda permission | `AllowSecretsManagerInvocation` | Resource policy: only `secretsmanager.amazonaws.com`, only for this secret ARN |

## Layout

```
terraform/              secret, rotation schedule, role, Lambda, permissions
rotation_lambda/        four-step rotation handler + tests
examples/read_secret.py how an application consumes the secret
docs/                   architecture, rotation internals, console screenshots
```

## Build and deploy

```bash
make package                       # installs pg8000 into build/ and zips the Lambda
cd terraform
terraform init
terraform apply \
  -var db_host=prod-db.internal.example.com \
  -var db_username=app_user \
  -var db_initial_password="$(read -rs -p 'initial password: ' p; echo $p)" \
  -var vpc_subnet_ids='["subnet-aaa","subnet-bbb"]' \
  -var vpc_security_group_ids='["sg-0123"]'
```

The initial password is only used to seed version 1 of the secret. `lifecycle { ignore_changes }` keeps Terraform from ever fighting the rotation afterwards. The first rotation runs immediately, so the seed value stops being valid within minutes.

The rotation Lambda runs inside the VPC (private subnets) so it can reach the database; give it a route to Secrets Manager through a VPC endpoint or NAT.

## Consuming the secret

```python
from examples.read_secret import get_db_config
cfg = get_db_config()      # uses the caller's IAM role; caches for 5 minutes
```

Rotation changes the password while old connections stay valid, so applications should re-read the secret **on authentication failure** and retry once, rather than caching forever.

## Tests

```bash
pip install -r rotation_lambda/requirements-dev.txt
pytest -q
```

## Console walkthrough (evidence)

Created in the sandbox account while building this.

### 1. Reader role and policy

| | |
|---|---|
| ![Role](docs/screenshots/01-reader-role-summary.png) | `Oligeks-App-Secrets-Reader` role: instance profile, 1 h max session, no managed policies yet. |
| ![Policy JSON](docs/screenshots/02-policy-editor-json.png) | Custom policy written in the JSON editor. |
| ![Review](docs/screenshots/03-policy-review.png) | Review step: Secrets Manager, limited read, one resource. |
| ![Name](docs/screenshots/04-policy-name.png) | Policy named `secret-manager-get-value`. |
| ![Attached](docs/screenshots/05-policy-attached.png) | Policy attached to the role. |

### 2. Secret and rotation

| | |
|---|---|
| ![Secret](docs/screenshots/06-secret-overview.png) | `Oligeks/Prod/Database` overview: KMS key, ARN, tags. |
| ![Schedule](docs/screenshots/07-rotation-schedule-30-days.png) | Rotation schedule: 30 days, rotate immediately on save. |
| ![Lambda select](docs/screenshots/08-rotation-function-selection.png) | Choosing the rotation Lambda. |
| ![Lambda perm](docs/screenshots/09-lambda-add-permission.png) | Granting Secrets Manager invoke permission on the function. |
| ![Resource policy](docs/screenshots/10-lambda-resource-policy.png) | Resulting resource-based policy statement `AllowSecretsManagerInvocation`. |
| ![Rotating](docs/screenshots/11-rotation-started.png) | Banner: rotation in progress. |
| ![Config](docs/screenshots/12-rotation-configuration.png) | Rotation enabled, `rate(30 days)`, next rotation date, Lambda function. |
