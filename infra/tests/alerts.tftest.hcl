# The provider is mocked: no credentials, no network, nothing is created.
mock_provider "aws" {
  mock_resource "aws_s3_bucket" {
    defaults = { arn = "arn:aws:s3:::example-backups" }
  }

  mock_resource "aws_sns_topic" {
    defaults = { arn = "arn:aws:sns:eu-central-1:111122223333:restore-drill-alerts" }
  }

  mock_data "aws_caller_identity" {
    defaults = { account_id = "111122223333" }
  }
}

variables {
  bucket_name       = "example-backups"
  protect_bucket    = false
  github_repository = "example-org@1001/example-repo@2002"
}

run "alarm_fires_on_failure_and_on_silence" {
  # A failed drill publishes 0, which is below 1.
  assert {
    condition = (
      aws_cloudwatch_metric_alarm.drill.comparison_operator == "LessThanThreshold" &&
      aws_cloudwatch_metric_alarm.drill.threshold == 1 &&
      aws_cloudwatch_metric_alarm.drill.evaluation_periods == 1
    )
    error_message = "One failed drill must be enough to fire the alarm."
  }

  assert {
    condition     = aws_cloudwatch_metric_alarm.drill.treat_missing_data == "breaching"
    error_message = "Missing data must count as a failure."
  }

  assert {
    condition = one([
      for query in aws_cloudwatch_metric_alarm.drill.metric_query : query.expression if query.return_data == true
    ]) == "FILL(drill, 0)"
    error_message = "A gap in the metric must be read as 0."
  }

  assert {
    condition = [
      for query in aws_cloudwatch_metric_alarm.drill.metric_query :
      "${query.metric[0].namespace}/${query.metric[0].metric_name} ${query.metric[0].stat} ${query.metric[0].period}"
      if query.id == "drill"
    ] == ["RestoreDrill/Success Minimum 108000"]
    error_message = "The alarm must watch the lowest RestoreDrill/Success value over 30 hours."
  }

  assert {
    condition     = aws_cloudwatch_metric_alarm.drill.alarm_actions == toset([aws_sns_topic.alerts.arn])
    error_message = "The alarm must notify the topic."
  }
}

run "window_over_seven_days_is_rejected" {
  command = plan

  variables {
    alarm_window_hours = 169
  }

  expect_failures = [var.alarm_window_hours]
}

run "topic_accepts_only_alarm_and_budget_of_this_account" {
  assert {
    condition = jsondecode(aws_sns_topic_policy.alerts.policy).Statement == [{
      Sid       = "AllowAlarmAndBudget"
      Effect    = "Allow"
      Principal = { Service = ["cloudwatch.amazonaws.com", "budgets.amazonaws.com"] }
      Action    = "sns:Publish"
      Resource  = "arn:aws:sns:eu-central-1:111122223333:restore-drill-alerts"
      Condition = { StringEquals = { "aws:SourceAccount" = "111122223333" } }
    }]
    error_message = "Only CloudWatch and Budgets of this account may publish."
  }
}

run "no_email_means_no_subscription" {
  assert {
    condition     = length(aws_sns_topic_subscription.email) == 0
    error_message = "There must be no subscription without an address."
  }
}

run "email_is_subscribed_when_set" {
  variables {
    alert_email = "ops@example.com"
  }

  assert {
    condition     = aws_sns_topic_subscription.email[0].endpoint == "ops@example.com"
    error_message = "The address must be subscribed to the topic."
  }
}

run "budget_notifies_the_topic" {
  assert {
    condition = (
      aws_budgets_budget.monthly.limit_amount == "5" &&
      one(aws_budgets_budget.monthly.notification).subscriber_sns_topic_arns == toset([aws_sns_topic.alerts.arn])
    )
    error_message = "The budget must notify the topic."
  }
}
