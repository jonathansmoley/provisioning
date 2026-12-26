# Dispatchable IaC (spike)

Goal: manage this homelab from anywhere on the NetBird network by triggering
Ansible (and later OpenTofu) via GitHub Actions, using a self-hosted runner on
`benedict` (the control node). This is a convenience/audit layer — **not** the
only path.

## Operating model

- **Primary (safe default):** PR -> review -> merge. Lint/syntax on GitHub-hosted
  runners. Apply is explicit.
- **Convenience:** `workflow_dispatch` (or `gh workflow run`) runs Ansible on a
  self-hosted runner on benedict. Inputs select `check|diff|apply`, `limit`,
  `tags`.
- **Break-glass / fallback (always supported):** clone/pull repo on a trusted
  NetBird-connected machine with operator vars and run `ansible-playbook`
  locally. Required when GitHub/runner is unavailable.

`check`/`diff` are non-mutating (`--check --diff`). `apply` mutates and requires
an explicit confirmation input and a trusted ref (default branch).

## Public-repo + self-hosted runner hardening (required)

This repo is public. A self-hosted runner executes code on benedict, so:

- **Never** run self-hosted jobs on `pull_request` / `pull_request_target` or any
  untrusted/forked ref. Lint/syntax stays on `ubuntu-latest`.
- Dispatch workflows: `workflow_dispatch` only, default branch (or an explicit
  trusted ref), `concurrency` group with `cancel-in-progress: false` (no parallel
  applies).
- Runner: dedicated low-privilege user, labels (`self-hosted`,`linux`,`x64`,
  `homelab`,`benedict`), used only by this repo. Prefer ephemeral jobs; keep the
  runner patched. Do not expose it to forks.
- GitHub Actions settings: restrict/approve fork workflows; minimum permissions;
  pin actions by full SHA (the workflow here is a skeleton — pin before enabling).
- No secrets in logs. Render operator config from GitHub secrets/vars into
  `$RUNNER_TEMP` (0600) and delete after use. Never print values.

## Secrets / operator state

Real inventory/vars/credentials are never committed (see README). For dispatch:

- Secrets: `ANSIBLE_HOST`, `ANSIBLE_USER`, `CADDY_INTERNAL_BIND_ADDRESSES`,
  `CLOUDFLARE_*` (and later tunnel/age secrets as needed).
- Vars: `CADDY_PUBLIC_*`, `PORTFOLIO_*`.
- Tunnel credentials JSON / age keys stay root-only on benedict (or SOPS-rendered)
  — never stored in the repo; the cloudflared role asserts presence.

The dispatch workflow renders `inventory/hosts.yml` + `group_vars/homelab.yml`
from secrets/vars at runtime. Keep the set minimal; add secrets as roles need
them. Only `caddy` (public site + the single `ollama.internal` NetBird site) and
`portfolio` are enabled by dispatch; `network_guard` (RB-008 dead-man helper),
`runtime_substrate`, `openbao`, and `cloudflared` are local/console-only and
remain disabled in dispatch. `CADDY_INTERNAL_BIND_ADDRESSES` must match the live
NetBird-only bind address; changes to network listeners/firewall rules are local
only (RB-008), never dispatched.

Reconciled 2026-12-26: removed stale `openbao.internal` and `adguard.internal`
internal sites and the extra internal bind addresses from the runner's rendered
vars so dispatch matches the live Caddyfile.

## Runner registration (benedict)

Register a repo-scoped runner (Settings -> Actions -> Runners) as a systemd
service under a dedicated user, with the labels above. Confirm it is reachable
only over NetBird and that only collaborators can dispatch workflows.

## Local break-glass (canonical)

```bash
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

## Future

Same pattern for OpenTofu (`plan` default, explicit `apply`) once introduced.
Other IaC tools can be added as separate dispatch workflows. Keep mutation gated.
