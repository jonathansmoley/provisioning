# Provisioning

Ansible (host OS/baseline) and OpenTofu (infrastructure resources) for the
single Debian homelab host. This repository is **public-safe**: it contains
roles/playbooks, Terraform skeleton, and example config only. Real operator
state (inventory, host addresses, internal bind IPs, domains, credentials,
encrypted state) lives in local gitignored files or CI secrets — never committed.

## Layout

```text
ansible/                       # host OS/baseline convergence
  ansible.cfg, .ansible-lint, requirements.yml, site.yml
  inventory/hosts.example.yml    # copy to hosts.yml (gitignored)
  group_vars/homelab.example.yml # copy to homelab.yml (gitignored)
  roles/caddy/             # public loopback site plus existing internal sites
  roles/portfolio/         # Node SSR service, deploy timer, memory limit, sandboxing
  roles/cloudflared/       # tunnel client (config/unit); credentials staged out-of-band
  roles/network_guard/     # RB-008 dead-man helper units (no package version pinning)
  roles/runtime_substrate/ # podman_svc account, rootless Podman, Ollama cgroup limits
  roles/openbao/           # rootless OpenBao quadlet (config only; secrets out-of-band)
tofu/                          # infrastructure resources (ADR 0003 #24)
  versions.tf, encryption.tf, variables.tf, main.tf
  terraform.tfvars.example   # copy to terraform.tfvars (gitignored)
docs/                          # operating patterns and dispatch model
.github/workflows/             # lint/validate + gated dispatch (no auto-apply)
```

- `ansible/site.yml` composes the OS/baseline roles.
- `tofu/*.tf` declares infrastructure resources (empty public-safe skeleton for
  now; encrypted local state enforced by `encryption.tf`).
- Two separate gated dispatch workflows: `plan`/`check` by default, explicit
  `confirm_apply=APPLY` for apply. Dispatch is a convenience on the self-hosted
  runner; the local CLI is the break-glass fallback.

- `ansible/inventory/` holds the real host and connection details (gitignored).
- `ansible/group_vars/` holds operator state and service inputs (gitignored).
- `ansible/roles/` holds reusable implementation, not one role per package.
- No AWX, no CI peer on the overlay, and no auto-apply on push/PR.

## Caddy

The `caddy` role captures the existing internal sites and adds the public site
on `127.0.0.1:8080`. The internal sites keep their overlay bindings and internal
CA. The public listener is plain HTTP on loopback and is reachable only through
the Cloudflare Tunnel.

The role validates the rendered Caddyfile before replacing the live config, then
reloads Caddy through a handler. It does not touch Cloudflare DNS or the Worker.
The apex cutover belongs to homelab RB-006 after verification/rollback rehearsal.

## Portfolio

The `portfolio` role installs the Node SSR service: a dedicated `portfolio` user,
`/srv/portfolio/{releases,current,shared}`, and a hardened `portfolio.service`
bound to `127.0.0.1:4321`. The unit starts only when a release exists at
`/srv/portfolio/current`, so it stays inactive instead of restart-looping before
the first deploy.

Memory is capped from measurement, not guesswork. On the host, idle was ~63 MB
and a 5000-request burst at concurrency 20 peaked at ~92 MB with a cgroup limit.
Without a limit the same burst grew past 300 MB and never released it. The unit
sets `MemoryHigh=192M`, `MemoryMax=256M`, and a matching V8 old-space cap.

This role also installs the pull-based deploy: `portfolio-deploy` plus a
`portfolio-deploy.timer` with `Persistent=true` that checks every five minutes.
The host pulls a self-contained tarball from a public GitHub release, so no
GitHub credential lives on the host.

The deploy flow is:

1. Resolve the newest semver release tag from GitHub `releases/latest` (no JSON
   API, no `jq`, no host credential). Releases are `vX.Y.Z` tags whose version
   matches `portfolio/package.json`.
2. Download `portfolio-vX.Y.Z.tar.gz` and its `.sha256`, then verify the checksum.
3. Unpack to `releases/<version>` and confirm `dist/server/entry.mjs` exists.
4. Atomically swap `current`, restart `portfolio`, and poll the loopback health
   URL for up to `portfolio_health_timeout` seconds.
5. On failure, restore the previous `current` and restart; the failed release is
   removed. On success, prune old releases down to `portfolio_keep_releases`.

Manual deploy and pinned rollback use the same script:

```bash
sudo portfolio-deploy                        # newest semver release
sudo portfolio-deploy --tag v0.1.0           # a specific version
sudo systemctl start portfolio-deploy.service
journalctl -u portfolio-deploy.service -u portfolio -f
```

To seed a release by hand outside the timer (for example before CI publishes
its first artifact):

```bash
stamp=$(date +%Y%m%d%H%M%S)
sudo -u portfolio mkdir -p /srv/portfolio/releases/$stamp
sudo rsync -a --exclude .git --exclude .astro ./ /srv/portfolio/releases/$stamp/
sudo chown -R portfolio:portfolio /srv/portfolio/releases/$stamp
sudo ln -sfn /srv/portfolio/releases/$stamp /srv/portfolio/current
sudo systemctl restart portfolio
```

The release must contain `dist/server/entry.mjs` and its runtime dependencies.

## Network guard

The `network_guard` role installs the RB-008 dead-man helper, its templated
oneshot/timer units, and the root-only state directory. It is disabled by
default; enable it in gitignored local vars after reviewing homelab RB-008.
Network changes stay local/console and are never dispatched from CI.

NetBird version pinning is **not** managed here. Package updates follow normal
OS policy (manual or unattended-upgrades as chosen). The role removes the
obsolete apt pin file and unholds `netbird`/`netbird-ui` so a prior pin does not
silently block updates; emergency pinning is a manual, documented break-glass
action, not a default.

## Runtime substrate

The `runtime_substrate` role creates a dedicated `podman_svc` system account
(not `jsmoley`) with subordinate UID/GID ranges, enables `loginctl linger` so
its systemd user manager is available system-wide without a login session,
installs rootless Podman, and creates its quadlet directory. It is disabled by
default; verify the subuid/subgid range is free before enabling in gitignored
local vars (homelab ADR 0003 #18, provisioning #14).

The role also sets Ollama's cgroup limits to `MemoryHigh=10G` and
`MemoryMax=12G` (from `10G` / `infinity`), so Ollama throttles before hard-stop
while sharing the host with container services. Applying this restarts Ollama
and briefly drops loaded models.

Rootless UID mapping matters for host-mounted container data: a directory
mounted into a container running as mapped root must be owned by the first
subordinate UID (`runtime_substrate_podman_svc_subuid_range` start) on the host, not by the
`podman_svc` login UID. Per-service roles/quadlets own their volume paths.

## OpenBao

The `openbao` role renders a rootless Podman quadlet for OpenBao
(`127.0.0.1:8200` only, PebbleDB, TLS listener) under `podman_svc`. It is
disabled by default (`openbao_enabled: false`, `openbao_start_service: false`).
The role creates data/config/tls dirs with correct rootless-mapped ownership and
renders config/quadlet, but **does not generate or store secrets**. Before
`openbao_start_service: true`, the operator must stage an internal-CA leaf
cert/key (SANs `127.0.0.1,localhost`) out-of-band; init/unseal/root-token
bootstrap are manual per homelab RB-010/ADR-0004.

## Pattern / operating model

See [docs/ansible-pattern.md](docs/ansible-pattern.md) for the minimum-viable
Ansible pattern (structure, declared absence, idempotence/smoke-test plan, and
the check/diff/apply/break-glass contract), [docs/tofu-pattern.md](docs/tofu-pattern.md)
for the OpenTofu layout and local encrypted state, and
[docs/dispatch-runner.md](docs/dispatch-runner.md) for the gated dispatch model.

## Usage (Ansible)

Copy the examples to local (gitignored) operator state and fill in real values:

```bash
cd ansible
cp inventory/hosts.example.yml inventory/hosts.yml
cp group_vars/homelab.example.yml group_vars/homelab.yml
# edit both files with your real host/user/addresses/domain
```

Create a local control environment:

```bash
python3 -m venv .venv
. .venv/bin/activate
pip install ansible-core ansible-lint
ansible-galaxy collection install -r requirements.yml
```

Check syntax and behavior before changing the host:

```bash
ansible-playbook --syntax-check site.yml
ansible-playbook --check --diff site.yml
```

Apply only after the pull request is reviewed and merged:

```bash
ansible-playbook --diff site.yml
```

## Usage (OpenTofu)

```bash
cd tofu
# set TF_ENCRYPTION per docs/tofu-pattern.md (passphrase never in git)
tofu fmt -check -diff
tofu init -backend=false
tofu validate
tofu plan
tofu apply                # explicit, reviewed change only
```

## Idempotence

The acceptance check is a second convergence with zero changes:

```bash
cd ansible
ansible-playbook site.yml
ansible-playbook site.yml
```

The second run must report `changed=0`. A fresh-host parity check belongs in a
disposable Debian 13 VM or container; it is not faked on the live host. OpenTofu
uses a second `tofu plan` reporting `No changes`.

## Declared absence

Ansible converges; it does not reset. The repository never gets a generic
"reset host" playbook.

When a resource must be absent, declare it explicitly with `state: absent` in
the play or role that owns it, with a comment naming the reason. Examples:
abandoned Proxmox units, the disabled Tailscale install, dead bridges, and
unused listeners. Absence is reviewed like any other change; it is never implied
by omission from the inventory.

## Cloudflared

The `cloudflared` role manages the tunnel client (package, `/etc/cloudflared/config.yml`,
systemd unit) but **never writes tunnel credentials**. It is disabled by default
(`cloudflared_enabled: false`) because it requires operator state:

- `cloudflared_tunnel_id` and `cloudflared_credentials_file` (set in gitignored
  vars / rendered secrets).
- The credentials JSON staged root-only on the host (or rendered via SOPS) at
  `cloudflared_credentials_file`. The role asserts it exists and enforces `0600`.

Ingress is rendered from vars and must contain only public hostnames (no
`*.internal`, no admin paths). Metrics bind loopback only.

## Observability

The `observability` role deploys a loopback-only Prometheus, Grafana, Loki,
Alloy, and `node_exporter` stack under `podman_svc` (homelab #33). It is
disabled by default; see [docs/observability-pattern.md](docs/observability-pattern.md)
for the `10.0.2.2` host-loopback mapping, cgroup memory textfile exporter,
ACLs for journald/Caddy logs, Grafana password staging, and operator-only SSH
port-forward access. No public, overlay, or LAN listener is opened.

## Secrets

SOPS/age is the target. Until the first secret exists, keep secret placeholders
out of Git and use a root-only file on the host only as a staging step. Never
commit a tunnel credential, API token, private key, or decrypted variable file.

For GitHub Actions or other automation, store real values as GitHub
secrets/variables (e.g. `ANSIBLE_HOST`, `ANSIBLE_USER`, `CADDY_PUBLIC_DOMAIN`,
internal bind addresses, `TOFU_STATE_PASSPHRASE`) and render
`ansible/inventory/hosts.yml` + `ansible/group_vars/homelab.yml` or
`TF_ENCRYPTION` at runtime — do not commit them. This repo ships only
`*.example.yml`.
