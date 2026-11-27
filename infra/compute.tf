# #14 Compute in region A and #23 region B (same module).
# B is a cold standby: ALB and ASG exist, 0 instances until start_standby.sh (#31).
# Setup C (#42) is a warm standby: b_desired = 1 keeps one instance running in B.
#
# Everything deployable is set in deploy.auto.tfvars (app_version, a_desired,
# b_desired, experiment_setup); change it by PR, Kamel applies.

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
  description = "Instances kept in region B: 0 = cold standby (setups A, B), 1 = warm standby (setup C). Sets the ASG minimum, so AWS starts or stops the instance."
  type        = number
  default     = 0
}

variable "max_instances" {
  description = "Upper bound for backlog scale-out in each region (ASG max_size). 2 pins A at a_desired."
  type        = number
  default     = 4
}

variable "experiment_setup" {
  description = "Experiment setup A | B | C, passed to the service as SETUP in both regions"
  type        = string
  default     = "B"
  validation {
    condition     = contains(["A", "B", "C"], var.experiment_setup)
    error_message = "experiment_setup must be A, B or C."
  }
}

variable "model_mode" {
  description = "Agent model in both regions, passed to the service as MODEL_MODE: stub (deterministic) or bedrock (docs/bedrock.md)"
  type        = string
  default     = "stub"
  validation {
    condition     = contains(["stub", "bedrock"], var.model_mode)
    error_message = "model_mode must be stub or bedrock."
  }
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
  max_size              = var.max_instances
  setup                 = var.experiment_setup
  model_mode            = var.model_mode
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
  max_size              = var.max_instances
  setup                 = var.experiment_setup
  model_mode            = var.model_mode
}

output "b_alb_dns" {
  value = module.compute_b.alb_dns
}

output "b_asg_name" {
  value = module.compute_b.asg_name
}
