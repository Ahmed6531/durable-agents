# One region's payment tool Lambdas (contracts §8): lookup_payment, check_refund_policy,
# issue_refund, notify_customer. All four come from one zip; handler = tools.<name>.handler.

terraform {
  required_providers {
    aws = {
      source = "hashicorp/aws"
    }
  }
}

variable "suffix" {
  type = string
}

variable "zip_path" {
  description = "Path to the tools zip built by `make package-tools`"
  type        = string
}

variable "role_arn" {
  type = string
}

variable "table_name" {
  type = string
}

locals {
  tools = ["lookup_payment", "check_refund_policy", "issue_refund", "notify_customer"]
}

resource "aws_cloudwatch_log_group" "tool" {
  for_each          = toset(local.tools)
  name              = "/aws/lambda/agent-${replace(each.key, "_", "-")}-${var.suffix}"
  retention_in_days = 14
}

resource "aws_lambda_function" "tool" {
  for_each         = toset(local.tools)
  function_name    = "agent-${replace(each.key, "_", "-")}-${var.suffix}"
  role             = var.role_arn
  runtime          = "python3.12"
  handler          = "tools.${each.key}.handler"
  filename         = var.zip_path
  source_code_hash = filebase64sha256(var.zip_path)
  timeout          = 10
  memory_size      = 256

  environment {
    variables = {
      STATE_TABLE = var.table_name
    }
  }

  depends_on = [aws_cloudwatch_log_group.tool]
}

output "function_names" {
  value = { for k, f in aws_lambda_function.tool : k => f.function_name }
}
