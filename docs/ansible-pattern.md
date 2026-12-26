# Ansible pattern (minimum viable)

Status: accepted baseline for provisioning (homelab #5, ADR 0003 #24). Scope:
host OS/baseline convergence on one Debian homelab host, one operator. Ansible
is used because config must be reviewable, idempotent, and repeatable. No AWX,
no role-per-package. Infrastructure resources live separately in `tofu/`
([docs/tofu-pattern.md](tofu-pattern.md)); network/firewall changes stay
local/console only (RB-008).

## Structure

```text
ansible/
  ansible.cfg
  .ansible-lint
  requirements.yml
  inventory/hosts.example.yml      # real hosts.yml is gitignored (operator state)
  group_vars/homelab.example.yml   # real homelab.yml is gitignored (operator state)
  site.yml                         # composes host roles (the convergence entrypoint)
  roles/<capability>/              # capability roles (caddy, portfolio, cloudflared)
    defaults/main.yml              # safe defaults; no secrets
    tasks/main.yml
    handlers/main.yml
    templates/
    meta/main.yml
tofu/                              # infrastructure resources (separate toolchain)
.github/workflows/
  ansible-lint.yml                 # GitHub-hosted lint/syntax (always on PR/push)
  ansible-dispatch.yml             # dispatch-only, self-hosted runner (gated)
  tofu-validate.yml                # GitHub-hosted OpenTofu validate
  tofu-dispatch.yml                # dispatch-only, OpenTofu plan by default
docs/
```

- `roles/` are **capabilities/services**, not one role per package.
- `site.yml` is the only convergence playbook; it lists roles in apply order.
- Real inventory/vars/credentials are operator state (gitignored or CI
  secrets/vars rendered at runtime). Example files are committed.
- Dispatch workflow is a convenience trigger; local CLI is the break-glass path.

## Role conventions

- **Idempotent**: tasks declare desired state; safe to run repeatedly.
- **Defaults are safe/public**: no secrets/real IDs in `defaults/` or templates.
- **Required operator state is asserted** (fail with a clear message) before
  mutation; secrets are never written by roles unless explicitly designed for it.
- **Handlers** for restarts/reloads; validate config before reload where possible
  (e.g. `caddy validate`).
- **Check mode**: guard tasks that cannot run in check mode (`when: not ansible_check_mode`).
- **Enable/disable**: roles that depend on operator-staged secrets/state expose
  an explicit `*_enabled: false` default and `meta: end_host` when disabled, so
  the default apply is safe.
- **No generic reset**: Ansible converges; it does not "reset the host".

## Declared absence

"Remove/reset" is modeled as **explicit declared absence**, never by deleting a
role from `site.yml` and hoping state disappears.

Pattern (apply when we need it):
- A role/feature supports `state: present|absent` (or a narrow `*_remove: true`
  flag) with tasks that stop/disable the service, remove managed files/units,
  and leave unrelated data alone unless explicitly requested.
- Absence is listed in vars (example: `caddy_internal_sites_absent`,
  `packages_absent`, `systemd_units_absent`) and handled by explicit tasks.
- Destructive data removal requires a separate, named confirmation var
  (e.g. `portfolio_purge_data: true`) and is never the default.

Examples to declare over time: Proxmox residue, Tailscale, unused units, dead
bridges, retired site blocks.

## Change contract (check -> diff -> apply -> verify)

Every change follows this sequence (local or dispatch):

1. **Lint/syntax** (CI / local): `ansible-lint` and `ansible-playbook --syntax-check site.yml`.
2. **Check/diff (no mutation):** `ansible-playbook --check --diff site.yml`.
3. **Review + merge** (PR+squash, rebase when behind; no direct-to-main).
4. **Apply** (explicit): `ansible-playbook --diff site.yml` (or dispatch `mode=apply` with `confirm_apply=APPLY`).
5. **Idempotence:** run apply/check again; **second run = 0 changed** (or only
   documented, understood exceptions).
6. **Service verification:** confirm affected units healthy and endpoints behave.

Local (break-glass) commands:

```bash
cd ansible
python3 -m venv .venv && . .venv/bin/activate
pip install ansible-core ansible-lint
ansible-galaxy collection install -r requirements.yml
ansible-lint
ansible-playbook --syntax-check site.yml
ansible-playbook --check --diff -i inventory/hosts.yml site.yml
ansible-playbook --diff -i inventory/hosts.yml site.yml      # explicit apply
ansible-playbook --diff -i inventory/hosts.yml site.yml      # idempotence: changed=0
```

Dispatch (convenience, benedict runner): GitHub Actions `Ansible (dispatch)`
workflow, `workflow_dispatch` only, `mode=check|diff|apply`, main-only,
`confirm_apply=APPLY` required for apply. See `docs/dispatch-runner.md`.

## Idempotence & fresh-host parity (smoke-test plan)

- **Idempotence (required for changes):** after an apply, a second
  `ansible-playbook --diff site.yml` reports `changed=0` (and no failed tasks).
  If not zero, either fix the role or document the justified exception.
- **Fresh-host parity (periodic / before major change):** boot a disposable
  Debian VM/container, provide test operator vars (no real secrets), run
  `ansible-playbook --check --diff` then apply twice; confirm convergence and
  `changed=0` on the second apply. This validates the skeleton without touching
  benedict. (Automate later when a runner/image exists; for now a documented
  manual smoke test.)
- **Destructive/absence changes:** run in check/diff first, take a backup/snapshot
  as appropriate, apply with an explicit limit/tag, verify, then idempotence run.

## Boundaries / non-goals (for now)

- No AWX/controller; no CI auto-apply on push/PR.
- No Docker/k3s; rootless Podman under `podman_svc` is the container substrate
  (ADR 0003 #18). Infrastructure resources are declared in `tofu/`, not here.
- No multi-host/granular ad-hoc "run this script on fleet" refactor yet; keep
  `site.yml` convergence simple. Revisit when there is a real second host.
