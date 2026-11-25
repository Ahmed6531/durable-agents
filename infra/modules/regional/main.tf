# One region's queue, dead-letter queue, SSM parameters and artifact bucket.
# Queue settings follow Mazen's service contract: 60 s visibility, 20 s long poll, DLQ after 5.

terraform {
  required_providers {
    aws = {
      source = "hashicorp/aws"
    }
  }
}

variable "suffix" {
  description = "Region suffix used in names, e.g. use1 or usw2"
  type        = string
}

variable "bucket_id" {
  description = "Random part that makes the bucket name globally unique"
  type        = string
  default     = "z1xfmf"
}

# --- SQS ---

resource "aws_sqs_queue" "dlq" {
  name                      = "agent-tasks-dlq-${var.suffix}"
  message_retention_seconds = 1209600 # 14 days, to inspect failed messages
}

resource "aws_sqs_queue" "tasks" {
  name                       = "agent-tasks-${var.suffix}"
  visibility_timeout_seconds = 60
  receive_wait_time_seconds  = 20
  redrive_policy = jsonencode({
    deadLetterTargetArn = aws_sqs_queue.dlq.arn
    maxReceiveCount     = 5
  })
}

# --- SSM parameters (contracts §13) ---
# Experiments change the values from scripts, so Terraform only creates them.

resource "aws_ssm_parameter" "crash_point" {
  name        = "/agents/crash-point"
  type        = "String"
  value       = "none"
  description = "none | before_intent | after_intent | after_tool | before_checkpoint"
  lifecycle {
    ignore_changes = [value]
  }
}

resource "aws_ssm_parameter" "slow_down" {
  name        = "/agents/slow-down-ms"
  type        = "String"
  value       = "0"
  description = "Extra delay per iteration in milliseconds (scenario S3)"
  lifecycle {
    ignore_changes = [value]
  }
}

resource "aws_ssm_parameter" "failure_id" {
  name        = "/agents/failure-id"
  type        = "String"
  value       = "none"
  description = "failureId of the last fail_region.sh run (none after reset); the service puts it on task_resumed"
  lifecycle {
    ignore_changes = [value]
  }
}

# --- Artifact bucket: releases/app-<version>.zip ---

resource "aws_s3_bucket" "artifacts" {
  bucket        = "agent-artifacts-${var.suffix}-${var.bucket_id}"
  force_destroy = true # teardown on Day 10 empties it
}

resource "aws_s3_bucket_public_access_block" "artifacts" {
  bucket                  = aws_s3_bucket.artifacts.id
  block_public_acls       = true
  block_public_policy     = true
  ignore_public_acls      = true
  restrict_public_buckets = true
}

output "queue_url" {
  value = aws_sqs_queue.tasks.url
}

output "dlq_url" {
  value = aws_sqs_queue.dlq.url
}

output "bucket" {
  value = aws_s3_bucket.artifacts.bucket
}
