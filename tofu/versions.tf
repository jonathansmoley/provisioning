# Public-safe skeleton (ADR 0003 #24, provisioning #13).
# No providers or resources are declared yet. Infrastructure resources
# (shared Podman networks/volumes/containers, Postgres DBs/roles/grants,
# OpenBao mounts/policies/auth/PKI, Cloudflare DNS where needed) will be
# introduced incrementally through reviewed PRs.

terraform {
  required_version = ">= 1.9.0"
}
