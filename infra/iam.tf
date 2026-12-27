# AWS allows one provider per URL in an account. If yours already has it, import it:
#   tofu import aws_iam_openid_connect_provider.github ARN
# Other repositories may depend on it. Check the plan for changes to it, and read
# "Remove everything" in docs/runbook.md before you run "tofu destroy".
resource "aws_iam_openid_connect_provider" "github" {
  url            = "https://token.actions.githubusercontent.com"
  client_id_list = ["sts.amazonaws.com"]
}

locals {
  # StringEquals compares the whole value, so another repository, another branch or a
  # pull request does not match. The workflow name keeps the drill from asking for the
  # writer role. It does not stop someone who can change the workflows on that branch.
  github_trust = {
    for workflow in ["backup", "drill"] : workflow => jsonencode({
      Version = "2012-10-17"
      Statement = [{
        Effect    = "Allow"
        Action    = "sts:AssumeRoleWithWebIdentity"
        Principal = { Federated = aws_iam_openid_connect_provider.github.arn }
        Condition = {
          StringEquals = {
            "token.actions.githubusercontent.com:aud"      = "sts.amazonaws.com"
            "token.actions.githubusercontent.com:sub"      = "repo:${var.github_repository}:ref:refs/heads/${var.github_branch}"
            "token.actions.githubusercontent.com:workflow" = workflow
          }
        }
      }]
    })
  }
}

resource "aws_iam_role" "backup_writer" {
  name               = "${var.name}-backup-writer"
  assume_role_policy = local.github_trust["backup"]
}

# The writer can add backups but not delete them. If it overwrites an object, versioning
# keeps the old copy. It may delete lock files, because restic removes its own lock at
# the end of each run. "restic forget --prune" needs more rights than this role has.
# The restic documentation asks for GetBucketLocation, in both roles.
resource "aws_iam_role_policy" "backup_writer" {
  name = "write-backups"
  role = aws_iam_role.backup_writer.id

  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Effect   = "Allow"
        Action   = ["s3:ListBucket", "s3:GetBucketLocation"]
        Resource = [aws_s3_bucket.backup.arn]
      },
      {
        Effect   = "Allow"
        Action   = ["s3:GetObject", "s3:PutObject"]
        Resource = ["${aws_s3_bucket.backup.arn}/*"]
      },
      {
        Effect   = "Allow"
        Action   = ["s3:DeleteObject"]
        Resource = ["${aws_s3_bucket.backup.arn}/locks/*"]
      },
    ]
  })
}

resource "aws_iam_role" "drill_reader" {
  name               = "${var.name}-drill-reader"
  assume_role_policy = local.github_trust["drill"]
}

# The reader never changes the bucket. Its only other right is to report the result
# as a metric. PutMetricData has no resource-level permissions, so the namespace
# condition is the limit.
resource "aws_iam_role_policy" "drill_reader" {
  name = "read-backups"
  role = aws_iam_role.drill_reader.id

  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Effect   = "Allow"
        Action   = ["s3:ListBucket", "s3:GetBucketLocation"]
        Resource = [aws_s3_bucket.backup.arn]
      },
      {
        Effect   = "Allow"
        Action   = ["s3:GetObject"]
        Resource = ["${aws_s3_bucket.backup.arn}/*"]
      },
      {
        Effect    = "Allow"
        Action    = ["cloudwatch:PutMetricData"]
        Resource  = ["*"]
        Condition = { StringEquals = { "cloudwatch:namespace" = "RestoreDrill" } }
      },
    ]
  })
}
