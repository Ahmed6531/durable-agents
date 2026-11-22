# EC2 instance role + instance profile for the agent service.
# IAM is global, so it is created once (through provider a) and used in both regions.
# Resources are scoped by the agent-* naming scheme and this account.

data "aws_caller_identity" "current" {
  provider = aws.a
}

locals {
  acct = data.aws_caller_identity.current.account_id
}

data "aws_iam_policy_document" "ec2_assume" {
  statement {
    actions = ["sts:AssumeRole"]
    principals {
      type        = "Service"
      identifiers = ["ec2.amazonaws.com"]
    }
  }
}

resource "aws_iam_role" "instance" {
  provider           = aws.a
  name               = "agent-instance-role"
  assume_role_policy = data.aws_iam_policy_document.ec2_assume.json
}

data "aws_iam_policy_document" "instance" {
  statement {
    sid = "DynamoDB"
    actions = [
      "dynamodb:GetItem", "dynamodb:PutItem", "dynamodb:UpdateItem", "dynamodb:DeleteItem",
      "dynamodb:Query", "dynamodb:Scan", "dynamodb:BatchGetItem", "dynamodb:BatchWriteItem",
      "dynamodb:ConditionCheckItem", "dynamodb:DescribeTable",
    ]
    # agent_state, agent-events-* and their indexes, in any region
    resources = [
      "arn:aws:dynamodb:*:${local.acct}:table/agent*",
      "arn:aws:dynamodb:*:${local.acct}:table/agent*/index/*",
    ]
  }

  statement {
    sid = "SQS"
    actions = [
      "sqs:SendMessage", "sqs:ReceiveMessage", "sqs:DeleteMessage",
      "sqs:ChangeMessageVisibility", "sqs:GetQueueAttributes", "sqs:GetQueueUrl",
    ]
    resources = ["arn:aws:sqs:*:${local.acct}:agent-*"]
  }

  statement {
    sid       = "SSMRead"
    actions   = ["ssm:GetParameter", "ssm:GetParameters", "ssm:GetParametersByPath"]
    resources = ["arn:aws:ssm:*:${local.acct}:parameter/agents/*"]
  }

  statement {
    sid       = "LambdaInvoke"
    actions   = ["lambda:InvokeFunction"]
    resources = ["arn:aws:lambda:*:${local.acct}:function:agent-*"]
  }

  statement {
    sid     = "BedrockInvoke"
    actions = ["bedrock:InvokeModel", "bedrock:InvokeModelWithResponseStream"]
    # Model and cross-region inference-profile ARNs vary; tighten once #6 picks the model.
    resources = ["*"]
  }

  statement {
    sid = "Logs"
    actions = [
      "logs:CreateLogGroup", "logs:CreateLogStream", "logs:PutLogEvents", "logs:DescribeLogStreams",
    ]
    resources = [
      "arn:aws:logs:*:${local.acct}:log-group:agent-*",
      "arn:aws:logs:*:${local.acct}:log-group:agent-*:*",
    ]
  }

  statement {
    sid       = "ArtifactRead"
    actions   = ["s3:GetObject"]
    resources = ["arn:aws:s3:::agent-artifacts-*/*"]
  }

  statement {
    sid       = "ArtifactList"
    actions   = ["s3:ListBucket"]
    resources = ["arn:aws:s3:::agent-artifacts-*"]
  }
}

resource "aws_iam_role_policy" "instance" {
  provider = aws.a
  name     = "agent-instance-policy"
  role     = aws_iam_role.instance.id
  policy   = data.aws_iam_policy_document.instance.json
}

# Extra beyond the plan: lets Mazen open a shell on instances with Session Manager
# instead of SSH keys (no port 22 open). Remove if the team does not want it.
resource "aws_iam_role_policy_attachment" "ssm_core" {
  provider   = aws.a
  role       = aws_iam_role.instance.name
  policy_arn = "arn:aws:iam::aws:policy/AmazonSSMManagedInstanceCore"
}

resource "aws_iam_instance_profile" "instance" {
  provider = aws.a
  name     = "agent-instance-profile"
  role     = aws_iam_role.instance.name
}
