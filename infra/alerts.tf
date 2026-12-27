data "aws_caller_identity" "current" {}

# Not encrypted at rest: the messages hold an alarm state and no backup data.
# CloudWatch and Budgets could only publish to an encrypted topic through a customer
# managed key, which has a monthly cost.
#trivy:ignore:AWS-0095
resource "aws_sns_topic" "alerts" {
  name = "${var.name}-alerts"
}

resource "aws_sns_topic_policy" "alerts" {
  arn = aws_sns_topic.alerts.arn

  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Sid       = "AllowAlarmAndBudget"
      Effect    = "Allow"
      Principal = { Service = ["cloudwatch.amazonaws.com", "budgets.amazonaws.com"] }
      Action    = "sns:Publish"
      Resource  = aws_sns_topic.alerts.arn
      Condition = { StringEquals = { "aws:SourceAccount" = data.aws_caller_identity.current.account_id } }
    }]
  })
}

# AWS sends a confirmation link to this address. Nothing arrives until it is opened.
resource "aws_sns_topic_subscription" "email" {
  count = var.alert_email == null ? 0 : 1

  topic_arn = aws_sns_topic.alerts.arn
  protocol  = "email"
  endpoint  = var.alert_email
}

# Each drill publishes RestoreDrill/Success, 1 or 0, without dimensions. The alarm
# takes the lowest value in the window, so one failed drill is enough to fire it.
#
# Silence must fire it too. treat_missing_data alone would do that late: CloudWatch
# also looks at data older than the window and prefers a real old value to a missing
# new one. FILL turns the gap into a 0. treat_missing_data still covers a metric that
# has no data at all, for example before the first drill.
resource "aws_cloudwatch_metric_alarm" "drill" {
  alarm_name          = "${var.name}-no-successful-drill"
  alarm_description   = "A restore drill failed, or none reported in the last ${var.alarm_window_hours} hours."
  comparison_operator = "LessThanThreshold"
  threshold           = 1
  evaluation_periods  = 1
  treat_missing_data  = "breaching"
  alarm_actions       = [aws_sns_topic.alerts.arn]
  ok_actions          = [aws_sns_topic.alerts.arn]

  metric_query {
    id          = "result"
    expression  = "FILL(drill, 0)"
    label       = "Lowest drill result"
    return_data = true
  }

  metric_query {
    id = "drill"

    metric {
      namespace   = "RestoreDrill"
      metric_name = "Success"
      stat        = "Minimum"
      period      = var.alarm_window_hours * 3600
    }
  }
}

resource "aws_budgets_budget" "monthly" {
  name         = "${var.name}-monthly"
  budget_type  = "COST"
  limit_amount = tostring(var.monthly_budget_usd)
  limit_unit   = "USD"
  time_unit    = "MONTHLY"

  notification {
    notification_type         = "ACTUAL"
    comparison_operator       = "GREATER_THAN"
    threshold                 = 80
    threshold_type            = "PERCENTAGE"
    subscriber_sns_topic_arns = [aws_sns_topic.alerts.arn]
  }

  depends_on = [aws_sns_topic_policy.alerts]
}
