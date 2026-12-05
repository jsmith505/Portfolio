# Secure artifact storage

A Terraform module for private AWS S3 build artifacts. It makes bucket settings explicit and publishes the narrowly scoped policy an existing workload could use to read a known release key.

## Verify locally

The tested versions are Terraform 1.13.5 and AWS provider 6.74.0. The committed lockfile selects and verifies the provider. Terraform 1.7 is the module's minimum for provider mocking. The registry download is required once. The following tests create no AWS resources and require no AWS credentials.

```sh
terraform init -backend=false -input=false -lockfile=readonly
terraform fmt -check -recursive
terraform validate
terraform test
```

Terraform checks the planned controls and evaluates both policies during a simulated apply. The tests cover all four public access blocks, bucket ownership, versioning, encryption, TLS, reader policy scope, and accepted and rejected bucket names.

## Design

The bucket disables ACL-based ownership, blocks public access, enables versioning, and uses default SSE-S3 encryption. Its policy denies requests made without TLS. The module validates general purpose bucket name syntax for S3's shared namespace. S3 checks partition-wide availability during creation. Choose a unique name without sensitive information. See [S3 bucket naming rules](https://docs.aws.amazon.com/AmazonS3/latest/userguide/bucketnamingrules.html).

SSE-S3 keeps the module small and avoids management of a separate key policy. A workload with customer-managed encryption requirements would need a KMS key, a key policy, and scoped permissions. Versioning provides a path to inspect and restore earlier versions. A deployment owner should rehearse that process and set retention to manage storage cost. Ordinary Terraform deletion refuses to empty a populated bucket automatically.

## Known limitations

The tests evaluate intended configuration. AWS integration, actual IAM enforcement, uploads, event logging and restoration are outside the test coverage. A deployment should decide on CloudTrail S3 data events, endpoint policies, account-level guardrails, retention and durable Terraform state. The module does not include a deployment workflow.

[Provider mocking](https://developer.hashicorp.com/terraform/language/tests/mocking) · [AWS Security Reference Architecture](https://docs.aws.amazon.com/prescriptive-guidance/latest/security-reference-architecture/)

The bucket policy assumes direct workload access. If AWS services must deliver data into the bucket, review the service-specific policy and network condition context before enabling those integrations.

## Wire a consumer role

The output is an IAM policy document. The module leaves role creation, trust configuration, and policy attachment to the caller. A deployment owner could attach it to an existing workload role in the same account as follows:

```hcl
module "artifacts" {
  source      = "./secure-artifact-storage"
  bucket_name = "example-team-artifacts-unique"
}

resource "aws_iam_role_policy" "read_releases" {
  name   = "read-release-artifacts"
  role   = "existing-build-role"
  policy = module.artifacts.artifact_reader_policy
}
```

This example illustrates a real deployment configuration. It is outside the mocked test suite. The policy allows a known key such as `releases/v1.0/app.zip` to be read. It grants no list, upload, or role assumption permissions. Other identity and resource policies can grant access. Boundaries, session and organization policies, and explicit denies can restrict it. Review the trust policy and effective permissions before deployment. See [IAM policy evaluation](https://docs.aws.amazon.com/IAM/latest/UserGuide/reference_policies_evaluation-logic.html).
