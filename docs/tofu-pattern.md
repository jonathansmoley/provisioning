# OpenTofu pattern (infrastructure resources)

Status: accepted baseline for provisioning (ADR 0003 #24, provisioning #13).
Scope: infrastructure resources owned separately from host OS convergence, on
the same single Debian homelab host. `ansible/` owns OS/baseline; `tofu/` owns
resources such as shared Podman networks/volumes/containers, Postgres
databases/roles/grants, OpenBao mounts/policies/auth/PKI, and Cloudflare DNS
where needed.

## Structure

```text
tofu/
  versions.tf                 # OpenTofu >= 1.9.0
  encryption.tf               # enforced = true for state and plan
  variables.tf                # public-safe variables
  main.tf                     # resources (empty skeleton until reviewed PRs)
  terraform.tfvars.example    # public-safe example
  .gitignore                  # excludes local state, plans, tfvars
.github/workflows/
  tofu-validate.yml           # GitHub-hosted fmt/init/validate/plan
  tofu-dispatch.yml           # dispatch-only, self-hosted runner, plan by default
```

## Local encrypted state (no state in git)

OpenTofu's native state/plan encryption is mandatory and enforced by
`encryption.tf` (`enforced = true` fails closed if `TF_ENCRYPTION` is missing).
The passphrase and key/method blocks are **never committed**; supply them at
runtime via `TF_ENCRYPTION`.

Operator setup (run in your own terminal; do not paste the passphrase into
chat/logs):

```bash
cd tofu
export TF_ENCRYPTION="$(cat <<'EOF'
key_provider "pbkdf2" "local" {
  passphrase = "<YOUR-LONG-UNIQUE-PASSPHRASE-16+CHARS>"
}
method "aes_gcm" "local" {
  keys = key_provider.pbkdf2.local
}
state {
  method = method.aes_gcm.local
}
plan {
  method = method.aes_gcm.local
}
EOF
)"
unset TF_ENCRYPTION  # when finished
```

Keep the passphrase in 1Password and (for dispatch) in the GitHub secret
`TOFU_STATE_PASSPHRASE`. Since the state file is encrypted at rest but still
single-point, back up both the encrypted `terraform.tfstate` and the passphrase
separately; losing either makes the state unrecoverable. Do not rename the key
provider or method once state exists (OpenTofu stores their names in the
encrypted metadata); use `fallback {}` for rollover. Remote/KMS-backed state
(e.g. OpenBao Transit key provider) is a later improvement.

## Change contract (fmt -> validate -> plan -> review -> apply -> verify)

1. `tofu fmt -check -diff`, `tofu init -backend=false`, `tofu validate`.
2. `tofu plan` (review resource actions; no secret values printed).
3. PR -> review -> squash merge (rebase when behind main; no direct-to-main).
4. Explicit `tofu apply` (or dispatch `mode=apply` with `confirm_apply=APPLY`).
5. Re-run `tofu plan`: **No changes**.
6. Verify affected service health and update the relevant runbook/docs in the
   same PR (ADR 0003 #27).

Dispatch (`OpenTofu (dispatch)` on the benedict runner) defaults to `plan` and
requires `confirm_apply=APPLY` for `apply`. Local CLI is always the break-glass
fallback. Network/firewall changes stay local/console only (RB-008, ADR 0003
#26) and are never dispatched.

## Public-safety rules

- Real host addresses, domains, tunnel IDs, credentials, tokens, and state files
  stay in gitignored local files or GitHub secrets/vars; `terraform.tfvars.example`
  contains public-safe placeholders only.
- CI `tofu-validate.yml` uses a dummy, public CI-only `TF_ENCRYPTION` passphrase
  and never writes state or plans.
- No generic "destroy/rebuild" workflow. Destructive changes require explicit
  reviewed resource actions in a PR.
