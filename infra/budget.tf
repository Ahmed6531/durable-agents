# Billing alarm (T60). The Day 1 budget (durable-agents-spend, console, monthly $20/$50/$80)
# reacts after a mistake has cost days; this one reacts after one day. A normal day costs
# $3.51 in setup C, $2.87 in setups A and B, $1.58 at night (docs/cost.md), so a day over
# daily_cost_alarm_usd means something was left running or scaled out.
#
# Off until budget_alert_emails is set (an empty list creates nothing). AWS Budgets is a
# global service and cost data lags several hours, so the alert comes the same day, not the
# same hour. The account-wide monthly budget stays outside Terraform, as before.

variable "budget_alert_emails" {
  description = "Who gets the daily cost alarm. Empty: no alarm is created."
  type        = list(string)
  default     = []
}

variable "daily_cost_alarm_usd" {
  description = "Alarm when one day's actual cost passes this (setup C runs about $3.51 a day)."
  type        = number
  default     = 6
}

resource "aws_budgets_budget" "daily" {
  count        = length(var.budget_alert_emails) > 0 ? 1 : 0
  provider     = aws.a
  name         = "durable-agents-daily"
  budget_type  = "COST"
  limit_amount = format("%.2f", var.daily_cost_alarm_usd)
  limit_unit   = "USD"
  time_unit    = "DAILY"

  notification {
    comparison_operator        = "GREATER_THAN"
    threshold                  = 100
    threshold_type             = "PERCENTAGE"
    notification_type          = "ACTUAL"
    subscriber_email_addresses = var.budget_alert_emails
  }
}
