# Architecture

![Architecture](architecture.svg)

## Rotation lifecycle (single-user strategy)

Secrets Manager invokes the Lambda four times with `Step` set to:

| Step | What the Lambda does |
|---|---|
| `createSecret` | Generates a new password and stores it as `AWSPENDING` (idempotent: skips if a pending version exists) |
| `setSecret` | Connects with the `AWSCURRENT` credentials and runs `ALTER USER ... PASSWORD` to the pending value |
| `testSecret` | Connects with the `AWSPENDING` credentials and runs `SELECT 1` |
| `finishSecret` | Moves the `AWSCURRENT` label to the new version (the old one becomes `AWSPREVIOUS`) |

Single-user rotation means there is a brief window where connections opened with the old password are still valid (Postgres keeps them) but new ones need the new password. Applications must re-read on auth failure. For zero-risk windows, switch to the alternating-users strategy (two DB users, rotate one at a time).

## Access model

- **Who can read**: only `Oligeks-App-Secrets-Reader` (policy scoped to the secret ARN). The secret has no other grants.
- **Who can invoke the Lambda**: Secrets Manager, for this secret ARN only (`aws:SourceArn` condition).
- **Who can change the secret**: nobody via a role in this repo; changes go through Terraform apply or an operator's break-glass role.
- **Encryption**: default `aws/secretsmanager` KMS key. Use a customer-managed key if you need cross-account sharing or key-level audit.

## Failure handling

A failed rotation leaves `AWSCURRENT` untouched. Alarm on CloudWatch Logs metric filter `"Rotation failed"` and on `RotationFailed` in the Secrets Manager EventBridge events.
