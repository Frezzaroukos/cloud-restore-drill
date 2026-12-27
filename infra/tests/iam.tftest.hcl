# The provider is mocked: no credentials, no network, nothing is created.
# These tests read the policy text. They do not ask AWS how it evaluates it.
mock_provider "aws" {
  mock_resource "aws_s3_bucket" {
    defaults = { arn = "arn:aws:s3:::example-backups" }
  }

  mock_resource "aws_iam_openid_connect_provider" {
    defaults = { arn = "arn:aws:iam::111122223333:oidc-provider/token.actions.githubusercontent.com" }
  }

  # The provider checks that this is an ARN, so a random mock value is not enough.
  mock_resource "aws_sns_topic" {
    defaults = { arn = "arn:aws:sns:eu-central-1:111122223333:restore-drill-alerts" }
  }
}

variables {
  bucket_name       = "example-backups"
  protect_bucket    = false
  github_repository = "example-org@1001/example-repo@2002"
  github_branch     = "main"
}

# One exact comparison covers the principal, the operator and every condition. A second
# statement or a StringLike would also fail it.
run "each_role_trusts_one_workflow_on_one_branch" {
  assert {
    condition = alltrue([
      for workflow, role in { backup = aws_iam_role.backup_writer, drill = aws_iam_role.drill_reader } :
      jsondecode(role.assume_role_policy).Statement == [{
        Effect    = "Allow"
        Action    = "sts:AssumeRoleWithWebIdentity"
        Principal = { Federated = "arn:aws:iam::111122223333:oidc-provider/token.actions.githubusercontent.com" }
        Condition = {
          StringEquals = {
            "token.actions.githubusercontent.com:aud"      = "sts.amazonaws.com"
            "token.actions.githubusercontent.com:sub"      = "repo:example-org@1001/example-repo@2002:ref:refs/heads/main"
            "token.actions.githubusercontent.com:workflow" = workflow
          }
        }
      }]
    ])
    error_message = "Each role must trust exactly one workflow on one branch of one repository."
  }
}

run "repository_wildcard_is_rejected" {
  command = plan

  variables {
    github_repository = "example-org@1001/*"
  }

  expect_failures = [var.github_repository]
}

run "repository_without_ids_is_rejected" {
  command = plan

  variables {
    github_repository = "example-org/example-repo"
  }

  expect_failures = [var.github_repository]
}

run "branch_wildcard_is_rejected" {
  command = plan

  variables {
    github_branch = "*"
  }

  expect_failures = [var.github_branch]
}

# The two policies are compared in full, so any new right fails the test until someone
# adds it here too.
run "reader_can_only_read_and_report" {
  assert {
    condition = jsondecode(aws_iam_role_policy.drill_reader.policy).Statement == [
      {
        Effect   = "Allow"
        Action   = ["s3:ListBucket", "s3:GetBucketLocation"]
        Resource = ["arn:aws:s3:::example-backups"]
      },
      {
        Effect   = "Allow"
        Action   = ["s3:GetObject"]
        Resource = ["arn:aws:s3:::example-backups/*"]
      },
      {
        Effect    = "Allow"
        Action    = ["cloudwatch:PutMetricData"]
        Resource  = ["*"]
        Condition = { StringEquals = { "cloudwatch:namespace" = "RestoreDrill" } }
      },
    ]
    error_message = "The reader policy changed."
  }
}

run "writer_can_add_files_and_delete_only_locks" {
  assert {
    condition = jsondecode(aws_iam_role_policy.backup_writer.policy).Statement == [
      {
        Effect   = "Allow"
        Action   = ["s3:ListBucket", "s3:GetBucketLocation"]
        Resource = ["arn:aws:s3:::example-backups"]
      },
      {
        Effect   = "Allow"
        Action   = ["s3:GetObject", "s3:PutObject"]
        Resource = ["arn:aws:s3:::example-backups/*"]
      },
      {
        Effect   = "Allow"
        Action   = ["s3:DeleteObject"]
        Resource = ["arn:aws:s3:::example-backups/locks/*"]
      },
    ]
    error_message = "The writer policy changed."
  }
}
