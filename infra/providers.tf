terraform {
  required_version = ">= 1.10" # needed for use_lockfile

  required_providers {
    aws = {
      source  = "hashicorp/aws"
      version = "~> 6.0"
    }
  }

  # State bucket is created once by infra/bootstrap.
  backend "s3" {
    bucket       = "agent-tfstate-use2-z1xfmf"
    key          = "durable-agents/main.tfstate"
    region       = "us-east-2"
    encrypt      = true
    use_lockfile = true
  }
}

locals {
  tags = {
    project = "durable-agents"
  }
}

# Region A (primary). Route 53 health-check metrics live here.
provider "aws" {
  alias  = "a"
  region = "us-east-1"
  default_tags {
    tags = local.tags
  }
}

# Region B (standby).
provider "aws" {
  alias  = "b"
  region = "us-west-2"
  default_tags {
    tags = local.tags
  }
}
