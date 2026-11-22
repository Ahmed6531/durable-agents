# infra

Only Kamel runs `terraform apply`. Everyone else opens a PR with the `terraform plan` output.

## First time (once per account)

```bash
cd infra/bootstrap
terraform init
terraform apply        # creates the state bucket agent-tfstate-use2-z1xfmf in us-east-2
```

## Main stack

```bash
cd infra
terraform init
terraform plan -out=main.tfplan
terraform apply main.tfplan
terraform output       # subnet IDs, security groups, instance profile name
```

All commands use the AWS profile in `AWS_PROFILE` (e.g. `export AWS_PROFILE=durable`).

## Layout

| File | What |
| --- | --- |
| `bootstrap/` | State bucket (versioned, encrypted, private). Own local state. |
| `providers.tf` | S3 backend with `use_lockfile`, providers `aws.a` (us-east-1) and `aws.b` (us-west-2), default tag `project=durable-agents` |
| `network.tf`, `modules/network/` | #5: VPC, 2 public subnets in 2 AZs, internet gateway, route table, ALB and app security groups, in each region. No NAT gateway. |
| `iam.tf` | EC2 instance role + instance profile (DynamoDB, SQS, SSM read, Lambda invoke, Bedrock invoke, logs, artifact read, Session Manager) |
| `outputs.tf` | IDs for #14 and #21 |

## Names

`agent-<thing>-<region>`, region suffix `use1` (A) or `usw2` (B). IAM is global, so it has no suffix.
