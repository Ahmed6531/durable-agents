# #22 Payment tool Lambdas in both regions.
# Off until the handler code from #19 exists. To deploy:
#   make package-tools     (zip with tools/ and state/ at its root)
#   terraform apply -var tools_zip=../build/tools.zip

variable "tools_zip" {
  description = "Path to the tools zip. Empty = Lambdas not deployed yet."
  type        = string
  default     = ""
}

locals {
  lambdas_on = var.tools_zip != ""
}

data "aws_iam_policy_document" "lambda_assume" {
  statement {
    actions = ["sts:AssumeRole"]
    principals {
      type        = "Service"
      identifiers = ["lambda.amazonaws.com"]
    }
  }
}

resource "aws_iam_role" "tools" {
  count              = local.lambdas_on ? 1 : 0
  provider           = aws.a
  name               = "agent-tools-role"
  assume_role_policy = data.aws_iam_policy_document.lambda_assume.json
}

# The tools write the outbox row (conditional put) and read it back for replays.
data "aws_iam_policy_document" "tools" {
  statement {
    sid       = "Outbox"
    actions   = ["dynamodb:GetItem", "dynamodb:PutItem", "dynamodb:ConditionCheckItem"]
    resources = ["arn:aws:dynamodb:*:${local.acct}:table/${aws_dynamodb_table.state.name}"]
  }

  statement {
    sid       = "Logs"
    actions   = ["logs:CreateLogStream", "logs:PutLogEvents"]
    resources = ["arn:aws:logs:*:${local.acct}:log-group:/aws/lambda/agent-*:*"]
  }
}

resource "aws_iam_role_policy" "tools" {
  count    = local.lambdas_on ? 1 : 0
  provider = aws.a
  name     = "agent-tools-policy"
  role     = aws_iam_role.tools[0].id
  policy   = data.aws_iam_policy_document.tools.json
}

module "tools_a" {
  count      = local.lambdas_on ? 1 : 0
  source     = "./modules/tools"
  providers  = { aws = aws.a }
  suffix     = "use1"
  zip_path   = var.tools_zip
  role_arn   = aws_iam_role.tools[0].arn
  table_name = aws_dynamodb_table.state.name
}

module "tools_b" {
  count      = local.lambdas_on ? 1 : 0
  source     = "./modules/tools"
  providers  = { aws = aws.b }
  suffix     = "usw2"
  zip_path   = var.tools_zip
  role_arn   = aws_iam_role.tools[0].arn
  table_name = aws_dynamodb_table.state.name
}

output "tool_functions" {
  value = local.lambdas_on ? {
    a = module.tools_a[0].function_names
    b = module.tools_b[0].function_names
  } : null
}
