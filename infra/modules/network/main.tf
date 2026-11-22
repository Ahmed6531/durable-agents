# One region's network: VPC, 2 public subnets in 2 AZs, internet gateway,
# route table, and the two security groups (ALB and app instances).
# No NAT gateway: instances get public IPs to reach AWS APIs.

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

variable "cidr" {
  description = "VPC CIDR block"
  type        = string
}

variable "app_port" {
  description = "Port the FastAPI service listens on"
  type        = number
  default     = 8000
}

data "aws_availability_zones" "available" {
  state = "available"
}

locals {
  azs = slice(data.aws_availability_zones.available.names, 0, 2)
}

resource "aws_vpc" "this" {
  cidr_block           = var.cidr
  enable_dns_support   = true
  enable_dns_hostnames = true
  tags                 = { Name = "agent-vpc-${var.suffix}" }
}

resource "aws_internet_gateway" "this" {
  vpc_id = aws_vpc.this.id
  tags   = { Name = "agent-igw-${var.suffix}" }
}

resource "aws_subnet" "public" {
  count                   = 2
  vpc_id                  = aws_vpc.this.id
  availability_zone       = local.azs[count.index]
  cidr_block              = cidrsubnet(var.cidr, 8, count.index)
  map_public_ip_on_launch = true
  tags                    = { Name = "agent-public-${count.index + 1}-${var.suffix}" }
}

resource "aws_route_table" "public" {
  vpc_id = aws_vpc.this.id
  tags   = { Name = "agent-rt-public-${var.suffix}" }
}

resource "aws_route" "internet" {
  route_table_id         = aws_route_table.public.id
  destination_cidr_block = "0.0.0.0/0"
  gateway_id             = aws_internet_gateway.this.id
}

resource "aws_route_table_association" "public" {
  count          = 2
  subnet_id      = aws_subnet.public[count.index].id
  route_table_id = aws_route_table.public.id
}

# --- Security groups ---

resource "aws_security_group" "alb" {
  name        = "agent-alb-sg-${var.suffix}"
  description = "ALB: HTTP from anywhere"
  vpc_id      = aws_vpc.this.id
  tags        = { Name = "agent-alb-sg-${var.suffix}" }
}

resource "aws_vpc_security_group_ingress_rule" "alb_http" {
  security_group_id = aws_security_group.alb.id
  cidr_ipv4         = "0.0.0.0/0"
  ip_protocol       = "tcp"
  from_port         = 80
  to_port           = 80
}

resource "aws_vpc_security_group_egress_rule" "alb_all" {
  security_group_id = aws_security_group.alb.id
  cidr_ipv4         = "0.0.0.0/0"
  ip_protocol       = "-1"
}

resource "aws_security_group" "app" {
  name        = "agent-app-sg-${var.suffix}"
  description = "App instances: service port from the ALB only"
  vpc_id      = aws_vpc.this.id
  tags        = { Name = "agent-app-sg-${var.suffix}" }
}

resource "aws_vpc_security_group_ingress_rule" "app_from_alb" {
  security_group_id            = aws_security_group.app.id
  referenced_security_group_id = aws_security_group.alb.id
  ip_protocol                  = "tcp"
  from_port                    = var.app_port
  to_port                      = var.app_port
}

# Instances need outbound HTTPS to reach DynamoDB, SQS, SSM, S3, Lambda, Bedrock and pip.
resource "aws_vpc_security_group_egress_rule" "app_all" {
  security_group_id = aws_security_group.app.id
  cidr_ipv4         = "0.0.0.0/0"
  ip_protocol       = "-1"
}

# Used only by scripts/fail_region.sh (#31): swapping the ALB onto this group
# (no rules at all) makes the region stop answering, like an outage. Terraform
# removes the default allow-all egress rule from groups it creates.
resource "aws_security_group" "alb_blocked" {
  name        = "agent-alb-blocked-sg-${var.suffix}"
  description = "Simulated outage: no traffic in or out"
  vpc_id      = aws_vpc.this.id
  tags        = { Name = "agent-alb-blocked-sg-${var.suffix}" }
}

output "vpc_id" {
  value = aws_vpc.this.id
}

output "public_subnet_ids" {
  value = aws_subnet.public[*].id
}

output "alb_sg_id" {
  value = aws_security_group.alb.id
}

output "app_sg_id" {
  value = aws_security_group.app.id
}
