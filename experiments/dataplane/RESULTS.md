# Dataplane experiment: what eBPF does on an intra-Node Pod-to-Pod hop, and what it costs

Run date: 2026-12-10 (all times in this document are UTC).

## 1. Intent

The published session description says that eBPF programs intercept inter-agent traffic
without sidecars, "using socket map bypassing to eliminate TCP latency on intra-node hops",
and calls this a "kernel-level eBPF fast-path". This experiment checks that sentence with
measurements. It
answers three questions for one hop, a client Pod calling a server Pod on the same Node
through a Kubernetes `ClusterIP` Service:

1. Which eBPF feature is really on the path in each dataplane? (Proven from the kernel and
   the agent, not from the Helm values.)
2. What latency and throughput does each dataplane give for that hop?
3. Does a socket-map bypass (a `sockops` program plus an `sk_msg` redirect) exist as a
   usable open-source tool, does it engage, and what does it change?

## 2. Scope and disclaimer

- One workstation (Linux 7.1.6, x86_64, 16 CPUs), single-Node `kind` clusters (kind
  v0.33.0, Node image `kindest/node:v1.37.0`). Not a production cluster, no real network
  card on the path, no cross-Node traffic.
- The workstation was busy with unrelated work during every run (1-minute load average
  between 9.6 and 36.8 while the main run was measured, median about 17; see
  `results/raw/run-20261210/sequence.log`). The run-to-run spread in the tables is
  therefore large and is shown with every number. Small differences (a few percent) are
  not meaningful here.
- The baseline and Cilium are two different Container Network Interface (CNI) plugins.
  A difference between them is a difference between two whole dataplanes, not the effect
  of one feature.
- Everything stated as a result below was observed in output that is kept under
  `results/`, with three exceptions that were observed during setup and whose output was
  not kept; each is marked "(setup observation, output not kept)". Statements that are
  explanations rather than observations are marked as such.
- The socket-map agent of section 8 is the authors' open-source agent, a Data Leak
  Prevention (DLP) guard from the `ebpf-driven-dlp` project. It is not a Cloud Native
  Computing Foundation (CNCF) project and not part of Cilium.

## 3. Background: three different things that are easily mixed together

| Term | What it does | Where it acts |
|---|---|---|
| Socket-level load balancing ("socketLB", part of Cilium's kube-proxy replacement) | Rewrites the destination of a connection from the Service address to a backend Pod address | Once per connection, inside the `connect()` system call (cgroup `connect4` hook). Packets are still built and delivered by the normal TCP/IP stack. |
| eBPF host routing | Moves a packet from one Pod's virtual Ethernet device to the other with `bpf_redirect_peer()` instead of through the host's routing and netfilter | Per packet, at the traffic-control hook of the Pod device |
| Socket-map bypass (`sockops` + `sk_msg` with `bpf_msg_redirect_hash`) | Puts the bytes of a `sendmsg()` directly on the receive queue of the peer socket on the same Node | Per message, above TCP. This is the only one of the three that skips the TCP/IP stack for the payload. |

Cilium once shipped the third mechanism as "sockops acceleration". The Cilium v1.14 upgrade
notes say: "The `sockops-enable` and `force-local-policy-eval-at-source` options deprecated
in version 1.13 are removed" (`Documentation/operations/upgrade.rst` at tag `v1.14.0`), and
the v1.20.5 Helm chart values contain no `sockops`, `sockmap` or `sk_msg` setting. So Cilium
v1.20.5, the version of this lab, provides the first two mechanisms and not the third.

## 4. Problem statement

The lab enables Cilium v1.20.5 with `kubeProxyReplacement=true` and `socketLB.enabled=true`
(`scripts/install-cilium.sh`). It had no measurement of the eBPF path, and "socket map
bypassing" is not a feature of that configuration. The claim needed either a measurement
that supports it or a correction.

## 5. What was run

### 5.1 Dataplanes

| Name | Cluster | Configuration |
|---|---|---|
| `baseline` | `dp-baseline` | kind defaults: `kindnet` CNI and `kube-proxy` in `iptables` mode |
| `cilium-kpr` | `dp-cilium` | Cilium v1.20.5 with the lab's datapath values: `kubeProxyReplacement=true`, `socketLB.enabled=true`, `socketLB.hostNamespaceOnly=false`, `routingMode=tunnel`, `tunnelProtocol=vxlan`, `ipam.mode=kubernetes`, `hubble.enabled=true` (Hubble Relay and UI left out; they are not on the packet path) |
| `cilium-bpfhost` | `dp-cilium` | `cilium-kpr` plus `bpf.masquerade=true`, which the Cilium tuning guide lists, together with the kube-proxy replacement, as the requirement for eBPF host routing |

The two Cilium dataplanes are Helm profiles of one cluster. The plan was three clusters, but
the workstation's `fs.inotify.max_user_instances` limit (256) did not leave room for a third
kind Node next to the clusters that were already running: the Node's `systemd` stopped with
"Failed to create control group inotify object: Too many open files". The script
`scripts/02-install-cilium.sh` therefore switches `dp-cilium` between the two profiles,
restarts the agent, and waits until every loaded per-Pod program carries the host-routing
flag of the new profile before anything is measured.

That wait matters. In a discarded trial run (setup observation, output not kept),
`cilium-dbg status` already reported
`Host: BPF` while the per-Pod programs still had `enable_bpf_host_routing: false`, because
the agent answers before it has reloaded them. Measuring in that window would have
attributed legacy-path numbers to eBPF host routing.

### 5.2 Workload and load generator

- Server: `fortio/fortio:1.77.0` (image digest pinned in `manifests/fortio.yaml`),
  `fortio server` on port 8080, behind the `ClusterIP` Service `fortio-server`.
- Client: a second Pod of the same image on the same Node; the load is started inside it
  with `kubectl exec`. No CPU limits on either Pod.
- Command for every measurement (after a 2-second warm-up with the same settings):

  ```bash
  fortio load -quiet -json - -qps <rate> -c 8 -t 15s -keepalive=<true|false> \
    -r 0.00001 -p 50,90,99,99.9 -timeout 5s http://<ClusterIP>:8080/echo?size=64
  ```

- Four modes: `ka-fixed` (keep-alive connections, 4000 requests per second), `nc-fixed`
  (a new TCP connection for every request, 1500 requests per second), `ka-max` and
  `nc-max` (the same two cases as fast as possible, `-qps 0`). The new-connection cases are
  there because socketLB acts once per `connect()`.
- Latency is the per-request time measured by fortio in the client, 10-microsecond
  histogram resolution.

### 5.3 Order of the measurements

One "phase" is: switch `dp-cilium` to one profile, record its state, then for each of the
four modes measure `baseline` and that Cilium profile back to back (which one goes first
flips with every mode and phase). The profile order flips with every repetition:
`kpr, bpfhost, bpfhost, kpr, kpr, bpfhost`. This gives 3 repetitions of each Cilium profile
and 6 of the baseline, and every Cilium measurement has a baseline measurement of the same
mode taken within about 20 seconds of it.

The run was started with 4 repetitions and stopped on purpose after phase 6 of 8, because
the kind clusters had to be removed to relieve the inotify limit for other clusters on the
workstation (`results/raw/run-20261210/stopped-early.txt`). All 48 measurements of phases
1 to 6 are complete; every request in them returned HTTP 200.

### 5.4 Exact commands

```bash
experiments/dataplane/scripts/01-create-clusters.sh
experiments/dataplane/scripts/02-install-cilium.sh cilium-kpr
experiments/dataplane/scripts/03-deploy-workload.sh baseline cilium-kpr
experiments/dataplane/scripts/04-capture-evidence.sh baseline
experiments/dataplane/scripts/04-capture-evidence.sh cilium-bpfhost
experiments/dataplane/scripts/04-capture-evidence.sh cilium-kpr
REPS=4 DURATION=15s experiments/dataplane/scripts/05-run-bench.sh run-20261210   # stopped after phase 6
experiments/dataplane/scripts/06-summarize.sh run-20261210
```

The socket-map experiment (section 8) and the cleanup:

```bash
experiments/dataplane/scripts/08-sockmap-probe.sh baseline
kind delete cluster --name dp-baseline          # freed inotify instances for other clusters
experiments/dataplane/scripts/02-install-cilium.sh cilium-kpr
experiments/dataplane/scripts/08-sockmap-probe.sh cilium-kpr
TARGET=service REPS=3 DURATION=15s experiments/dataplane/scripts/07-sockmap-bench.sh cilium-kpr sockmap-20261210
experiments/dataplane/scripts/06-summarize.sh sockmap-20261210
experiments/dataplane/scripts/99-cleanup.sh
```

Two script changes were made after the runs they belong to and were only syntax-checked
(`bash -n`), not re-run, because the clusters were already being removed: the `STOP` file
check in `05-run-bench.sh` (the run above was stopped by killing the script instead), and
the move of the per-program flag query in `04-capture-evidence.sh` into the shared helper
`endpoint_flags` in `lib.sh` (the helper itself ran in every benchmark phase). `shellcheck`
was not available on the workstation.

Both `dp-*` clusters were deleted at the end of the run. All scripts use a dedicated
kubeconfig file (`$TMPDIR/dp-experiment/kubeconfig`) and an explicit `--context`, so the
default kubeconfig and other clusters are never touched.

## 6. Results of the main run

Median over the repetitions, with the smallest and largest repetition in brackets. Source:
`results/raw/run-20261210/summary.md`, generated from the raw fortio JSON files in the same
directory; per-run values are in `per-run.tsv`.

### 6.1 Fixed request rate (latency in milliseconds)

| Mode | Dataplane | Repetitions | p50 | p90 | p99 |
|---|---|---|---|---|---|
| keep-alive, 4000 req/s | baseline | 6 | 0.444 (0.412..0.607) | 0.774 (0.652..1.178) | 2.072 (1.202..2.972) |
| keep-alive, 4000 req/s | cilium-kpr | 3 | 0.462 (0.429..0.613) | 0.886 (0.728..1.301) | 2.711 (1.603..3.448) |
| keep-alive, 4000 req/s | cilium-bpfhost | 3 | 0.420 (0.413..0.424) | 0.678 (0.673..0.693) | 1.513 (1.308..1.621) |
| new connection, 1500 req/s | baseline | 6 | 1.218 (1.139..1.740) | 2.173 (1.914..3.395) | 4.087 (3.411..7.224) |
| new connection, 1500 req/s | cilium-kpr | 3 | 1.673 (1.391..2.064) | 3.375 (2.467..3.841) | 7.150 (4.657..7.198) |
| new connection, 1500 req/s | cilium-bpfhost | 3 | 1.366 (1.315..1.446) | 2.442 (2.204..2.755) | 4.481 (3.675..5.829) |

### 6.2 Maximum rate (requests per second, and latency at that rate)

| Mode | Dataplane | Repetitions | Requests per second | p50 ms | p99 ms |
|---|---|---|---|---|---|
| keep-alive, max | baseline | 6 | 17651 (10248..21561) | 0.343 (0.313..0.579) | 2.289 (1.347..3.849) |
| keep-alive, max | cilium-kpr | 3 | 16140 (12197..17065) | 0.362 (0.345..0.482) | 2.688 (2.435..3.402) |
| keep-alive, max | cilium-bpfhost | 3 | 19796 (16773..21652) | 0.330 (0.303..0.356) | 1.611 (1.495..2.416) |
| new connection, max | baseline | 6 | 6662 (3436..7636) | 0.980 (0.875..1.781) | 4.302 (3.462..9.892) |
| new connection, max | cilium-kpr | 3 | 3733 (3649..4608) | 1.754 (1.394..1.792) | 7.522 (6.213..7.624) |
| new connection, max | cilium-bpfhost | 3 | 4843 (4648..6175) | 1.336 (1.090..1.368) | 6.045 (4.274..6.668) |

### 6.3 Paired view

Because the load on the workstation drifted, the fairest comparison is each Cilium
measurement divided by the baseline measurement of the same mode taken right next to it.
Formula: ratio = Cilium value / baseline value of the same phase and mode; the table shows
the median of the 3 ratios and their range. A ratio above 1 for latency means Cilium was
slower; a ratio below 1 for requests per second means Cilium was slower. Source:
`results/raw/run-20261210/paired.tsv` and `paired-summary.md`.

| Mode | Cilium profile | Requests/s ratio | p50 ratio | p90 ratio | p99 ratio |
|---|---|---|---|---|---|
| keep-alive, 4000 req/s | cilium-kpr | 1 (fixed rate) | 1.010 (0.956..1.095) | 1.104 (0.929..1.157) | 1.160 (0.763..1.240) |
| keep-alive, 4000 req/s | cilium-bpfhost | 1 (fixed rate) | 0.944 (0.943..1.019) | 0.911 (0.887..1.032) | 0.838 (0.793..1.088) |
| new connection, 1500 req/s | cilium-kpr | 1 (fixed rate) | 1.181 (1.157..1.186) | 1.116 (1.107..1.131) | 1.086 (0.990..1.109) |
| new connection, 1500 req/s | cilium-bpfhost | 1 (fixed rate) | 1.172 (1.135..1.199) | 1.269 (1.152..1.302) | 1.314 (1.069..1.501) |
| keep-alive, max | cilium-kpr | 0.954 (0.910..1.665) | 0.986 (0.596..1.043) | 1.071 (0.579..1.134) | 1.196 (0.633..1.249) |
| keep-alive, max | cilium-bpfhost | 0.947 (0.778..1.233) | 1.025 (0.896..1.137) | 1.084 (0.768..1.446) | 1.138 (0.617..1.794) |
| new connection, max | cilium-kpr | 0.857 (0.673..1.062) | 1.188 (1.006..1.467) | 1.163 (0.910..1.576) | 1.093 (0.771..1.494) |
| new connection, max | cilium-bpfhost | 0.738 (0.688..0.809) | 1.344 (1.246..1.415) | 1.406 (1.266..1.562) | 1.401 (1.235..1.555) |

### 6.4 What the numbers say

- **Keep-alive connections:** both Cilium profiles are within about 6% of the baseline at
  the median (p50 ratios 1.010 and 0.944), and the ranges of the ratios include 1 in both
  cases. No difference that this experiment can separate from noise.
- **New connection per request:** Cilium was slower than `kindnet` + `kube-proxy` in every
  one of the 6 fixed-rate pairs: p50 ratio 1.157 to 1.186 with the lab profile and 1.135 to
  1.199 with eBPF host routing, that is 14% to 20% more time per request. At maximum rate
  the median throughput ratio was 0.857 and 0.738.
- **eBPF host routing versus the lab profile:** in the unpaired tables `cilium-bpfhost`
  looks better than `cilium-kpr` (for example p50 0.420 ms against 0.462 ms with
  keep-alive). The two profiles were never measured at the same moment, the three
  `cilium-kpr` repetitions spread from 0.429 to 0.613 ms, and in the paired view against
  the baseline their p50 ratios overlap (0.956..1.095 against 0.943..1.019). This
  experiment does not establish a difference between the two profiles for this hop.
- **Nothing in these measurements shows that socketLB or eBPF host routing reduces the
  latency of the intra-Node hop** compared with the default kind dataplane.

Why Cilium costs more per new connection was not investigated. Candidates that were not
tested: creation of Cilium's own connection-tracking entries, the events that Hubble
receives for every new connection (`hubble.enabled=true`, as in the lab), and the VXLAN
tunnel configuration (which a same-Node hop does not use).

## 7. What was on the path, with the evidence

Every dataplane was sent the same two probes while the evidence was captured: probe A, 20
requests with a new connection each (20 `connect()` calls); probe B, 20 requests on one
keep-alive connection (1 `connect()` call). Files are under `results/evidence/<dataplane>/`.

### 7.1 `baseline`: per-packet Network Address Translation (NAT) by netfilter

- `04-kube-proxy-mode.txt`: `mode: iptables`. `03-kube-system-daemonsets.txt`: `kindnet`
  and `kube-proxy`.
- `05-iptables-nat-service-rules.txt`: the Service has the usual `KUBE-SERVICES` ->
  `KUBE-SVC-...` -> `KUBE-SEP-...` -> `DNAT --to-destination 10.244.0.5:8080` chain. The
  packet counter of the Destination Network Address Translation (DNAT) rule went from 34606 to 34626 after probe A (+20) and to 34627
  after probe B (+1): the rule is evaluated once per connection.
- `06-conntrack-clusterip.txt`: connection-tracking entries with original destination
  `10.96.246.176` (the ClusterIP) and reply source `10.244.0.5` (the server Pod). Every
  packet of the connection leaves the client with the ClusterIP as destination and is
  rewritten by netfilter connection tracking in the host.

### 7.2 `cilium-kpr`: socketLB at `connect()`, no kube-proxy, legacy host routing

- `11-cilium-status-key-lines.txt` (from `cilium-dbg status --verbose`):

  ```text
  KubeProxyReplacement:   True   [eth0 ... (Direct Routing)]
  Routing:                Network: Tunnel [vxlan]   Host: Legacy
  Masquerading:           IPTables [IPv4: Enabled, IPv6: Disabled]
    Socket LB:            Enabled
    Socket LB Coverage:   Full
  ```

- `14-bpftool-cgroup-show.txt`: `cil_sock4_connect` (attach type `cgroup_inet4_connect`)
  and the related socket programs are attached to the cgroup root that Cilium mounted for
  the Node.
- `10-trace-sock-unaggregated.txt` (`cilium-dbg monitor -v -t trace-sock`, the command from
  the Cilium kube-proxy-replacement guide): for one socket,
  `[pre-xlate-fwd] ... dst [10.96.193.235]:8080` (the ClusterIP) followed by
  `[post-xlate-fwd] ... dst [10.244.0.163]:8080` (the server Pod) with the same
  `sock_cookie`. Counts for probes A and B together: 21 `pre-xlate-fwd` events with the
  ClusterIP and 21 `post-xlate-fwd` events with the Pod address, which is exactly
  20 + 1 connections. The 20 keep-alive requests of probe B produced one translation.
- `18-monitor-trace-default-aggregation.txt` (`cilium-dbg monitor -t trace`, benchmark
  configuration): 0 packet events from the client with the ClusterIP as destination, 250
  with the server Pod address. The packets never carry the Service address.
- `19-cilium-conntrack.txt`: 0 Cilium connection-tracking entries mention the ClusterIP.
  `17-node-iptables-kube-svc-count.txt`: 0 `KUBE-SVC`/`KUBE-SEP` rules on the Node.
- `16-endpoint-program-config-flags.txt`: every loaded `cil_from_container` program has
  `"__config_enable_bpf_host_routing": false`.

One capture detail: with the default `bpf.monitorAggregation=medium`, the datapath
rate-limits socket trace events to about one per monitor interval (`bpf/lib/trace_sock.h`
at tag `v1.20.5`), and a first attempt showed only single `pre-xlate-fwd` events (setup
observation, output not kept). The
complete event list above was therefore recorded with `bpf.monitorAggregation=none`; the
script then puts the profile back to `medium`, takes the rest of the evidence, and all
benchmarks ran on `medium`. Changing the level at run time with `cilium-dbg config` did not
change the socket programs' behavior (setup observation, output not kept: 1 event for 3
connections).

### 7.3 `cilium-bpfhost`: the same, plus eBPF host routing

- `11-cilium-status-key-lines.txt`:

  ```text
  Routing:                Network: Tunnel [vxlan]   Host: BPF
  Masquerading:           BPF   [eth0]   10.244.0.0/24  [IPv4: Enabled, IPv6: Disabled]
    Socket LB:            Enabled
  ```

  So eBPF host routing can be reached on kind on this host; `bpf.masquerade=true` was the
  only additional Helm value.
- `16-endpoint-program-config-flags.txt`: every loaded `cil_from_container` program has
  `"__config_enable_bpf_host_routing": true`. The same check was repeated at the start of
  every benchmark phase (`results/raw/run-20261210/<profile>/phase*-cilium-state.txt`).
- Socket-LB evidence identical to 7.2 (21 and 21 events, 0 packets with the ClusterIP).

What that flag changes for a same-Node hop, according to the Cilium source
(`bpf/lib/local_delivery.h` at tag `v1.20.5`, functions `should_redirect_peer` and
`redirect_ep`): with the flag, the packet is handed to the destination Pod with
`ctx_redirect_peer()`; without it, with `ctx_redirect()` to the Pod's host-side device.
In both cases the delivery is done by the eBPF program, and the comment in that file notes
that both variants "only traverse the CPU backlog queue once". This is a reading of the
source, consistent with the small measured difference; the experiment did not trace
individual packets through the kernel.

A note on where eBPF host routing runs: the Cilium v1.20.5 tuning guide states, in the
section "eBPF Host-Routing", "BPF Host Routing is incompatible with Istio" (the note points
to Cilium GitHub issue 36022). This experiment enabled eBPF host routing in its own
clusters, but the setting is not limited to them: the lab cluster used for the in-cluster
benchmark, `agentic-steering-v2`, also runs with `Host: BPF` and `Masquerading: BPF`
according to `results/incluster-20261210/cluster-config.txt` (captured 2026-12-10T17:48:56Z).
That cluster was not inspected or changed by this experiment.

## 8. Socket-map bypass: does a usable tool exist, does it engage, what does it change

### 8.1 Candidates that were checked but not run

These facts were read from the projects' repositories on the run date. Neither project was
installed, so whether they work on kernel 7.1 is **not verified**.

- **Merbridge** (its CNCF status was not checked here): latest release 0.8.1, published 2023-04-26; latest commit on
  `main` dated 2025-02-19; the repository is not archived. Its README gives install
  commands for Istio, Linkerd and Kuma clusters, that is, it accelerates the hops of a
  sidecar mesh. It was not tried because of its age and because the lab has no sidecar
  mesh on this hop.
- **Kmesh** (`kmesh-net/kmesh`): active (latest commit 2026-12-04, latest release v1.2.0 of
  2025-12-09). It contains a socket-map component, `oncn-mda`, behind the daemon flag
  `--enable-mda`. The latest commits that touch that directory are "fix lint error"
  (2025-05-23) and two typo fixes (2024-07-14). Its tool expects two eBPF object files
  (`sock_ops.c.o` and `sock_redirect.c.o`, `oncn-mda/include/macli.h`), while one of the
  repository's Dockerfiles (`build/docker/github.dockerfile`) copies only
  `sock_redirect.c.o` into the image. The Helm chart points the daemon at an Istio control plane
  (`xdsAddress: istiod.istio-system.svc:15012`). It was not tried; the time went to the
  agent below instead.

### 8.2 The tool that was run

The Node agent of the open-source `ebpf-driven-dlp` project (image `edge-dlp-agent:0.13`),
adapted in `manifests/sockmap-agent.yaml`. According to its source (`agent/dlp.c`):

- a `sockops` program (`enroll_sockets`) puts every socket of one TCP port into a socket
  hash map when the connection is established, under the key (local address, remote
  address, local port, remote port) as the socket sees them;
- an `sk_msg` program (`guard_prompt`) runs on every `sendmsg()` of such a socket. With
  `-redirect=true` it looks up the peer socket (the same key with local and remote
  swapped) and, if it is in the map, places the message on that socket's receive queue
  with `bpf_msg_redirect_hash(..., BPF_F_INGRESS)`. Otherwise the message takes the normal
  TCP path.

The agent is a DLP guard: in `-mode=observe` its `sk_msg` program still
scans every byte against six rules. Three variants were therefore measured:

| Variant | Agent | What it isolates |
|---|---|---|
| (a) `sockmap-none` | no agent | reference |
| (b) `sockmap-scan` | `-mode=observe -redirect=false` | (b) compared with (a): cost of the `sk_msg` program and its scan |
| (c) `sockmap-redirect` | `-mode=observe -redirect=true` | (c) compared with (b): the socket-map bypass alone; (c) compared with (a): bypass minus scan cost |

Kernel run-time statistics of the agent were off (`-stats=false`), and the guard was not
pinned, so it is detached when the agent Pod is deleted.

### 8.3 Does the bypass engage? It depends on the Service implementation

The probe (`scripts/08-sockmap-probe.sh`) starts the agent with `-redirect=true`, sends four
probes of 20 requests, and reads the agent's counters after each. The counters are
Node-wide: kubelet health probes to port 8080 (fortio readiness, CoreDNS) are counted too,
so small extra amounts appear in every step. `dlp_runs` counts runs of the `sk_msg` program
(one per message), `dlp_redirected` counts messages placed on the peer socket.

| Probe (20 requests) | `dp-baseline` (kindnet + kube-proxy): runs / redirected | `dp-cilium` (`cilium-kpr`, socketLB): runs / redirected |
|---|---|---|
| ClusterIP, new connection each | +40 / +0 | +43 / +43 |
| ClusterIP, one keep-alive connection | +44 / +4 | +44 / +44 |
| Pod IP, new connection each | +51 / +11 | +40 / +40 |
| Pod IP, one keep-alive connection | +40 / +0 | +47 / +47 |

Source: `results/evidence/sockmap-probe-baseline/probe.txt` and
`results/evidence/sockmap-probe-cilium-kpr/probe.txt` (the table shows the differences
between consecutive counter readings in those files).

- **With Cilium socketLB the bypass engaged for every message**, through the ClusterIP as
  well as directly to the Pod address. The agent attached next to Cilium's own cgroup
  programs without an error.
- **With kindnet + kube-proxy the bypass did not engage for the fortio traffic**: 0 of 40
  messages through the ClusterIP with new connections, and 0 of 40 on a keep-alive
  connection straight to the Pod address. The +4 and +11 in the other two rows are of the
  size of the background health probes (which were redirected: 22 of 22 before the probes
  started) and cannot be told apart from them; they are not evidence that fortio messages
  were redirected.
- **The cause on kindnet + kube-proxy was not established.** For the ClusterIP rows there
  is a plausible explanation from the source: the client socket's remote address is the
  ClusterIP (kube-proxy rewrites packets below the socket), the server socket's local
  address is the Pod address, so the swapped key does not match. That explanation does not
  cover the Pod-address rows, where the redirect did not engage either. The cluster had to
  be deleted before this could be investigated.

### 8.4 Measurements on `dp-cilium` (lab profile with socketLB), through the ClusterIP

Same fortio settings and modes as the main run; 3 repetitions; inside each repetition the
three variants were measured one after the other (about 80 seconds per variant), and the
order rotated: `none, scan, redirect`, then `scan, redirect, none`, then
`redirect, none, scan`. 36 measurements, every request returned HTTP 200. The 1-minute load
average was between 5.6 and 18.2 (median about 12.8). Source:
`results/raw/sockmap-20261210/summary.md`.

Path proof, from the agent's counters read before and after each block of four modes
(`results/raw/sockmap-20261210/<variant>/rep*-counters-*.txt`; the totals include the
warm-ups and the background health probes):

| Variant | Repetition | `dlp_runs` after the block | `dlp_redirected` after the block |
|---|---|---|---|
| (b) `-redirect=false` | 1 / 2 / 3 | 1,110,585 / 1,050,384 / 1,124,803 | 0 / 0 / 0 |
| (c) `-redirect=true` | 1 / 2 / 3 | 1,314,413 / 1,366,534 / 1,336,237 | 1,314,413 / 1,366,534 / 1,336,237 |

Latency and throughput, median (smallest..largest repetition):

| Mode | Variant | Requests per second | p50 ms | p90 ms | p99 ms |
|---|---|---|---|---|---|
| keep-alive, 4000 req/s | (a) none | 4000 | 0.393 (0.378..0.400) | 0.607 (0.583..0.629) | 1.105 (1.024..1.237) |
| keep-alive, 4000 req/s | (b) scan | 4000 | 0.407 (0.404..0.416) | 0.627 (0.624..0.638) | 1.154 (1.087..1.185) |
| keep-alive, 4000 req/s | (c) redirect | 4000 | 0.345 (0.345..0.357) | 0.548 (0.538..0.563) | 1.071 (1.010..1.081) |
| new connection, 1500 req/s | (a) none | 1500 | 1.308 (1.225..1.336) | 2.142 (1.953..2.177) | 3.627 (3.201..3.644) |
| new connection, 1500 req/s | (b) scan | 1500 | 1.349 (1.334..1.358) | 2.221 (2.166..2.279) | 3.672 (3.550..3.879) |
| new connection, 1500 req/s | (c) redirect | 1500 | 1.284 (1.221..1.371) | 2.126 (2.020..2.413) | 3.773 (3.670..4.465) |
| keep-alive, max | (a) none | 22610 (18489..23634) | 0.301 (0.291..0.338) | 0.567 (0.541..0.750) | 1.268 (1.172..1.907) |
| keep-alive, max | (b) scan | 21405 (19729..21695) | 0.313 (0.309..0.328) | 0.597 (0.591..0.683) | 1.369 (1.359..1.595) |
| keep-alive, max | (c) redirect | 27185 (26344..28003) | 0.245 (0.243..0.253) | 0.477 (0.453..0.492) | 1.140 (1.061..1.185) |
| new connection, max | (a) none | 6595 (6482..6652) | 1.030 (1.028..1.046) | 1.970 (1.946..2.012) | 3.856 (3.718..3.900) |
| new connection, max | (b) scan | 5925 (5677..6025) | 1.136 (1.135..1.166) | 2.263 (2.204..2.388) | 4.367 (4.046..4.828) |
| new connection, max | (c) redirect | 6911 (6885..7070) | 0.975 (0.964..0.985) | 1.859 (1.812..1.890) | 3.718 (3.617..3.881) |

Ratios of the medians in that table (formula: value of the first variant divided by the
value of the second; these are not paired per repetition):

| Quantity | (c) / (b): bypass alone | (c) / (a): bypass with the scan, against no agent | (b) / (a): scan cost |
|---|---|---|---|
| keep-alive 4000 req/s, p50 | 0.345 / 0.407 = 0.848 | 0.345 / 0.393 = 0.878 | 0.407 / 0.393 = 1.036 |
| keep-alive max, requests per second | 27185 / 21405 = 1.270 | 27185 / 22610 = 1.202 | 21405 / 22610 = 0.947 |
| new connection max, requests per second | 6911 / 5925 = 1.166 | 6911 / 6595 = 1.048 | 5925 / 6595 = 0.898 |

What the numbers say:

- **Established (keep-alive) connections: a clear gain.** Median latency at a fixed rate was
  about 12% lower than with no agent (0.345 ms against 0.393 ms) and about 15% lower than
  with the scan alone; the ranges of the repetitions do not overlap. Maximum throughput was
  about 20% higher than with no agent (27185 against 22610 requests per second), again
  without overlap.
- **Tail latency at a fixed rate: no separable change.** p99 with keep-alive was 1.071 ms
  against 1.105 ms, and the ranges overlap.
- **New connection per request: little or nothing.** At a fixed rate the p50 ranges of all
  three variants overlap (1.221..1.371 against 1.225..1.336). At maximum rate throughput
  was about 5% above no agent. Explanation, not measured separately: the TCP handshake and
  teardown of every connection still go through the TCP/IP stack; only the payload
  messages are redirected.
- **The scan is not free:** with `-redirect=false` the agent cost about 4% of median
  latency with keep-alive and about 10% of throughput with a new connection per request.
- The bypass **reduces** the latency of the hop. It does not eliminate it: the median went
  from 0.393 ms to 0.345 ms.

Do not compare section 8.4 with section 6 across the tables. The reference variant
(a) here is the same dataplane as `cilium-kpr` in section 6 (0.393 ms against 0.462 ms p50
with keep-alive), measured 5 to 35 minutes later when the workstation was less loaded.
That difference is drift of the machine, which is why only values measured next to each
other are compared in this document.

## 9. Limits

- One workstation under heavy and varying load from unrelated work; 15-second runs; 3
  repetitions per Cilium profile. The ranges in the tables are wide, and with 3 repetitions
  no statistical test was attempted.
- kind Nodes are containers on one kernel. There is no network card, no cross-Node hop and
  no real tunnel traffic. Features that matter between Nodes (eBPF host routing for
  traffic from the network card, masquerading, eXpress Data Path (XDP)) are not exercised by this hop.
- The two Cilium profiles share a cluster and were switched by `helm upgrade` plus an agent
  restart. `cilium-kpr` after a switch back was checked through `cilium-dbg status` and the
  per-program flag, not compared with a fresh installation.
- fortio measures request time in user space, including its own scheduling; at a fixed rate
  it does not correct for coordinated omission. The same client was used everywhere, so the
  comparison is like for like, but the absolute values are those of a busy machine.
- Hubble was enabled in the Cilium profiles (as in the lab) and has no counterpart in the
  baseline. Its share of the per-connection cost was not measured.
- Only IPv4, only a 64-byte response body, only 8 connections.
- Socket-map experiment: one agent version, observe mode only, 3 repetitions, variants
  measured minutes apart rather than back to back. The agent's counters are Node-wide and
  include health probes. Why the redirect did not engage on kindnet + kube-proxy is not
  known. What a redirected message means for tools that observe packets on the Pod's
  network device (for example Hubble flow events or per-packet policy) was not tested; a
  message placed directly on the peer socket does not pass that device, so this needs to be
  checked before the mechanism is used in a cluster that relies on them.
- Merbridge and Kmesh were assessed from their repositories only and were not run.

## 10. Conclusion

In plain words:

1. **What the lab's Cilium configuration really does on this hop** is socket-level load
   balancing: the Service address is replaced by the Pod address once, inside `connect()`,
   and no kube-proxy or per-packet address translation is involved. This is proven by the
   socket trace events (21 translations for 21 connections), by packets that never carry
   the Service address, and by the absence of kube-proxy rules. It happens without
   sidecars.
2. **That did not make the hop faster in this measurement.** Against kind's default
   dataplane (kindnet + kube-proxy), Cilium was within a few percent for keep-alive
   connections and 14% to 20% slower at the median when every request opened a new
   connection. eBPF host routing can be switched on in kind (`Host: BPF`, with
   `bpf.masquerade=true`), and this experiment could not show that it changes this
   same-Node hop.
3. **"Socket map bypassing" is not something Cilium v1.20.5 does.** Cilium removed its
   socket-map acceleration option in v1.14. Of the two existing projects that were looked
   at, Merbridge has had no release since 2023 and targets sidecar meshes, and Kmesh's
   socket-map component was not run; neither was verified to work here.
4. **The mechanism itself works and is measurable** when it is added on top of Cilium's
   socketLB with the authors' open-source agent: every message was redirected to the
   peer socket, median latency of requests on established connections fell by about 12%,
   and maximum throughput rose by about 20%. For connection-per-request traffic the gain
   was about 5% or not measurable. On kindnet + kube-proxy the same agent did not redirect
   the test traffic at all.
5. **The sentence in the published session description is not supported as written.**
   "Eliminate TCP latency"
   overstates a reduction of about 12% at the median on one workstation, and the lab's
   demo cluster does not run a socket-map program.

Section 11 extends this conclusion with a payload, streaming and concurrency sweep and with
single Cilium settings; it narrows point 4 (the gain holds for small messages and streaming,
and turns into a loss from 16 KiB upward) and corrects the description of the lab profile.

Recommendation (a suggestion based on the facts above): the measurements support
describing two separate mechanisms. The first is Cilium's socket-level load balancing,
which the lab uses and which resolves the Service at `connect()` without sidecars and
without kube-proxy; the trace events of section 7.2 are the proof. The second is the
socket-map redirect, a separate and additional mechanism that was demonstrated with the
authors' open-source agent. The wording that the numbers support for it is "about 12% lower
median latency and about 20% more throughput on established same-Node connections, on one
kind Node", not "eliminates TCP latency".

## 11. Follow-up sweep: payload size, streaming, concurrency, and Cilium tweaks

Run on 2026-12-10 between 18:52 and 20:10 UTC, after sections 1 to 10 were written. Sections
1 to 10 are unchanged except where this section corrects them.

### 11.1 Intent, and one correction to the earlier sections

Two questions were left open above: (1) how the socket-map bypass behaves across payload
sizes, on streamed traffic and at different concurrency, when the agent's scan is made as
cheap as the agent allows; and (2) whether single Cilium settings (Hubble metrics, native
routing, netkit) change the cost of the hop.

**Correction.** The profile `cilium-kpr` of sections 5 to 8 was described as "the lab's
datapath values". It did not set the lab's Hubble metrics list
(`hubble.metrics.enabled={dns,drop,tcp,flow,icmp,httpV2:...}` in `scripts/install-cilium.sh`);
Hubble was enabled without flow metrics. The profile `asis` of this section includes that
list. The numbers of sections 6 and 8 are therefore for the lab's configuration *without*
Hubble flow metrics.

### 11.2 Setup

- One single-Node kind cluster, `dp-sweep` (no host ports), created and deleted for this
  section. Cilium v1.20.5 profiles are switched in place by `scripts/10-sweep-profile.sh`,
  which returns only after all endpoints are ready and no per-Pod program of the previous
  agent is left attached.
- Workload (`manifests/sweep-workload.yaml`, `scripts/09-sweep-deploy.sh`): the same fortio
  1.77.0 server and client as before (the server started with `-maxpayloadsizekb=16384` so
  that it can produce responses up to 10 MiB), plus a streaming server and client,
  `tools/stream.py` (Python standard library, image `python:3.12-slim`, digest
  `sha256:5b5fe805d367f8f5a359ded6ab2652b7f9a206453ee6ee789c0045ba6ec15016`).
- Hop: client Pod -> ClusterIP Service -> server Pod on the same Node, as before.
- Socket-map agent: `edge-dlp-agent:0.13`, `-mode=observe`, `-stats=false`, port 8080,
  unpinned, attached to the kind Node's own cgroup root
  (`manifests/sockmap-agent-minrule.yaml`). **Rule set: one rule, the literal `~~~`**, which
  does not occur in the traffic of sections 11.4 and 11.5 (the agent counted 0 matches in
  every cell there; for the request-direction check see the note in 11.6). The agent's
  rule compiler rejects an empty rule set; for this rule it reports "1 rules [NoMatch];
  state machines: 1 rules/4 states; 2 byte classes". Every byte of every message is still
  walked through that one state machine, so "scan only" is not "no work".
- Variants and order as in section 8: (a) no agent, (b) agent with `-redirect=false`,
  (c) agent with `-redirect=true`; 3 repetitions; the order of the variants rotates with the
  repetition. Ratios are computed inside each repetition and reported as median
  (smallest..largest) of the 3 ratios.
- All fortio cells of part B run at maximum rate (`-qps 0`, closed loop), 1 s warm-up, then
  6 s per cell (5 s for 1 MiB and larger). 0 non-200 responses in every cell; the response
  size reported by fortio (body plus about 120 bytes of headers) matched the requested size
  in every cell.
- The workstation was again busy with unrelated work: 1-minute load average 8.1 to 27.4
  during part B (median about 21). In several cells one of the three repetitions is clearly
  slower than the other two; the ranges show this.

### 11.3 Evidence that no socket-map guard interfered with other measurements

eBPF program and map IDs are kernel-wide, so one check covers every cluster on the host.
`bpftool` was run in the Cilium agent container of `dp-sweep` (privileged; it listed 1,170
programs and 726 maps in total).

- Before any agent was deployed in `dp-sweep` (`results/evidence/sweep/00-guard-census-before.txt`):
  0 programs named `enroll_sockets` or `guard_prompt`, 0 maps of type `sockhash`, and 0
  programs of type `sock_ops` or `sk_msg` under any name.
- Before every block of part B (`results/raw/sweep-sockmap-20261210/bpf-guard-check.log`):
  2 programs and 1 `sockhash` map in the six agent blocks, 0 and 0 in the three "no agent"
  blocks and at the end of the run.
- Before every block of part A (`results/raw/sweep-cilium-20261210/bpf-guard-check.log`):
  0 and 0 in all 21 blocks.
- After all measurements, with the agent DaemonSet and its namespace deleted
  (`results/evidence/sweep/99-guard-census-after.txt`): 0 programs named `enroll_sockets` or
  `guard_prompt`, 0 `sockhash` maps, 0 programs of type `sock_ops` or `sk_msg` (1,163
  programs and 722 maps listed). This was taken from the Cilium agent container of
  `dp-sweep` immediately before the cluster itself was deleted; after the deletion this
  experiment has no privileged Pod left to run `bpftool` from, so a reading after the
  deletion was **not** taken here.
- During the experiment the agent ran only in `dp-sweep`, attached to that Node's own
  cgroup root, unpinned, and only in the "scan only" and "redirect" blocks of part B.

### 11.4 B1: payload sweep (keep-alive, 8 connections, the response carries the payload)

`GET /echo?size=N`: the request is small, the server's response carries N bytes (server ->
client). Source: `results/raw/sweep-sockmap-20261210/summary.md`, which also has p90 and p99.

| Response size | (a) no agent: requests/s | (b) scan only: requests/s | (c) redirect: requests/s | (c)/(a) requests/s | (c)/(a) p50 | (b)/(a) requests/s |
|---|---|---|---|---|---|---|
| 64 B | 24724 (14776..24785) | 24100 (11758..24199) | 29939 (15131..30180) | 1.211 (1.024..1.218) | 0.830 (0.827..0.907) | 0.972 (0.796..0.979) |
| 1 KiB | 24338 (14964..25062) | 22597 (13421..22792) | 28360 (15355..28430) | 1.132 (1.026..1.168) | 0.879 (0.853..0.959) | 0.909 (0.897..0.928) |
| 16 KiB | 19945 (10683..20902) | 13409 (8959..14282) | 15430 (9670..17232) | 0.824 (0.774..0.905) | 1.167 (1.057..1.190) | 0.683 (0.672..0.839) |
| 128 KiB | 14878 (8971..16352) | 5181 (3691..5371) | 5892 (5428..5947) | 0.396 (0.364..0.605) | 2.623 (1.765..2.784) | 0.348 (0.328..0.411) |
| 256 KiB | 11069 (8941..12785) | 3131 (2278..3251) | 3702 (3669..3710) | 0.331 (0.290..0.414) | 3.325 (2.616..3.740) | 0.255 (0.245..0.294) |
| 1 MiB | 5178 (3934..6388) | 970 (691..1022) | 1133 (1130..1149) | 0.222 (0.177..0.288) | 5.038 (3.812..6.053) | 0.176 (0.160..0.187) |
| 5 MiB | 1468 (1155..1772) | 238 (165..239) | 261 (219..261) | 0.149 (0.148..0.226) | 6.995 (4.705..7.059) | 0.143 (0.135..0.162) |
| 10 MiB | 813 (595..864) | 123 (86..125) | 132 (131..132) | 0.162 (0.153..0.222) | 6.812 (4.458..7.271) | 0.144 (0.142..0.153) |

The ratio columns are the median of the three per-repetition ratios, not the quotient of
the listed medians (for example 16 KiB: 15430 / 19945 = 0.77, while the listed ratio is
0.824), because the variants of one repetition were measured next to each other.

Median request time (p50, milliseconds) for orientation: 64 B: 0.284 / 0.295 / 0.236;
1 KiB: 0.290 / 0.310 / 0.250; 16 KiB: 0.343 / 0.501 / 0.408; 1 MiB: 1.299 / 7.487 / 6.621;
10 MiB: 9.247 / 64.366 / 62.828 (no agent / scan only / redirect).

Path proof from the agent's counters, read before and after every cell (sum over the 3
repetitions; `dlp_matches` was 0 everywhere):

| Response size | (b) runs of the sk_msg program | (b) redirected | (c) runs | (c) redirected | Bytes per run in (c) |
|---|---|---|---|---|---|
| 64 B | 720,873 | 0 | 903,188 | 903,188 | 137 |
| 1 KiB | 705,929 | 0 | 865,975 | 865,975 | 618 |
| 16 KiB | 721,569 | 0 | 781,764 | 781,764 | 5,394 |
| 128 KiB | 591,361 | 0 | 713,647 | 713,647 | 19,069 |
| 256 KiB | 568,359 | 0 | 725,873 | 725,873 | 24,047 |
| 1 MiB | 481,854 | 0 | 613,151 | 613,151 | 29,255 |
| 5 MiB | 533,417 | 0 | 614,014 | 614,014 | 31,987 |
| 10 MiB | 553,750 | 0 | 655,843 | 655,843 | 32,265 |

("Bytes per run" is the change of `dlp_bytes` divided by the change of `dlp_runs`; it
averages the small requests and the large responses of the cell.)

What this shows:

- **The bypass engaged for every message at every size** (redirected equals runs in all
  eight (c) cells, and is 0 in all (b) cells).
- **Small messages (64 B, 1 KiB): the bypass helps.** About 21% and 13% more requests per
  second than with no agent, median request time 17% and 12% lower. This agrees with
  section 8.4.
- **From 16 KiB upward the agent makes the hop slower than no agent, with or without the
  redirect, and the gap grows with size:** 0.82 times the throughput at 16 KiB, 0.40 at
  128 KiB, 0.22 at 1 MiB, about 0.15 at 5 and 10 MiB. At 10 MiB the median request took
  62.8 ms with the bypass against 9.2 ms with no agent.
- **Large payloads are processed in pieces.** The bytes handled per run of the program
  approach 32 KiB as the response grows (32,265 at 10 MiB), which matches the limit in the
  agent's source (`RUN_MAX 32768`, "bytes scanned per run", `agent/dlp.c`): a 10 MiB
  response needs about 325 runs.
- The redirect is still a little faster than the scan alone at every size ((c) above (b)
  in every row), so the bypass itself does not hurt; it is outweighed.

What this does **not** show: how much of the large-payload cost is this agent's per-byte
walk (even with one four-state rule) and how much is inherent in the kernel's `sk_msg`
path. A socket-map redirect with no inspection at all was not measured, because no such
tool was available; the numbers are for this agent.

### 11.5 B3: streamed traffic (one connection, 2,000 small frames per stream)

`tools/stream.py`: the server (on the guarded port 8080) sends 2,000 frames of 64 to 256
bytes, one `sendall()` per frame with `TCP_NODELAY`, like a model server flushing tokens.
"Burst": frames sent as fast as possible, 100 streams per run. "Paced": one frame every
200 microseconds, 8 streams per run; here the frame latency (from just before the server's
send call to the client's receive, same host clock) is the interesting value.

| Mode | Variant | Stream time ms | Frames per second | Frame latency p50 (microseconds) | Frame latency p99 (microseconds) |
|---|---|---|---|---|---|
| burst | (a) no agent | 32.115 (30.890..55.532) | 62277 (36015..64745) | 31.2 (31.1..55.7) | 1051.3 (746.6..1662.5) |
| burst | (b) scan only | 38.164 (37.576..66.137) | 52405 (30240..53226) | 33.4 (33.2..57.6) | 807.4 (563.8..1690.7) |
| burst | (c) redirect | 22.202 (21.927..22.373) | 90082 (89393..91213) | 13.9 (13.8..14.2) | 1499.4 (824.6..1665.7) |
| paced | (a) no agent | 400.164 (set by the pacing) | 4998 | 75.2 (73.0..115.1) | 321.8 (319.8..606.5) |
| paced | (b) scan only | 400.177 | 4998 | 80.9 (78.1..116.1) | 346.4 (305.0..529.7) |
| paced | (c) redirect | 400.145 | 4998 | 50.9 (49.7..51.0) | 227.5 (205.9..245.0) |

Ratios per repetition (the median of the three per-repetition ratios, not the quotient of
the medians in the table), (c) redirect divided by (a) no agent: burst stream time 0.691
(0.403..0.710), burst frames per second 1.446 (1.409..2.482); paced frame latency p50 0.679
(0.432..0.697), p99 0.707 (0.340..0.766). Scan only divided by no agent: burst stream time
1.191 (1.188..1.216). Counters: 600,351 of 600,351 runs redirected in the burst cells of (c)
and 48,090 of 48,090 in the paced cells; 0 in (b).

- **This is where the bypass is strongest.** A stream of 2,000 small frames finished in
  about 31% less time (22.2 ms against 32.1 ms), and with pacing each frame arrived about
  32% sooner at the median (50.9 against 75.2 microseconds).
- The tail of the burst case did not improve (p99 ratio 1.105, range 0.902..1.584).
- These are microseconds per frame measured from Python processes; the absolute values
  include Python's own send and wake-up time.

### 11.6 B2: concurrency sweep at 1 KiB, and the payload in the request direction

Second run (`results/raw/sweep-sockmap-b2-20261210/`), same method as 11.4: maximum rate,
6 s per cell (5 s for 1 MiB and larger), 3 repetitions with rotating variant order, 81
cells, 0 non-200. Load average 6.8 to 29.9 (median about 20.5). Guard census before every
block as expected (`bpf-guard-check.log`: 0/0 in the three "no agent" blocks and at the
end, 2 programs and 1 `sockhash` map in the six agent blocks).

Concurrency, 1 KiB response, requests per second, median (smallest..largest):

| Connections | Connection use | (a) no agent | (b) scan only | (c) redirect | (c)/(a) requests/s | (c)/(a) p50 |
|---|---|---|---|---|---|---|
| 1 | keep-alive | 4723 (4664..5135) | 4192 (3955..4199) | 5825 (5746..5980) | 1.249 (1.119..1.266) | 0.809 (0.778..0.893) |
| 8 | keep-alive | 24022 (21608..24276) | 19841 (11339..21530) | 28234 (27751..28346) | 1.163 (1.155..1.312) | 0.858 (0.803..0.863) |
| 64 | keep-alive | 64730 (63240..66489) | 59009 (24050..64094) | 75469 (73351..80155) | 1.160 (1.135..1.238) | 0.866 (0.830..0.915) |
| 1 | new connection per request | 1125 (1111..1208) | 969 (719..978) | 1230 (1168..1258) | 1.038 (1.018..1.133) | 0.960 (0.884..0.969) |
| 8 | new connection per request | 6361 (6306..6513) | 5082 (3053..5621) | 6366 (6253..6507) | 1.009 (0.960..1.023) | 1.011 (0.999..1.014) |
| 64 | new connection per request | 11359 (10377..12262) | 10019 (5762..10457) | 11166 (10743..11837) | 1.042 (0.876..1.076) | 0.992 (0.920..1.129) |

As in 11.4, the ratio columns are the median of the three per-repetition ratios, not the
quotient of the listed medians (for example 8 keep-alive connections: 28234 / 24022 = 1.18,
while the listed ratio is 1.163).

With one connection (strictly sequential requests) the median request took 0.192 ms with
no agent, 0.220 ms with the scan only and 0.155 ms with the redirect. Counters: redirected
equals runs in all six (c) cells (for example 2,748,829 of 2,748,829 at 64 keep-alive
connections) and is 0 in all (b) cells.

- **Keep-alive: the gain holds at every concurrency**, 16% to 25% more requests per second
  and 13% to 19% lower median request time, and the ranges do not include 1.
- **New connection per request: small or no measurable gain.** The throughput ratio was
  1.038 (1.018..1.133) at 1 connection, 1.009 (0.960..1.023) at 8 connections and 1.042
  (0.876..1.076) at 64 connections. At 1 connection all three repetitions were above 1
  (2% to 13%); at 8 and 64 connections the ranges include 1. This agrees with section 8.4.
- The scan alone costs 7% to 20% of the throughput in these cells ((b)/(a) between 0.80
  and 0.93 at the median).

Payload in the request (`POST` with `-payload-size N`, 64 B response; client -> server),
keep-alive, 8 connections. (fortio stores the request body in its JSON result; that one
field, up to 10 MiB of random bytes per file, was replaced by a short note after the run to
keep the raw files small. Nothing else in the raw files was changed.)

| Request size | (a) no agent: requests/s | (b) scan only | (c) redirect | (c)/(a) requests/s | (c)/(a) p50 |
|---|---|---|---|---|---|
| 16 KiB | 16786 (14396..17737) | 12516 (7678..12945) | 13841 (12605..16069) | 0.825 (0.711..1.116) | 1.207 (0.969..1.326) |
| 1 MiB | 2487 (2238..2641) | 891 (610..945) | 985 (978..1002) | 0.403 (0.373..0.437) | 2.562 (2.458..2.668) |
| 10 MiB | 362 (334..378) | 96 (56..117) | 118 (115..120) | 0.318 (0.312..0.360) | 3.130 (2.743..3.200) |

The ratio columns of this table are again the median of the per-repetition ratios, not the
quotient of the listed medians (for example 10 MiB: 118 / 362 = 0.33, while the listed
ratio is 0.318).

- **The request direction shows the same picture as the response direction:** from 16 KiB
  upward the agent is slower than no agent, and the redirect does not make up for it.
  Only three sizes were measured in this direction.
- **The rule was not match-free in this direction.** fortio fills the request body with
  random bytes, and in some runs that body contained the literal `~~~`: the agent counted
  matches in two of the six 10 MiB agent cells (601 matches for 593 requests and 300 for
  292, both in "scan only" runs) and during some warm-ups. In observe mode a match only
  increments a counter and the message is passed on, but these cells did strictly more work
  than a no-match scan. The response-direction sweep (11.4) and the streaming test (11.5)
  had 0 matches in every cell.

### 11.7 A: Cilium tweaks, one at a time, against "Cilium as is"

Profiles (`scripts/10-sweep-profile.sh`; the proof of the active settings of every block is
in `results/raw/sweep-cilium-20261210/block<NN>-<profile>/`: full `cilium-dbg status
--verbose`, its key lines, the `cilium-config` key lines, the flags compiled into the per-Pod
programs, and `bpftool net show`):

| Profile | Change against `asis` | Proof from `cilium-dbg status` in its blocks |
|---|---|---|
| `asis` | the lab's values: kube-proxy replacement, socketLB, VXLAN tunnel, Hubble with the lab's metrics list (Relay and UI left out) | `Routing: Network: Tunnel [vxlan]  Host: Legacy`, `Device Mode: veth`, `Hubble: Ok ... Metrics: Ok` |
| `nometrics` (A1) | Hubble metrics list not set | `Hubble: Ok ... Metrics: Disabled` |
| `nohubble` (A1, second step) | `hubble.enabled=false` | `Hubble: Disabled  Metrics: Disabled` |
| `native` (A2) | `routingMode=native`, `ipv4NativeRoutingCIDR=10.244.0.0/16`, `autoDirectNodeRoutes=true` | `Routing: Network: Native  Host: Legacy`; `routing-mode: native`, `ipv4-native-routing-cidr: 10.244.0.0/16`, `auto-direct-node-routes: "true"` |
| `bpfhost` (reference line) | `bpf.masquerade=true` | `Host: BPF`, `Masquerading: BPF` |
| `netkit` (A3) | `bpfhost` plus `bpf.datapathMode=netkit` | `Device Mode: netkit`, `Host: BPF`; per-Pod programs attached as `netkit/peer cil_from_container` with `"__config_enable_netkit": true` |

Documentation used (Cilium v1.20.5 source tree):

- Native routing, `Documentation/network/concepts/routing.rst`, section "Native-Routing":
  the options that "must be set" are `routing-mode: native` and `ipv4-native-routing-cidr`;
  for Nodes on one layer-2 network the routes to other Nodes' Pods "can be taken care of by
  enabling the option `auto-direct-node-routes: true`" (it has nothing to do on one Node,
  and was set for completeness).
- netkit, `Documentation/operations/performance/tuning.rst`, section on netkit device mode:
  requirements "Kernel >= 6.8" and "eBPF host-routing"; `bpf.datapathMode=netkit` means
  "Cilium will error on startup if unsupported"; and "In-place upgrade by just enabling
  netkit on an existing cluster is not possible since the CNI plugin cannot simply replace
  veth with netkit after Pod creation". `Documentation/operations/system_requirements.rst`
  adds the kernel option `CONFIG_NETKIT=y`. The documentation's example combines netkit
  with native routing; here it was combined with the lab's VXLAN tunnel so that only one
  thing changes against `bpfhost`.
- **netkit could be enabled on kind on this host.** Because of the in-place restriction,
  the profile script removes every Pod on the Pod network (bench Pods, CoreDNS,
  local-path-provisioner) before the switch and recreates them after it. The agent started
  without error and reported `Device Mode: netkit`.

Method: 21 blocks in this order: `asis nometrics nohubble asis native bpfhost | bpfhost
native asis nohubble nometrics asis | asis nometrics nohubble asis native bpfhost | netkit
bpfhost netkit`. Each block: switch the profile, record the proof, then four cells at a
fixed rate with 8 connections, 1 s warm-up and 6 s measured: new connection per request at
1500 requests per second and keep-alive at 4000 requests per second, each with a 64 B and
a 16 KiB response. 0 non-200 in all 84 cells. Load average 5.8 to 16.7 (median about 9.6).
Each tweak block is divided by the nearest `asis` block (block distance 1 for `nometrics`,
`nohubble` and `native`; 2 to 4 for `bpfhost`; `netkit` is also divided by the adjacent
`bpfhost` block). Source: `results/raw/sweep-cilium-20261210/summary.md`.

Median request time, p50 in milliseconds, median (smallest..largest block):

| Profile | Blocks | New connection, 64 B | New connection, 16 KiB | Keep-alive, 64 B | Keep-alive, 16 KiB |
|---|---|---|---|---|---|
| `asis` | 6 | 1.373 (1.301..1.551) | 1.623 (1.476..2.029) | 0.413 (0.379..0.435) | 0.481 (0.459..0.547) |
| `nometrics` | 3 | 1.358 (1.338..1.395) | 1.513 (1.422..1.523) | 0.405 (0.374..0.410) | 0.484 (0.457..0.528) |
| `nohubble` | 3 | 1.155 (1.115..1.171) | 1.295 (1.275..1.320) | 0.400 (0.400..0.402) | 0.480 (0.467..0.487) |
| `native` | 3 | 1.439 (1.312..1.473) | 1.629 (1.549..1.687) | 0.417 (0.409..0.431) | 0.483 (0.468..0.492) |
| `bpfhost` | 4 | 1.419 (1.352..1.429) | 1.598 (1.553..1.684) | 0.419 (0.412..0.420) | 0.492 (0.479..0.502) |
| `netkit` | 2 | 1.495 (1.477..1.514) | 1.698 (1.603..1.793) | 0.459 (0.439..0.479) | 0.481 (0.475..0.487) |

Paired p50 ratio, tweak divided by reference, median (smallest..largest pair); below 1
means the tweak was faster:

| Tweak / reference | Pairs | New connection, 64 B | New connection, 16 KiB | Keep-alive, 64 B | Keep-alive, 16 KiB |
|---|---|---|---|---|---|
| `nometrics` / `asis` | 3 | 0.917 (0.900..1.022) | 0.945 (0.911..0.963) | 0.986 (0.948..0.995) | 0.995 (0.883..1.125) |
| `nohubble` / `asis` | 3 | 0.856 (0.837..0.857) | 0.787 (0.628..0.874) | 0.955 (0.923..1.015) | 0.976 (0.970..0.991) |
| `native` / `asis` | 3 | 1.043 (1.009..1.077) | 1.026 (0.803..1.026) | 0.991 (0.976..1.058) | 0.993 (0.961..1.000) |
| `bpfhost` / `asis` | 4 | 1.038 (0.981..1.099) | 0.987 (0.765..1.082) | 0.983 (0.964..1.044) | 0.999 (0.952..1.047) |
| `netkit` / `bpfhost` | 2 | 1.053 (1.047..1.060) | 1.050 (0.952..1.148) | 1.093 (1.047..1.139) | 0.982 (0.971..0.992) |

The ratios in this table are the median of the per-pair ratios (one tweak block divided by
its nearest reference block), not the quotient of the medians in the table above it (for
example `nohubble`, new connection, 64 B: 1.155 / 1.373 = 0.84, while the listed ratio is
0.856).

What this shows:

- **Hubble is the one setting with a clear effect, and only on new connections.** With
  Hubble disabled entirely, the median time of a request that opens its own connection was
  about 14% lower at 64 B (all three pairs between 0.837 and 0.857) and about 21% lower at
  16 KiB (0.628 to 0.874). For keep-alive requests the change was 2% to 5%, with one pair
  above 1.
- **Turning off only the Hubble metrics list** gave 5% to 8% at the median for new
  connections, and the range includes 1 for the 64 B cell. Most of Hubble's
  per-connection cost in this test is therefore not the metrics list.
- **Native routing instead of the VXLAN tunnel: no gain for this hop** (ratios 0.99 to
  1.04). This is expected for traffic that never leaves the Node.
- **eBPF host routing: no separable change** (0.98 to 1.04), as in section 6.
- **netkit: no clear gain measured.** Against the adjacent `bpfhost` block, both pairs were
  5% to 6% slower for new connections at 64 B (1.047..1.060) and 5% to 14% slower for
  keep-alive at 64 B (1.047..1.139). At 16 KiB the new-connection pairs straddle 1
  (0.952..1.148), and the keep-alive pairs were both slightly faster, by 1% to 3%
  (0.971..0.992). Only two blocks were measured, with freshly recreated Pods each time, so
  this is weak evidence either way.

Section 6 found Cilium (with Hubble enabled, without the metrics list) 14% to 20% slower
than kindnet + kube-proxy for new connections. The Hubble effect measured here is of the
same size. That is a comparison across two different runs and clusters, not a measurement
that Hubble explains that gap.

### 11.8 Conclusions of the sweep, in plain words

1. **The socket-map bypass engaged every time it was switched on.** In every "redirect"
   cell of this section the agent redirected exactly as many messages as its program ran
   (several million in total), and none in the "scan only" cells.
2. **It helps for small messages on connections that stay open.** 64 B to 1 KiB
   request/response on keep-alive connections: 13% to 25% more throughput and 12% to 19%
   lower median request time, at 1, 8 and 64 connections. Streams of small frames (the
   token-streaming pattern): about 31% less time per 2,000-frame stream and about 32% lower
   median frame latency.
3. **It gives a small or no measurable gain when every request opens a new connection**
   (median ratios 1.01 to 1.04; at 1 connection all three repetitions were above 1, at 8
   and 64 connections the ranges include 1).
4. **With this agent it hurts for larger payloads.** From 16 KiB upward the hop was slower
   with the agent than without it, with or without the redirect: 0.82 times the throughput
   at 16 KiB, 0.40 at 128 KiB, 0.22 at 1 MiB and about 0.15 at 5 to 10 MiB when the
   response carries the payload; 0.40 at 1 MiB and 0.32 at 10 MiB when the request carries
   it. This was measured with the smallest rule set the agent accepts. Whether a socket-map
   redirect without any inspection would avoid this was not measured.
5. **Among the Cilium settings, only Hubble made a measurable difference,** and only for
   connection-per-request traffic: about 14% (64 B) to 21% (16 KiB) lower median request
   time with Hubble disabled, 5% to 8% with only the metrics list removed. Native routing,
   eBPF host routing and netkit showed no gain on this same-Node hop. netkit can be enabled
   on kind on this host, provided all Pods are recreated.
6. **For the sentence in the published session description** ("socket map bypassing to
   eliminate TCP latency on
   intra-node hops"): the mechanism is real and gives a double-digit percentage gain for
   small messages and token streaming on established connections. It does not eliminate
   latency, it gives little or nothing for connection-per-request traffic, and in the one
   implementation that was tested it makes payloads of 16 KiB and more slower. It is also
   not part of Cilium or of the lab's demo cluster.

Recommendation (a suggestion based on points 2 to 4 and 6): the measurements support
presenting the bypass on the workload where it was measured to help, which is token
streaming or small messages on persistent connections, with the measured numbers and the
qualifier "on one kind Node". They do not support generalizing it to "inter-agent traffic"
as a whole, because large prompts and replies were slower with it.

### 11.9 Limits of the sweep, and what was not verified

- One workstation with a 1-minute load average between 6 and 30 from unrelated work; runs
  of 5 to 6 seconds; 3 repetitions (netkit: 2 blocks). In several cells one repetition is
  far from the other two. No statistical test was attempted; read the ranges.
- Part B ran at maximum rate only (closed loop). Latency at a fixed, lower rate was not
  measured for the payload and concurrency sweeps.
- The cause of the large-payload slowdown was not separated: this agent's per-byte walk
  versus the kernel's `sk_msg` path. No inspection-free socket-map tool was run.
- The request-direction cells were not free of rule matches (see 11.6), and only three
  sizes were measured in that direction.
- `tools/stream.py` measures from Python processes; its microsecond values include Python's
  own overhead. One frame size pattern (64 to 256 bytes), one pacing (200 microseconds).
- Which part of Hubble costs time on new connections was not investigated. Hubble Relay
  and UI were not installed. The comparison with section 6 (kindnet + kube-proxy) is across
  runs; no kube-proxy cluster existed during this sweep.
- netkit was measured with the VXLAN tunnel, not with native routing as in the
  documentation's example, and each netkit block used freshly recreated Pods.
- A guard census after the deletion of `dp-sweep` was not possible from this experiment
  (see 11.3).
- `scripts/10-sweep-profile.sh` failed on its very first call (a `grep` without matches
  under `pipefail`, before any endpoint existed); it was fixed and re-run before any
  measurement. `scripts/13-sweep-summarize.py` is Python, not bash. `shellcheck` was not
  available; the bash scripts passed `bash -n`.

Commands of this section, in order:

```bash
DP_CILIUM_CLUSTER=dp-sweep experiments/dataplane/scripts/01-create-clusters.sh cilium-kpr
experiments/dataplane/scripts/10-sweep-profile.sh asis
experiments/dataplane/scripts/09-sweep-deploy.sh
CELLS="b1 b3" REPS=3 experiments/dataplane/scripts/11-sweep-sockmap.sh sweep-sockmap-20261210
experiments/dataplane/scripts/12-sweep-cilium.sh sweep-cilium-20261210 \
  asis nometrics nohubble asis native bpfhost bpfhost native asis nohubble nometrics asis \
  asis nometrics nohubble asis native bpfhost netkit bpfhost netkit
experiments/dataplane/scripts/10-sweep-profile.sh asis
CELLS="b2 b1req" REPS=3 experiments/dataplane/scripts/11-sweep-sockmap.sh sweep-sockmap-b2-20261210
experiments/dataplane/scripts/13-sweep-summarize.py experiments/dataplane/results/raw/<run-id>
DP_CILIUM_CLUSTER=dp-sweep experiments/dataplane/scripts/99-cleanup.sh
```
