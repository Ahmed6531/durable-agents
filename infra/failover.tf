# #30 DNS failover: durable-agents.click answers with region A's ALB while A is
# healthy, and with region B's ALB when A's health check fails.
#
# Health checks call each ALB's /health from Route 53's checkers around the world
# (the ALB security group allows port 80 from anywhere). Fastest settings:
# 10 s interval, 1 failure. Measure real failover time from the probe, never
# assume it from these numbers (plan correction 4: measure from the first
# successful response served by B).
#
# If both regions are unhealthy, Route 53 keeps answering with the primary (A).
# So with B as a cold standby, start_standby.sh must bring B up before traffic
# can move.

locals {
  regions = {
    a = { dns = module.compute_a.alb_dns, zone = module.compute_a.alb_zone_id, role = "PRIMARY", sfx = "use1" }
    b = { dns = module.compute_b.alb_dns, zone = module.compute_b.alb_zone_id, role = "SECONDARY", sfx = "usw2" }
  }
}

resource "aws_route53_health_check" "alb" {
  for_each          = local.regions
  provider          = aws.a
  type              = "HTTP"
  fqdn              = each.value.dns
  port              = 80
  resource_path     = "/health"
  request_interval  = 10
  failure_threshold = 1

  tags = {
    Name = "agent-hc-${each.value.sfx}"
  }
}

resource "aws_route53_record" "app" {
  for_each        = local.regions
  provider        = aws.a
  zone_id         = data.aws_route53_zone.main.zone_id
  name            = data.aws_route53_zone.main.name
  type            = "A"
  set_identifier  = "agent-${each.value.sfx}"
  health_check_id = aws_route53_health_check.alb[each.key].id

  failover_routing_policy {
    type = each.value.role
  }

  alias {
    name                   = each.value.dns
    zone_id                = each.value.zone
    evaluate_target_health = true
  }
}

output "app_url" {
  value = "http://${data.aws_route53_zone.main.name}"
}

output "health_check_ids" {
  value = { for k, h in aws_route53_health_check.alb : k => h.id }
}
