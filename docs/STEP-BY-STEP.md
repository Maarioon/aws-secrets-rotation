# aws-secrets-rotation: step-by-step guide

> Follow this document from top to bottom and you will have the whole project running on your own machine, understand every moving part, and know exactly what to change to build your own version. Commands are given for **Windows PowerShell** and for **macOS / Linux (bash)** wherever they differ.

## Contents

1. [What you are building](#what-you-are-building)
2. [Prerequisites](#prerequisites)
3. [Get the code](#get-the-code)
4. [Project map: what every file is for](#project-map-what-every-file-is-for)
5. [Set up your local environment](#set-up-your-local-environment)
6. [Build and understand it, step by step](#build-and-understand-it-step-by-step)
7. [Deploy the infrastructure](#deploy-the-infrastructure)
8. [Verify it works](#verify-it-works)
9. [How the CI pipeline protects you](#how-the-ci-pipeline-protects-you)
10. [Make it your own](#make-it-your-own)
11. [Troubleshooting](#troubleshooting)
12. [Clean up](#clean-up)
13. [Further reading](#further-reading)

## What you are building

Database credentials for the Oligeks production service live in AWS Secrets Manager, rotate automatically every 30 days, and are readable by exactly one role. Applications fetch the secret at start-up; nobody pastes a database password into a config file or a chat.

![Architecture](architecture.svg)

*Figure 1: the architecture you will assemble. The same diagram, with a written walkthrough of every box and arrow, is in [architecture.md](architecture.md).*

| | |
|---|---|
| Difficulty | Intermediate |
| Time to reproduce | 3 to 5 hours including cloud deployment |
| What you need | Git, Python 3.11+, Terraform 1.5+, AWS CLI v2, GNU Make (optional) |
| Cloud cost | Deploying the Terraform creates billable AWS resources; see [Clean up](#clean-up). Running the tests costs nothing. |

**How much has been verified.** The unit tests pass (9 tests on the last run). `terraform validate` passes for the Terraform in this repo, but it has **not** been applied to a real AWS account by the author, so read the plan carefully before you apply. Anything not listed here is a design described in the documentation rather than something measured.

## Prerequisites

Install each tool below, then run its check command. Every check should print a version number rather than an error.

| Tool | Windows (PowerShell) | macOS (Homebrew) | Check |
|---|---|---|---|
| Git | `winget install --id Git.Git -e` | `brew install git` | `git --version` |
| Python 3.12+ | `winget install --id Python.Python.3.12 -e` | `brew install python@3.12` | `python --version` |
| Terraform 1.6.0+ | `winget install --id Hashicorp.Terraform -e` | `brew install hashicorp/tap/terraform` | `terraform version` |
| AWS CLI v2 | `winget install --id Amazon.AWSCLI -e` | `brew install awscli` | `aws --version` |
| GNU Make (optional) | `winget install --id GnuWin32.Make -e` | `xcode-select --install` | `make --version` |

On Linux use your package manager (`apt`, `dnf`, ...) or the vendor's download page for the same tools.

**An AWS account** is also required for the deployment steps. Create one at <https://aws.amazon.com>, then create an IAM user or SSO profile for yourself (do not use the root user for daily work), and configure it:

```bash
aws configure sso        # recommended: short-lived credentials
# or: aws configure         # access key + secret for an IAM user
aws sts get-caller-identity   # prints the account you are about to change
```
Always run that last command before `terraform apply`. It prints the account ID and ARN that Terraform will act on. **Never paste that account ID into a public repository, issue or screenshot.**

## Get the code

```bash
git clone https://github.com/Maarioon/aws-secrets-rotation.git
cd aws-secrets-rotation
```
Look around before you run anything:

```bash
ls            # macOS / Linux
dir           # Windows
```
## Project map: what every file is for

| Path | What it is |
|---|---|
| `.editorconfig` | Editor formatting rules |
| `.github/workflows/ci.yml` | GitHub Actions pipeline (lint, test, validate on every push and pull request) |
| `.gitignore` | Files Git must never track (virtualenvs, state, secrets) |
| `LICENSE` | MIT license |
| `Makefile` | Shortcut targets: package, test, clean |
| `README.md` | Project overview |
| `conftest.py` | pytest configuration so tests can import the project from the repo root |
| `docs/architecture.md` | Documentation |
| `docs/architecture.svg` | Architecture diagram (vector) |
| `examples/__init__.py` | Package marker |
| `examples/read_secret.py` | How an application reads the rotated database secret. |
| `pytest.ini` | Supporting file |
| `rotation_lambda/__init__.py` | Package marker |
| `rotation_lambda/handler.py` | Single-user PostgreSQL rotation for AWS Secrets Manager. |
| `rotation_lambda/requirements-dev.txt` | Python dependencies |
| `rotation_lambda/requirements.txt` | Python dependencies |
| `rotation_lambda/test_handler.py` | Unit tests (9 test functions) |
| `terraform/.terraform.lock.hcl` | Pinned provider checksums (commit this file) |
| `terraform/main.tf` | Terraform configuration (12 resources, 2 outputs) |
| `terraform/variables.tf` | Terraform configuration (9 variables) |
| `terraform/versions.tf` | Terraform and provider version pins |
| `docs/screenshots/*.png` | 12 screenshots of the working system (account identifiers are blurred) |

## Set up your local environment

**Step 1. Create an isolated Python environment** so this project's packages do not mix with anything else on your machine.

Windows PowerShell:

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
```
If PowerShell refuses to run the script, run `Set-ExecutionPolicy -Scope CurrentUser RemoteSigned` once and retry.

macOS / Linux:

```bash
python3 -m venv .venv
source .venv/bin/activate
```
Your prompt now starts with `(.venv)`. Everything you install from here stays inside this folder.

**Step 2. Install the dependencies.**

```bash
pip install pytest
```
**Step 3. Run the tests.** This is the quickest way to prove your environment is correct.

```bash
python -m pytest -v
```
What you should see: every test line ending in `PASSED`, and a final summary like:

```text
9 passed, 1 warning in 0.60s
```
## Build and understand it, step by step

This is the heart of the guide. Each step explains **what** you are building, **why** it is designed that way, and shows the real code from this repository so you can copy the approach for your own project.

### Step 1. How an application reads the rotated database secret.

**What and why.** How an application reads the rotated database secret.

**Files for this step:** `examples/read_secret.py`

`examples/read_secret.py` explained: How an application reads the rotated database secret.

| Name | Kind | Signature | Notes |
|---|---|---|---|
| `get_db_config` | def | `(force_refresh: bool=False, ttl: int=300) -> dict` | Return the DB config. |

**Reading guide.** Read the code in this order; each entry says what the function takes, what it decides, what it calls and what it gives back, so you can follow the logic before reading the lines.

- `get_db_config` (line 11): Return the DB config. Call with force_refresh=True after an authentication failure.
  - **Takes** `force_refresh` (`bool`), `ttl` (`int`)
  - **Decides on** `force_refresh or _cache['value'] is None or time.time() - _cache['at'] > ttl`
  - **Calls** `get_secret_value`, `update`, `time`, `client`, `loads`
  - **Returns** `_cache['value']`

<details>
<summary><code>examples/read_secret.py</code> (16 lines) &mdash; click to read the full file</summary>

```python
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
```

</details>

**Checkpoint 1.** Run `python -m pytest -v` again; the tests that exercise these files must still pass. If a test fails, the failure message names the exact function and the expected value.

### Step 2. Single-user PostgreSQL rotation for AWS Secrets Manager.

**What and why.** Single-user PostgreSQL rotation for AWS Secrets Manager.

**Files for this step:** `rotation_lambda/handler.py`

`rotation_lambda/handler.py` explained: Single-user PostgreSQL rotation for AWS Secrets Manager.

| Name | Kind | Signature | Notes |
|---|---|---|---|
| `lambda_handler` | def | `(event, _context, client=None)` | Raises: `ValueError(f'rotation is not enabled for {arn}')`; `ValueError(f'version {token} has no stage for {arn}')`; `ValueError(f'version {token} is not AWSPENDING')` |
| `_get` | def | `(client, arn, stage, token=None)` | see source |
| `create_secret` | def | `(client, arn, token)` | see source |
| `_connect` | def | `(cfg)` | see source |
| `set_secret` | def | `(client, arn, token, connect=_connect)` | see source |
| `test_secret` | def | `(client, arn, token, connect=_connect)` | see source |
| `finish_secret` | def | `(client, arn, token)` | see source |

**Reading guide.** Read the code in this order; each entry says what the function takes, what it decides, what it calls and what it gives back, so you can follow the logic before reading the lines.

- `lambda_handler` (line 13)
  - **Takes** `event`, `_context`, `client`
  - **Decides on** `not meta.get('RotationEnabled')`; `token not in versions`; `'AWSCURRENT' in versions[token]`; `'AWSPENDING' not in versions[token]`
  - **Calls** `describe_secret`, `client`, `ValueError`, `info`
  - **Raises** `ValueError(f'rotation is not enabled for {arn}')`; `ValueError(f'version {token} has no stage for {arn}')`; `ValueError(f'version {token} is not AWSPENDING')`
- `_get` (line 32)
  - **Takes** `client`, `arn`, `stage`, `token`
  - **Decides on** `token`
  - **Calls** `loads`, `get_secret_value`
  - **Returns** `json.loads(client.get_secret_value(**kw)['SecretString'])`
- `create_secret` (line 39)
  - **Takes** `client`, `arn`, `token`
  - **Calls** `_get`, `put_secret_value`, `info`, `get_random_password`, `dumps`
- `_connect` (line 52)
  - **Takes** `cfg`
  - **Calls** `Connection`
  - **Returns** `pg8000.native.Connection(user=cfg['username'], password=cfg['password'`
- `set_secret` (line 61)
  - **Takes** `client`, `arn`, `token`, `connect`
  - **Calls** `connect`, `_get`, `run`, `close`
- `test_secret` (line 72)
  - **Takes** `client`, `arn`, `token`, `connect`
  - **Calls** `connect`, `_get`, `run`, `close`
- `finish_secret` (line 80)
  - **Takes** `client`, `arn`, `token`
  - **Decides on** `current_version == token`
  - **Calls** `describe_secret`, `next`, `update_secret_version_stage`

<details>
<summary><code>rotation_lambda/handler.py</code> (87 lines) &mdash; click to read the full file</summary>

```python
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
```

</details>

**Checkpoint 2.** Run `python -m pytest -v` again; the tests that exercise these files must still pass. If a test fails, the failure message names the exact function and the expected value.

### Shortcut commands

The `Makefile` wraps the common commands. Available targets:

```text
package
test
clean
```
Run one with `make <target>`. On Windows without `make`, open the `Makefile` and run the listed commands by hand.

### Commands and notes from the project documentation

These sections come from the project's own README and cover the project-specific commands in the order the author uses them.

**Tests**

```bash
pip install -r rotation_lambda/requirements-dev.txt
pytest -q
```

## Deploy the infrastructure

> **Read this first.** The commands below create real AWS resources in your account, and some of them cost money while they exist. `terraform plan` is free and changes nothing, so always run it and read it before `apply`. When you finish experimenting run `terraform destroy` (see [Clean up](#clean-up)).

### Terraform root: `terraform`

Files: `main.tf`, `variables.tf`, `versions.tf`. Providers: aws.

**Variables you can set**

| Variable | Type | Default | Meaning |
|---|---|---|---|
| `region` | `string` | `"us-east-1"` | see the file |
| `db_host` | `string` | `(required)` | see the file |
| `db_port` | `number` | `5432` | see the file |
| `db_name` | `string` | `"app"` | see the file |
| `db_username` | `string` | `(required)` | see the file |
| `db_initial_password` | `string` | `(required)` | Seeds version 1 only. Rotation replaces it immediately. |
| `rotation_days` | `number` | `30` | see the file |
| `vpc_subnet_ids` | `list(string)` | `(required)` | Private subnets that can reach the database. |
| `vpc_security_group_ids` | `list(string)` | `(required)` | see the file |

**Resources it creates and why each exists**

| Resource | Name | Purpose |
|---|---|---|
| `aws_secretsmanager_secret` | `db` | Secret container in AWS Secrets Manager |
| `aws_secretsmanager_secret_version` | `initial` | A stored value for a secret |
| `aws_iam_role` | `reader` | IAM role that a service or user assumes |
| `aws_iam_policy` | `reader` | Customer-managed IAM policy |
| `aws_iam_role_policy_attachment` | `reader` | Attaches a managed policy to a role |
| `aws_iam_instance_profile` | `reader` | Supporting resource; see the file |
| `aws_iam_role` | `rotation` | IAM role that a service or user assumes |
| `aws_iam_role_policy` | `rotation` | Inline permissions attached to a role |
| `aws_iam_role_policy_attachment` | `rotation_vpc` | Attaches a managed policy to a role |
| `aws_lambda_function` | `rotation` | Lambda function |
| `aws_lambda_permission` | `secrets_manager` | Allows another service to invoke a function |
| `aws_secretsmanager_secret_rotation` | `db` | Supporting resource; see the file |

**Outputs printed after apply:** `secret_arn`, `reader_role_arn`

**Step 1. Move into the folder and download the providers**

```bash
cd terraform
terraform init
```
`init` downloads the provider plugins and prepares the working directory. It is safe to run repeatedly.

**Step 2. Format and validate** (catches typos and wrong argument names without touching AWS)

```bash
terraform fmt -check
terraform validate
```
You should see `Success! The configuration is valid.`

**Step 3. (Optional) override variables.** Create `terraform.tfvars` next to the `.tf` files. It is git-ignored, so values stay private:

```hcl
region = "us-east-1"
db_host = "CHANGE_ME"
db_port = 5432
db_name = "app"
db_username = "CHANGE_ME"
db_initial_password = "CHANGE_ME"
```
**Step 4. Preview the changes**

```bash
terraform plan -out tfplan
```
Read the list. `+` means create, `~` update in place, `-` destroy. On a first run you should see only `+` lines. If you see anything you do not understand, stop and ask before continuing.

**Step 5. Apply exactly the plan you reviewed**

```bash
terraform apply tfplan
```
**Step 6. Confirm the result**

```bash
terraform output
terraform state list
```
<details>
<summary><code>terraform/main.tf</code> (162 lines) &mdash; click to read the full file</summary>

```hcl
data "aws_caller_identity" "current" {}

# --------------------------------------------------------------------- secret
resource "aws_secretsmanager_secret" "db" {
  name        = "Oligeks/Prod/Database"
  description = "Production database credentials (rotated every ${var.rotation_days} days)"
}

resource "aws_secretsmanager_secret_version" "initial" {
  secret_id = aws_secretsmanager_secret.db.id

  secret_string = jsonencode({
    engine   = "postgres"
    host     = var.db_host
    port     = var.db_port
    dbname   = var.db_name
    username = var.db_username
    password = var.db_initial_password
  })

  lifecycle {
    ignore_changes = [secret_string]
  }
}

# --------------------------------------------------------------- reader role
data "aws_iam_policy_document" "reader_trust" {
  statement {
    actions = ["sts:AssumeRole"]

    principals {
      type        = "Service"
      identifiers = ["ec2.amazonaws.com", "ecs-tasks.amazonaws.com"]
    }
  }
}

data "aws_iam_policy_document" "reader" {
  statement {
    sid       = "ReadOneSecret"
    actions   = ["secretsmanager:GetSecretValue"]
    resources = [aws_secretsmanager_secret.db.arn]
  }
}

resource "aws_iam_role" "reader" {
  name                 = "Oligeks-App-Secrets-Reader"
  assume_role_policy   = data.aws_iam_policy_document.reader_trust.json
  max_session_duration = 3600
}

resource "aws_iam_policy" "reader" {
  name   = "secret-manager-get-value"
  policy = data.aws_iam_policy_document.reader.json
}

resource "aws_iam_role_policy_attachment" "reader" {
  role       = aws_iam_role.reader.name
  policy_arn = aws_iam_policy.reader.arn
}

resource "aws_iam_instance_profile" "reader" {
  name = "Oligeks-App-Secrets-Reader"
  role = aws_iam_role.reader.name
}

# ------------------------------------------------------------ rotation lambda
data "aws_iam_policy_document" "lambda_trust" {
  statement {
    actions = ["sts:AssumeRole"]

    principals {
      type        = "Service"
      identifiers = ["lambda.amazonaws.com"]
    }
  }
}

data "aws_iam_policy_document" "rotation" {
  statement {
    sid = "RotateThisSecret"
    actions = [
      "secretsmanager:DescribeSecret",
      "secretsmanager:GetSecretValue",
      "secretsmanager:PutSecretValue",
      "secretsmanager:UpdateSecretVersionStage",
    ]
    resources = [aws_secretsmanager_secret.db.arn]
  }

  statement {
    sid       = "GenerateRandomPassword"
    actions   = ["secretsmanager:GetRandomPassword"]
    resources = ["*"]
  }
}

resource "aws_iam_role" "rotation" {
  name               = "Oligeks-Prod-Database-Rotation"
  assume_role_policy = data.aws_iam_policy_document.lambda_trust.json
}

resource "aws_iam_role_policy" "rotation" {
  name   = "rotate-secret"
  role   = aws_iam_role.rotation.id
  policy = data.aws_iam_policy_document.rotation.json
}

resource "aws_iam_role_policy_attachment" "rotation_vpc" {
  role       = aws_iam_role.rotation.name
  policy_arn = "arn:aws:iam::aws:policy/service-role/AWSLambdaVPCAccessExecutionRole"
}

resource "aws_lambda_function" "rotation" {
  function_name    = "Oligeks-Prod-Database-Rotation"
  role             = aws_iam_role.rotation.arn
  runtime          = "python3.12"
  handler          = "handler.lambda_handler"
  filename         = "${path.module}/../build/rotation.zip"
  source_code_hash = try(filebase64sha256("${path.module}/../build/rotation.zip"), null) # zip is built by `make package`
  timeout          = 60

  vpc_config {
    subnet_ids         = var.vpc_subnet_ids
    security_group_ids = var.vpc_security_group_ids
  }

  environment {
    variables = {
      SECRETS_MANAGER_ENDPOINT = "https://secretsmanager.${var.region}.amazonaws.com"
    }
  }
}

resource "aws_lambda_permission" "secrets_manager" {
  statement_id   = "AllowSecretsManagerInvocation"
  action         = "lambda:InvokeFunction"
  function_name  = aws_lambda_function.rotation.function_name
  principal      = "secretsmanager.amazonaws.com"
  source_account = data.aws_caller_identity.current.account_id
}

resource "aws_secretsmanager_secret_rotation" "db" {
  secret_id           = aws_secretsmanager_secret.db.id
  rotation_lambda_arn = aws_lambda_function.rotation.arn

  rotation_rules {
    automatically_after_days = var.rotation_days
  }

  rotate_immediately = true

  depends_on = [aws_lambda_permission.secrets_manager, aws_secretsmanager_secret_version.initial]
}

output "secret_arn" {
  value = aws_secretsmanager_secret.db.arn
}

output "reader_role_arn" {
  value = aws_iam_role.reader.arn
}
```

</details>

<details>
<summary><code>terraform/variables.tf</code> (42 lines) &mdash; click to read the full file</summary>

```hcl
variable "region" {
  type    = string
  default = "us-east-1"
}

variable "db_host" {
  type = string
}

variable "db_port" {
  type    = number
  default = 5432
}

variable "db_name" {
  type    = string
  default = "app"
}

variable "db_username" {
  type = string
}

variable "db_initial_password" {
  type        = string
  sensitive   = true
  description = "Seeds version 1 only. Rotation replaces it immediately."
}

variable "rotation_days" {
  type    = number
  default = 30
}

variable "vpc_subnet_ids" {
  type        = list(string)
  description = "Private subnets that can reach the database."
}

variable "vpc_security_group_ids" {
  type = list(string)
}
```

</details>

<details>
<summary><code>terraform/versions.tf</code> (22 lines) &mdash; click to read the full file</summary>

```hcl
terraform {
  required_version = ">= 1.6.0"

  required_providers {
    aws = {
      source  = "hashicorp/aws"
      version = "~> 5.60"
    }
  }
}

provider "aws" {
  region = var.region

  default_tags {
    tags = {
      ManagedBy = "terraform"
      App       = "Oligeks"
      Env       = "prod"
    }
  }
}
```

</details>

## Verify it works

The tests are the executable specification of the behaviour. Run them all, then one file or one test while you work:

```bash
python -m pytest -v
python -m pytest tests/ -k <word-in-test-name> -v
```
| Test file | Test | What it proves |
|---|---|---|
| `rotation_lambda/test_handler.py` | `test_create_secret_stores_pending_with_new_password` | Create secret stores pending with new password. |
| `rotation_lambda/test_handler.py` | `test_create_secret_is_idempotent` | Create secret is idempotent. |
| `rotation_lambda/test_handler.py` | `test_set_secret_connects_with_current_and_alters_user` | Set secret connects with current and alters user. |
| `rotation_lambda/test_handler.py` | `test_test_secret_uses_pending_credentials` | Test secret uses pending credentials. |
| `rotation_lambda/test_handler.py` | `test_finish_secret_moves_current_label` | Finish secret moves current label. |
| `rotation_lambda/test_handler.py` | `test_finish_secret_noop_when_already_current` | Finish secret noop when already current. |
| `rotation_lambda/test_handler.py` | `test_handler_rejects_when_rotation_disabled` | Handler rejects when rotation disabled. |
| `rotation_lambda/test_handler.py` | `test_handler_rejects_unstaged_token` | Handler rejects unstaged token. |
| `rotation_lambda/test_handler.py` | `test_handler_dispatches_step` | Handler dispatches step. |

To see that a test genuinely protects behaviour, break the code on purpose (for example change a threshold constant), run the tests, watch the matching test fail with a clear message, then undo the change.

## How the CI pipeline protects you

`.github/workflows/ci.yml` runs automatically on every push and pull request on GitHub, so nobody can merge code that breaks the checks. Its steps, in order:


Open the **Actions** tab of your fork to watch it run. A red cross means a step failed; click it to read the log, fix the cause locally with the same command, and push again.

<details>
<summary><code>.github/workflows/ci.yml</code> (31 lines) &mdash; click to read the full file</summary>

```yaml
name: ci

on:
  pull_request:
  push:
    branches: [main]

permissions:
  contents: read

jobs:
  test:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
      - uses: actions/setup-python@v5
        with:
          python-version: "3.12"
      - run: pip install -r rotation_lambda/requirements-dev.txt
      - run: pytest -q

  terraform:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
      - uses: hashicorp/setup-terraform@v3
        with:
          terraform_version: 1.9.5
      - run: terraform -chdir=terraform fmt -check -recursive
      - run: terraform -chdir=terraform init -backend=false
      - run: terraform -chdir=terraform validate
```

</details>

## Make it your own

Follow this checklist to turn the project into your own, not a copy of mine:

1. **Fork or copy.** Click *Fork* on GitHub (or `git clone` then delete `.git` and run `git init`) so history starts clean.
2. **Rename identifiers.** Search for the project's resource and package names and replace them with yours: `git grep -n "<old-name>"`.
3. **Set your own values.** Put your region, domain names and sizing in `terraform.tfvars`; nothing account-specific is committed. Never commit state files or credentials.
4. **Change one resource at a time.** Edit a `.tf` file, run `terraform plan`, read the diff, apply, and commit. Small steps are easy to roll back.
5. **Keep the tests green.** They are your safety net when you change thresholds, schemas or rules.
6. **Update the diagram** in `docs/architecture.svg` and the notes in `docs/architecture.md` whenever the design changes, so the documentation stays true.
7. **Never commit secrets or account IDs.** Use environment variables or a secret manager; `.gitignore` already excludes common secret files.

## Troubleshooting

| Symptom | Likely cause | Fix |
|---|---|---|
| `python` is not recognized | Python not on PATH | Reinstall and tick *Add python.exe to PATH*; or use `py` on Windows |
| `ModuleNotFoundError` when running tests | Virtual environment not active or dependencies not installed | Activate `.venv`, then re-run the install command |
| PowerShell: *running scripts is disabled* | Execution policy | `Set-ExecutionPolicy -Scope CurrentUser RemoteSigned` |
| `pytest` collects 0 tests | Wrong directory | Run it from the repository root, where `conftest.py` lives |
| `Error: No valid credential sources found` | AWS credentials missing or expired | `aws sso login` or `aws configure`, then `aws sts get-caller-identity` |
| `AccessDenied` during apply | The IAM identity lacks permission | Attach the permissions the failing service needs; the message names the action |
| `BucketAlreadyExists` / name taken | S3 and some other names are global | Add a unique suffix variable to the name |
| `Error acquiring the state lock` | A previous run was interrupted | Confirm nobody else is running, then `terraform force-unlock <ID>` |
| Plan wants to destroy something unexpectedly | Resource renamed or moved | Use `terraform state mv` or a `moved` block instead of recreating |
| Provider download fails (`PROTOCOL_ERROR`, timeout) | Flaky network | Re-run `terraform init`; set `TF_PLUGIN_CACHE_DIR` to cache providers |

## Clean up

Destroy cloud resources as soon as you finish so they stop costing money:

```bash
terraform destroy
```
Review the list, type `yes`, and wait. Afterwards check the AWS console (or `terraform state list`, which should be empty). Some resources such as KMS keys are scheduled for deletion after a waiting period; that is normal.

Leave the Python environment with `deactivate` and delete the `.venv` folder when you no longer need it.

## Further reading

- [Terraform AWS provider docs](https://registry.terraform.io/providers/hashicorp/aws/latest/docs)
- [pytest documentation](https://docs.pytest.org/)
- [AWS documentation](https://docs.aws.amazon.com/)
- [GitHub Actions documentation](https://docs.github.com/actions)

- Architecture write-up for this repo: [architecture.md](architecture.md)

