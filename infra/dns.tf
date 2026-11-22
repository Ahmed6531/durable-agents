# #4 Domain. durable-agents.click was registered in the Route 53 console (1 year,
# auto-renew off, privacy on). Registration created this public hosted zone, so
# Terraform reads it instead of creating a second zone.
# #30 (Day 4) adds the failover records and health checks here.

data "aws_route53_zone" "main" {
  provider     = aws.a
  name         = "durable-agents.click"
  private_zone = false
}

output "domain" {
  value = data.aws_route53_zone.main.name
}

output "hosted_zone_id" {
  value = data.aws_route53_zone.main.zone_id
}
