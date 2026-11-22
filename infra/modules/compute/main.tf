# One region's compute: launch template, Auto Scaling group, ALB, target group, listener.
# User data = export lines + deploy/bootstrap.sh (Mazen's service contract §3).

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

variable "vpc_id" {
  type = string
}

variable "subnet_ids" {
  type = list(string)
}

variable "alb_sg_id" {
  type = string
}

variable "app_sg_id" {
  type = string
}

variable "instance_profile_name" {
  type = string
}

variable "artifact_bucket" {
  type = string
}

variable "queue_url" {
  type = string
}

variable "table_name" {
  type    = string
  default = "agent_state"
}

variable "app_version" {
  description = "Git short SHA of releases/app-<version>.zip. Empty = nothing uploaded yet."
  type        = string
  default     = ""
}

variable "setup" {
  description = "Experiment setup A | B | C"
  type        = string
  default     = "B"
}

variable "desired" {
  description = "Instances to run. Keep 0 until a zip is uploaded and app_version is set."
  type        = number
  default     = 0
}

variable "max_size" {
  type    = number
  default = 2
}

variable "instance_type" {
  type    = string
  default = "t3.small"
}

variable "app_port" {
  type    = number
  default = 8000
}

locals {
  bootstrap_path = "${path.root}/../deploy/bootstrap.sh"
  bootstrap      = fileexists(local.bootstrap_path) ? file(local.bootstrap_path) : ""
  user_data      = <<-EOT
    #!/bin/bash
    export APP_VERSION=${var.app_version}
    export ARTIFACT_BUCKET=${var.artifact_bucket}
    export TABLE_NAME=${var.table_name}
    export STATE_TABLE=${var.table_name}
    export QUEUE_URL=${var.queue_url}
    export SETUP=${var.setup}
    ${local.bootstrap}
  EOT
  tags = {
    project = "durable-agents"
  }
}

# Latest Amazon Linux 2023, as the service contract asks.
data "aws_ssm_parameter" "al2023" {
  name = "/aws/service/ami-amazon-linux-latest/al2023-ami-kernel-default-x86_64"
}

resource "aws_launch_template" "app" {
  name          = "agent-lt-${var.suffix}"
  image_id      = data.aws_ssm_parameter.al2023.insecure_value
  instance_type = var.instance_type
  user_data     = base64encode(local.user_data)

  iam_instance_profile {
    name = var.instance_profile_name
  }

  # Public IP: no NAT gateway, so this is how instances reach S3, PyPI and AWS APIs.
  network_interfaces {
    associate_public_ip_address = true
    security_groups             = [var.app_sg_id]
  }

  metadata_options {
    http_tokens   = "required" # IMDSv2, which bootstrap.sh uses
    http_endpoint = "enabled"
  }

  tag_specifications {
    resource_type = "instance"
    tags          = merge(local.tags, { Name = "agent-app-${var.suffix}" })
  }

  tag_specifications {
    resource_type = "volume"
    tags          = merge(local.tags, { Name = "agent-app-${var.suffix}" })
  }
}

resource "aws_lb" "app" {
  name               = "agent-alb-${var.suffix}"
  load_balancer_type = "application"
  internal           = false
  subnets            = var.subnet_ids
  security_groups    = [var.alb_sg_id]
}

resource "aws_lb_target_group" "app" {
  name                 = "agent-tg-${var.suffix}"
  port                 = var.app_port
  protocol             = "HTTP"
  vpc_id               = var.vpc_id
  deregistration_delay = 10

  health_check {
    path                = "/health"
    matcher             = "200"
    interval            = 10
    timeout             = 5
    healthy_threshold   = 2
    unhealthy_threshold = 2
  }
}

resource "aws_lb_listener" "http" {
  load_balancer_arn = aws_lb.app.arn
  port              = 80
  protocol          = "HTTP"

  default_action {
    type             = "forward"
    target_group_arn = aws_lb_target_group.app.arn
  }
}

resource "aws_autoscaling_group" "app" {
  name                = "agent-asg-${var.suffix}"
  min_size            = var.desired > 0 ? 1 : 0
  max_size            = var.max_size
  desired_capacity    = var.desired
  vpc_zone_identifier = var.subnet_ids
  target_group_arns   = [aws_lb_target_group.app.arn]
  # ELB: an instance that fails /health on the ALB is replaced. The grace period
  # covers first boot (dnf + pip install) before checks count.
  health_check_type         = "ELB"
  health_check_grace_period = 300

  launch_template {
    id      = aws_launch_template.app.id
    version = aws_launch_template.app.latest_version
  }

  # A changed launch template (new APP_VERSION) rolls the instances.
  instance_refresh {
    strategy = "Rolling"
    preferences {
      min_healthy_percentage = 0
    }
  }

  tag {
    key                 = "project"
    value               = "durable-agents"
    propagate_at_launch = true
  }

  # Failure scripts (fail_region, start_standby) change capacity from the CLI.
  lifecycle {
    ignore_changes = [desired_capacity]

    precondition {
      condition     = var.desired == 0 || (var.app_version != "" && local.bootstrap != "")
      error_message = "To run instances, set app_version to an uploaded zip and make sure deploy/bootstrap.sh is in the repo (Mazen's PR #63)."
    }
  }
}

output "alb_dns" {
  value = aws_lb.app.dns_name
}

# Needed for Route 53 alias records (#30).
output "alb_zone_id" {
  value = aws_lb.app.zone_id
}

output "alb_arn" {
  value = aws_lb.app.arn
}

output "asg_name" {
  value = aws_autoscaling_group.app.name
}

output "target_group_arn" {
  value = aws_lb_target_group.app.arn
}
