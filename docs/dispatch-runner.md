# Dispatchable IaC (gated)

Goal: manage this homelab from anywhere on the NetBird network by triggering
Ansible and OpenTofu via GitHub Actions, using a self-hosted runner on
`benedict` (the control node). This is a convenience/audit layer — **not** the
only path.

## Toolchain split (ADR 0003 #24)

| Directory | Owns | Entry point |
|-----------|------|-------------|
| `ansible/` | Host OS/baseline convergence (packages, units, config) | `ansible/site.yml` |
| `tofu/` | Infrastructure resources (shared Podman networks/volumes/containers, Postgres DBs/roles/grants, OpenBao mounts/policies/auth/PKI, Cloudflare DNS where needed) | `tofu/*.tf` |

Separate workflows enforce a single gated contract per toolchain:

- `Ansible lint` / `OpenTofu validate` — GitHub-hosted, PR + push.
- `Ansible (dispatch)` — `workflow_dispatch` only, `check` (default), `diff`, `apply`, `confirm_apply=APPLY`.
- `OpenTofu (dispatch)` — `workflow_dispatch` only, `plan` (default), `apply`, `confirm_apply=APPLY`.

## Operating model

- **Primary (safe default):** PR -> review -> squash merge. Lint/validate on
  GitHub-hosted runners. Apply is explicit.
- **Convenience:** `workflow_dispatch` (or `gh workflow run`) on the self-hosted
  runner on benedict.
- **Break-glass / fallback (always supported):** clone/pull repo on a trusted
  NetBird-connected machine with operator vars and the state encryption
  passphrase; run `ansible-playbook` or `tofu` locally. Required when
  GitHub/runner is unavailable.

`check`/`diff` (Ansible) and `plan` (OpenTofu) are non-mutating. `apply` mutates
and requires `confirm_apply=APPLY` on `refs/heads/main`.

## Public-repo + self-hosted runner hardening (required)

- **Never** run self-hosted jobs on `pull_request` / `pull_request_target` or any
  untrusted/forked ref. Lint/validate stays on `ubuntu-latest`.
- Dispatch workflows: `workflow_dispatch` only, main only, `concurrency` group
  with `cancel-in-progress: false` (no parallel applies).
- Runner: dedicated low-privilege user, labels (`self-hosted`,`linux`,`x64`,
  `homelab`,`benedict`), used only by this repo. Do not expose it to forks.
- Actions pinned by full commit SHA; minimum permissions (`contents: read`).
- No secrets in logs. `::add-mask::` is used for the OpenTofu state passphrase;
  Ansible operator config is rendered at runtime from GitHub secrets/vars.

## Secrets / operator state

Real inventory/vars/credentials/state are never committed (see README).

- Ansible secrets: `ANSIBLE_HOST`, `ANSIBLE_USER`,
  `CADDY_INTERNAL_BIND_ADDRESSES`.
- Ansible vars: `CADDY_PUBLIC_*`, `PORTFOLIO_*`.
- OpenTofu secret: `TOFU_STATE_PASSPHRASE` (operator-chosen long passphrase,
  stored only in 1Password + GitHub secrets; derives the local PBKDF2/AES-GCM
  state encryption key). If unset, OpenTofu dispatch fails closed.
- Tunnel credentials JSON / age keys stay root-only on benedict (or
  SOPS-rendered) — never stored in the repo; the cloudflared role asserts presence.

The Ansible dispatch workflow renders `ansible/inventory/hosts.yml` +
`ansible/group_vars/homelab.yml` from secrets/vars at runtime. Keep the set
minimal. Only `caddy` (public site + the single `ollama.internal` NetBird site)
and `portfolio` are enabled by dispatch; `network_guard` (RB-008 dead-man
helper), `runtime_substrate`, `openbao`, and `cloudflared` are local/console-only
and remain disabled in dispatch. `CADDY_INTERNAL_BIND_ADDRESSES` must match the
live NetBird-only bind address; changes to network listeners/firewall rules are
local only (RB-008), never dispatched.

Reconciled 2026-12-26: removed stale `openbao.internal` and `adguard.internal`
internal sites and the extra internal bind addresses from the runner's rendered
vars so dispatch matches the live Caddyfile.

## Local break-glass (canonical)

Ansible (from `ansible/`):

```bash
cd ansible
cp inventory/hosts.example.yml inventory/hosts.yml
cp group_vars/homelab.example.yml group_vars/homelab.yml
# fill real values (gitignored)
python3 -m venv .venv && . .venv/bin/activate
pip install ansible-core ansible-lint
ansible-playbook --syntax-check site.yml
ansible-playbook --check --diff site.yml
ansible-playbook --diff site.yml          # apply (reviewed change only)
ansible-playbook site.yml                  # idempotence: 2nd run changed=0
```

OpenTofu (from `tofu/`, with operator passphrase in `TF_ENCRYPTION`, see
[docs/tofu-pattern.md](tofu-pattern.md)):

```bash
cd tofu
tofu fmt -check -diff
tofu init -backend=false
tofu validate
tofu plan
tofu apply                                # explicit, reviewed change only
```

## Future

Add infrastructure resources incrementally via reviewed PRs, keeping state
encrypted locally and `plan` as the default dispatch mode. Network/firewall
changes remain local/console only (RB-008).
