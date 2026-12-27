# The provider is mocked: no credentials, no network, nothing is created.
mock_provider "aws" {
  mock_resource "aws_s3_bucket" {
    defaults = { arn = "arn:aws:s3:::example-backups" }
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
}

run "public_access_is_blocked" {
  assert {
    condition = alltrue([
      aws_s3_bucket_public_access_block.backup.block_public_acls,
      aws_s3_bucket_public_access_block.backup.block_public_policy,
      aws_s3_bucket_public_access_block.backup.ignore_public_acls,
      aws_s3_bucket_public_access_block.backup.restrict_public_buckets,
    ])
    error_message = "All four public access settings must be on."
  }

  assert {
    condition     = aws_s3_bucket_public_access_block.backup.bucket == aws_s3_bucket.backup.id
    error_message = "The block must apply to the backup bucket."
  }
}

run "bucket_policy_only_denies_plain_http" {
  assert {
    condition = jsondecode(aws_s3_bucket_policy.backup.policy).Statement == [{
      Sid       = "DenyPlainHttp"
      Effect    = "Deny"
      Principal = "*"
      Action    = "s3:*"
      Resource  = ["arn:aws:s3:::example-backups", "arn:aws:s3:::example-backups/*"]
      Condition = { Bool = { "aws:SecureTransport" = "false" } }
    }]
    error_message = "The bucket policy must hold one statement that denies requests without TLS."
  }
}

run "objects_are_versioned_and_encrypted" {
  assert {
    condition     = aws_s3_bucket_versioning.backup.versioning_configuration[0].status == "Enabled"
    error_message = "Versioning must be on."
  }

  assert {
    condition = alltrue([
      for rule in aws_s3_bucket_server_side_encryption_configuration.backup.rule :
      rule.apply_server_side_encryption_by_default[0].sse_algorithm == "AES256"
    ])
    error_message = "Encryption at rest must be on."
  }
}

run "lifecycle_never_expires_current_objects" {
  assert {
    condition = alltrue([
      for rule in aws_s3_bucket_lifecycle_configuration.backup.rule :
      try(rule.expiration[0].days, 0) == 0 && try(rule.expiration[0].date, null) == null
    ])
    error_message = "No rule may expire current objects."
  }

  assert {
    condition     = aws_s3_bucket_lifecycle_configuration.backup.rule[0].noncurrent_version_expiration[0].noncurrent_days == 30
    error_message = "Old versions must expire after old_version_days."
  }
}

run "short_retention_is_rejected" {
  command = plan

  variables {
    old_version_days = 1
  }

  expect_failures = [var.old_version_days]
}
