mock_provider "aws" {
  mock_resource "aws_s3_bucket" {
    defaults = {
      arn = "arn:aws:s3:::example-build-artifacts"
    }
  }
}

run "private_storage" {
  command = plan

  variables {
    bucket_name = "example-build-artifacts"
  }

  assert {
    condition = alltrue([
      aws_s3_bucket_public_access_block.artifacts.block_public_acls,
      aws_s3_bucket_public_access_block.artifacts.ignore_public_acls,
      aws_s3_bucket_public_access_block.artifacts.block_public_policy,
      aws_s3_bucket_public_access_block.artifacts.restrict_public_buckets
    ])
    error_message = "Every public access block setting must be enabled."
  }

  assert {
    condition     = one(aws_s3_bucket_ownership_controls.artifacts.rule).object_ownership == "BucketOwnerEnforced"
    error_message = "Object ownership must disable ACLs."
  }

  assert {
    condition = (
      !aws_s3_bucket.artifacts.force_destroy &&
      one(aws_s3_bucket_versioning.artifacts.versioning_configuration).status == "Enabled"
    )
    error_message = "Versioning and protection against forced bucket emptying must be enabled."
  }

  assert {
    condition     = one(one(aws_s3_bucket_server_side_encryption_configuration.artifacts.rule).apply_server_side_encryption_by_default).sse_algorithm == "AES256"
    error_message = "Default encryption must use SSE-S3."
  }
}

run "policy_scope" {
  command = apply

  variables {
    bucket_name = "example-build-artifacts"
  }

  assert {
    condition = aws_s3_bucket_policy.tls.policy == jsonencode({
      Version = "2012-10-17"
      Statement = [{
        Sid       = "DenyInsecureTransport"
        Effect    = "Deny"
        Principal = "*"
        Action    = "s3:*"
        Resource = [
          "arn:aws:s3:::example-build-artifacts",
          "arn:aws:s3:::example-build-artifacts/*"
        ]
        Condition = { Bool = { "aws:SecureTransport" = "false" } }
      }]
    })
    error_message = "The TLS policy must deny insecure requests on bucket and object resources."
  }

  assert {
    condition = output.artifact_reader_policy == jsonencode({
      Version = "2012-10-17"
      Statement = [{
        Effect   = "Allow"
        Action   = "s3:GetObject"
        Resource = "arn:aws:s3:::example-build-artifacts/releases/*"
      }]
    })
    error_message = "The consumer policy must grant only object reads under releases/."
  }
}
