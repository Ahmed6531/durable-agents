# What Mazen needs for the hand-launched instance (#21) and the compute PR (#14).

output "a_vpc_id" {
  value = module.network_a.vpc_id
}

output "a_public_subnet_ids" {
  value = module.network_a.public_subnet_ids
}

output "a_alb_sg_id" {
  value = module.network_a.alb_sg_id
}

output "a_app_sg_id" {
  value = module.network_a.app_sg_id
}

output "b_vpc_id" {
  value = module.network_b.vpc_id
}

output "b_public_subnet_ids" {
  value = module.network_b.public_subnet_ids
}

output "b_alb_sg_id" {
  value = module.network_b.alb_sg_id
}

output "b_app_sg_id" {
  value = module.network_b.app_sg_id
}

output "instance_profile_name" {
  value = aws_iam_instance_profile.instance.name
}

output "instance_role_name" {
  value = aws_iam_role.instance.name
}

# --- #13 data layer ---

output "state_table" {
  value = aws_dynamodb_table.state.name
}

output "a_queue_url" {
  value = module.regional_a.queue_url
}

output "b_queue_url" {
  value = module.regional_b.queue_url
}

output "a_artifact_bucket" {
  value = module.regional_a.bucket
}

output "b_artifact_bucket" {
  value = module.regional_b.bucket
}

# For Mazen's upload script: ARTIFACT_BUCKETS=$(terraform output -raw artifact_buckets)
output "artifact_buckets" {
  value = "us-east-1=${module.regional_a.bucket},us-west-2=${module.regional_b.bucket}"
}
