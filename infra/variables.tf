variable "region" {
  description = "AWS region for every resource."
  type        = string
  default     = "eu-central-1"
}

variable "name" {
  description = "Prefix for the names of the roles, topic, alarm and budget."
  type        = string
  default     = "restore-drill"
}

variable "bucket_name" {
  description = "Name of the backup bucket. Must be unique across all of AWS."
  type        = string

  validation {
    condition     = can(regex("^[a-z0-9][a-z0-9-]{1,61}[a-z0-9]$", var.bucket_name))
    error_message = "Use 3 to 63 lowercase letters, digits or hyphens. Start and end with a letter or digit."
  }
}

variable "protect_bucket" {
  description = "Refuse every plan that would delete the backup bucket. The tests turn it off, because they delete what they create."
  type        = bool
  default     = true
}

# GitHub puts numeric IDs in the OIDC subject of every repository created after
# 15 July 2026, so a deleted and re-registered name cannot pass as the original.
# This prints the value:
#   gh api repos/OWNER/NAME --jq '"\(.owner.login)@\(.owner.id)/\(.name)@\(.id)"'
variable "github_repository" {
  description = "Repository allowed to assume the roles, as OWNER@OWNER_ID/NAME@REPOSITORY_ID."
  type        = string

  validation {
    condition     = can(regex("^[A-Za-z0-9-]+@[0-9]+/[A-Za-z0-9._-]+@[0-9]+$", var.github_repository))
    error_message = "Use OWNER@OWNER_ID/NAME@REPOSITORY_ID, without wildcards."
  }
}

variable "github_branch" {
  description = "Branch allowed to assume the roles."
  type        = string
  default     = "main"

  validation {
    condition     = can(regex("^[A-Za-z0-9._/-]+$", var.github_branch))
    error_message = "Use one branch name, without wildcards."
  }
}

variable "alert_email" {
  description = "Address that receives alarm and budget messages. Null creates no subscription."
  type        = string
  default     = null
}

variable "old_version_days" {
  description = "Days to keep an object version after it was overwritten or deleted."
  type        = number
  default     = 30

  validation {
    condition     = var.old_version_days >= 7
    error_message = "Keep old versions for at least 7 days, so there is time to notice a bad delete."
  }
}

# The drill runs once a day. Six extra hours cover a late GitHub schedule.
variable "alarm_window_hours" {
  description = "Hours the alarm looks back. It fires if a drill failed, or none reported, in that time."
  type        = number
  default     = 30

  validation {
    condition     = var.alarm_window_hours >= 1 && var.alarm_window_hours <= 168 && floor(var.alarm_window_hours) == var.alarm_window_hours
    error_message = "Use whole hours from 1 to 168. A CloudWatch alarm cannot look back more than 7 days."
  }
}

variable "monthly_budget_usd" {
  description = "Expected monthly cost of the whole AWS account, in US dollars. A message is sent at 80 percent. Spending is not stopped."
  type        = number
  default     = 5
}
