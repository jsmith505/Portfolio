# Secure artifact storage

A Terraform module for private AWS S3 build artifacts. It makes bucket settings explicit and publishes the narrowly scoped policy an existing workload could use to read a known release key.

## Verify locally

Use Terraform 1.7 or newer. The registry download is required once. The commands use mocked provider operations and require zero AWS credentials or cloud resources.

```sh
terraform init -backend=false
terraform fmt -check -recursive
terraform validate
terraform test
```

Terraform checks the planned bucket controls and evaluates the policy documents during a simulated apply. The tests cover all four public access blocks, bucket ownership, versioning, encryption, TLS enforcement, and reader policy scope.

## Design

The bucket disables ACL-based ownership, blocks public access, enables versioning and uses default SSE-S3 encryption. The bucket policy denies requests made without TLS. The module exposes an IAM identity policy that grants only GetObject under releases/. A deployment owner would manage the workload trust policy and attach the reader policy to the intended role.

SSE-S3 keeps the module small and avoids management of a separate key policy. A workload with customer-managed encryption requirements would need a KMS key, a key policy, and scoped permissions. Versioning provides a path to inspect and restore earlier versions. A deployment owner should rehearse that process and set retention to manage storage cost. Ordinary Terraform deletion refuses to empty a populated bucket automatically.

## Known limitations

The tests evaluate intended configuration. AWS integration, actual IAM enforcement, uploads, event logging and restoration are outside the test coverage. A deployment should decide on CloudTrail S3 data events, endpoint policies, account-level guardrails, retention and durable Terraform state. The module does not include a deployment workflow.

[Provider mocking](https://developer.hashicorp.com/terraform/language/tests/mocking) · [AWS Security Reference Architecture](https://docs.aws.amazon.com/prescriptive-guidance/latest/security-reference-architecture/)

The bucket policy assumes direct workload access. If AWS services must deliver data into the bucket, review the service-specific policy and network condition context before enabling those integrations.
