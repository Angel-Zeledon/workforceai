# `infra/terraform/aws`

The AWS modules live in `../modules/`:

- `../modules/aws-eks` - production on EKS (managed database, cache and storage).
- `../modules/single-vm/aws` - one EC2 server with Docker Compose.

See `../README.md` to choose between them and `../examples/` for complete calls.
