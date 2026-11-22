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
