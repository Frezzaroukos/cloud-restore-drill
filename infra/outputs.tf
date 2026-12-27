output "bucket" {
  description = "Name of the backup bucket."
  value       = aws_s3_bucket.backup.bucket
}

output "backup_writer_role_arn" {
  description = "Role for the workflow that writes backups."
  value       = aws_iam_role.backup_writer.arn
}

output "drill_reader_role_arn" {
  description = "Role for the workflow that runs the restore drill."
  value       = aws_iam_role.drill_reader.arn
}

output "alerts_topic_arn" {
  description = "SNS topic that receives alarm and budget messages."
  value       = aws_sns_topic.alerts.arn
}
