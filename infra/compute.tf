# #14 Compute in region A and #23 region B (same module).
# B is a cold standby: ALB and ASG exist, 0 instances until start_standby.sh (#31).
#
# Deploying a new version:
#   terraform apply -var app_version=<git short SHA> -var a_desired=1

variable "app_version" {
  description = "Git short SHA of releases/app-<version>.zip, uploaded with scripts/upload.py"
  type        = string
  default     = ""
}

variable "a_desired" {
  description = "Instances in region A. 0 until a zip is uploaded."
  type        = number
  default     = 0
}

variable "b_desired" {
  description = "Instances in region B at create time. Cold standby = 0; scripts change it later."
  type        = number
  default     = 0
}

module "compute_a" {
  source    = "./modules/compute"
  providers = { aws = aws.a }

  suffix                = "use1"
  vpc_id                = module.network_a.vpc_id
  subnet_ids            = module.network_a.public_subnet_ids
  alb_sg_id             = module.network_a.alb_sg_id
  app_sg_id             = module.network_a.app_sg_id
  instance_profile_name = aws_iam_instance_profile.instance.name
  artifact_bucket       = module.regional_a.bucket
  queue_url             = module.regional_a.queue_url
  table_name            = aws_dynamodb_table.state.name
  app_version           = var.app_version
  desired               = var.a_desired
}

output "a_alb_dns" {
  value = module.compute_a.alb_dns
}

output "a_asg_name" {
  value = module.compute_a.asg_name
}

module "compute_b" {
  source    = "./modules/compute"
  providers = { aws = aws.b }

  suffix                = "usw2"
  vpc_id                = module.network_b.vpc_id
  subnet_ids            = module.network_b.public_subnet_ids
  alb_sg_id             = module.network_b.alb_sg_id
  app_sg_id             = module.network_b.app_sg_id
  instance_profile_name = aws_iam_instance_profile.instance.name
  artifact_bucket       = module.regional_b.bucket
  queue_url             = module.regional_b.queue_url
  table_name            = aws_dynamodb_table.state.name
  app_version           = var.app_version
  desired               = var.b_desired
}

output "b_alb_dns" {
  value = module.compute_b.alb_dns
}

output "b_asg_name" {
  value = module.compute_b.asg_name
}
