mock_provider "aws" {}

run "accepts_general_purpose_name" {
  command = plan

  variables {
    bucket_name = "example.build-artifacts"
  }
}

run "rejects_short_name" {
  command = plan

  variables {
    bucket_name = "ab"
  }

  expect_failures = [var.bucket_name]
}

run "rejects_uppercase_name" {
  command = plan

  variables {
    bucket_name = "Example-artifacts"
  }

  expect_failures = [var.bucket_name]
}

run "rejects_adjacent_periods" {
  command = plan

  variables {
    bucket_name = "example..artifacts"
  }

  expect_failures = [var.bucket_name]
}

run "rejects_ipv4_shape" {
  command = plan

  variables {
    bucket_name = "192.0.2.10"
  }

  expect_failures = [var.bucket_name]
}

run "rejects_reserved_prefix" {
  command = plan

  variables {
    bucket_name = "amzn-s3-demo-artifacts"
  }

  expect_failures = [var.bucket_name]
}

run "rejects_account_regional_suffix" {
  command = plan

  variables {
    bucket_name = "example-artifacts-an"
  }

  expect_failures = [var.bucket_name]
}
