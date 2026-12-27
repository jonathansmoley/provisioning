# Observability pattern

**Scope:** homelab #33, ADR 0003 #19 (loopback-only, rootless `podman_svc`
quadlets; no Docker/k3s; Ollama budgeted `MemoryHigh=10G` / `MemoryMax=12G`).

The stack is **operator-only and loopback-only**. It has no Caddy route, no
Cloudflare Tunnel ingress, no NetBird listener, and no firewall changes.

## Components

| Component | Deployment | Loopback endpoint | Budget |
| --- | --- | --- | --- |
| `prometheus-node-exporter` (Debian 1.9.0) | host package, `/etc/default/prometheus-node-exporter` | `127.0.0.1:9100` | ~13 MiB |
| `homelab-cgroup-metrics.timer` | host Python stdlib script every 30 s → node_exporter textfile dir | none | ~5 MiB |
| Prometheus `v3.17.0` (digest-pinned) | `podman_svc` quadlet `prometheus.container` | `127.0.0.1:9090` | `MemoryHigh=512M`, `MemoryMax=1G`, 7-day TSDB |
| Loki `3.6.24` (digest-pinned) | `podman_svc` quadlet `loki.container` | `127.0.0.1:3100` | `MemoryHigh=512M`, `MemoryMax=1G`, 168 h filesystem retention |
| Grafana `13.4.1` (digest-pinned) | `podman_svc` quadlet `grafana.container` | `127.0.0.1:3000` | `MemoryHigh=256M`, `MemoryMax=512M` |
| Grafana Alloy `v1.23.0` (digest-pinned) | `podman_svc` quadlet `alloy.container` | none (ships logs to Loki) | `MemoryHigh=128M`, `MemoryMax=256M` |

## Networking (why `10.0.2.2` appears in configs)

Rootless Podman's `slirp4netns:allow_host_loopback=true` maps the host's
`127.0.0.1` to container-reachable `10.0.2.2`. Published ports stay bound to
`127.0.0.1` on the host; each container gets its own slirp netns, so no bridge
network or cross-container DNS is needed. Prometheus scrapes node_exporter at
`10.0.2.2:9100`, Loki at `10.0.2.2:3100`, and itself at `127.0.0.1:9090`;
Grafana reaches datasources at `10.0.2.2:9090` / `10.0.2.2:3100`; Alloy pushes
to `10.0.2.2:3100/loki/api/v1/push`. No container sees a LAN or public address.

## Per-service memory contention

Debian's `prometheus-node-exporter` build does not include the cgroup v2
per-cgroup collector (`--collector.cgroup` is absent; `--collector.cgroups` only
counts subsystems). `homelab-cgroup-metrics.py` reads `memory.current` and
`memory.max` from `/sys/fs/cgroup/{system,user}.slice`, emits
`homelab_cgroup_memory_current_bytes{cgroup="..."}` and
`homelab_cgroup_memory_max_bytes{cgroup="..."}` to
`/var/lib/prometheus/node-exporter/homelab_cgroups.prom`, and lets the standard
textfile collector expose them on `:9100/metrics`. The provisioned dashboard
`Homelab / Memory Contention` graphs host memory, top cgroups, and Ollama usage
against its `12G` `memory.max`.

## Log sources and ACLs

Alloy ships `/var/log/caddy/access.log` and `/var/log/journal` (journald) using
`GroupAdd=keep-groups`. Because the long-lived `podman_svc` user manager does
not inherit newly added supplementary groups on `daemon-reexec`, the role also
grants `podman_svc` read ACLs on those paths (with default ACLs for rotation).
This avoids restarting the user manager, which would seal OpenBao and require
the 3-share unseal (RB-010).

## Grafana admin credential

The role never generates, prints, or commits a Grafana password. Before
`observability_start_service: true`, the operator stages a password at
`/home/podman_svc/observability/grafana/admin-password` (mapped UID `231543`,
`0600`). Grafana reads it via `GF_SECURITY_ADMIN_PASSWORD__FILE` from a
read-only bind mount; anonymous access is disabled. Store the value in 1Password
+ second offline custody; rotation is replacing that file and restarting
`grafana.service`.

## Operator access (no public route)

```bash
# On the host:
curl -s http://127.0.0.1:3000/api/health
curl -s http://127.0.0.1:9090/api/v1/targets
curl -s http://127.0.0.1:3100/loki/api/v1/labels

# From an operator workstation over NetBird SSH:
ssh -N -L 3000:127.0.0.1:3000 <host>
# then open http://127.0.0.1:3000 in a local browser
```

Prometheus TSDB and Loki chunks are ephemeral (7 days / 168 h) and **excluded**
from B1/B2 backups; no secrets are shipped to Loki. Logs may contain sensitive
operational detail, so Grafana access stays loopback + SSH port-forward only.

## Enable / verify

```bash
# In gitignored ansible/group_vars/homelab.yml:
# observability_enabled: true
# observability_start_service: true
cd ansible
ansible-playbook site.yml --check --diff --tags observability
ansible-playbook site.yml --tags observability
ansible-playbook site.yml --tags observability   # must report changed=0
```
