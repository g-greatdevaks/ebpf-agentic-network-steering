# Workshop: eBPF-Powered Agentic Network Steering

This workshop walks through the lab of the talk titled "eBPF-Powered Agentic Network Steering: Dynamic L7 Traffic Allocation for Multi-Agent Swarms", which got presented at The Linux Foundation's ONE Summit Japan 2026. The lab builds, observes, and benchmarks a Sidecarless extended Berkeley Packet Filter (eBPF)-Powered Dataplane and model-aware Layer 7 (L7) network steering stack for multi-agent Artificial Intelligence (AI) swarms using open-source Cloud Native Computing Foundation (CNCF) and Kubernetes SIG-Network projects. The swarm agents run in a Pod inside the cluster.

The modules are meant to be executed sequentially from top to bottom. Modules 8, 9, and 10 are optional. Refer to [README.md](README.md) for the background, the architecture, and the full measurements.

> [!IMPORTANT]
> **Scope of the Lab:** All prompts and payloads are synthetic. The local benchmarks run against the CPU-based `llm-d-inference-sim` simulator on a single-workstation `kind` cluster, and not on physical Graphics Processing Unit (GPU) hardware. Refer to the Disclaimer section of the README for details.

## Prerequisites

Verify that the workstation has the following tools installed and a reachable Docker daemon:

- `docker` (running daemon)
- `kind`
- `kubectl`
- `helm` (v3.14+ with Open Container Initiative (OCI) chart support)
- `python3` (v3.10+, standard library only)
- `curl`

Run the preflight script:

```bash
./scripts/preflight.sh
```

## Choose the Cluster Configuration

The modules run with the default settings, which create the cluster `agentic-steering` with the gateway on `http://127.0.0.1:18080` and the Hubble User Interface (UI) on `http://127.0.0.1:18120`. The measurements quoted in the README were taken on a second cluster, `agentic-steering-v2`, with eBPF host routing and with every socket trace event reported. To reproduce that configuration, export the following variables in the shell before Module 1, and keep them exported for every later module:

```bash
export CLUSTER_NAME=agentic-steering-v2 GATEWAY_HOST_PORT=28080 HUBBLE_UI_HOST_PORT=28120
export CILIUM_BPF_MASQUERADE=true CILIUM_MONITOR_AGGREGATION=none
```

With these variables, the kubectl context is `kind-agentic-steering-v2`, the gateway port on the workstation is `28080`, and the Hubble UI port is `28120`. The commands below show the default names and ports.

> [!WARNING]
> **eBPF Host Routing and Istio:** `CILIUM_BPF_MASQUERADE=true` enables eBPF masquerading (rewriting Pod source IP addresses to the Node IP address without `iptables` Source Network Address Translation (SNAT)) and unlocks eBPF host routing (`Host: BPF`). The Cilium `v1.20.5` tuning guide states "BPF Host Routing is incompatible with Istio" and refers to `cilium/cilium#36022` (Istio Ambient Mode readiness probes). Istio Ambient Mode is Istio's sidecarless mesh mode that uses per-Node `ztunnel` Layer 4 (L4) proxies and optional L7 waypoint proxies. This lab runs Istio in gateway-only mode rather than Ambient Mode; the gateway stayed Ready and all benchmark requests succeeded.

## Module 1: Provision a Sidecarless eBPF-Powered Dataplane Cluster

Create a two-Node `kind` cluster (`agentic-steering`) with both the default Container Network Interface (CNI) plugin and `kube-proxy` disabled, and then install [Cilium](https://cilium.io/) `v1.20.5` with `kubeProxyReplacement=true`, `socketLB.enabled=true`, and the [Hubble](https://docs.cilium.io/en/stable/observability/hubble/) UI:

```bash
./scripts/create-cluster.sh
./scripts/install-cilium.sh
```

> [!NOTE]
> **eBPF Socket-Map vs. `socketLB`:** Earlier Cilium releases included the `--sockops-enable` (`sockmap`) TCP bypass, which upstream Cilium deprecated in v1.13 and removed in v1.14 (`cilium/cilium#23556`) because the feature was no longer maintained. This workshop runs Cilium with `kubeProxyReplacement=true` and cgroup eBPF socket-level load balancing (`socketLB`), which removes `kube-proxy` and its `iptables` service-chain rules. `socketLB` rewrites the Service address to a Pod address once per `connect()`, and the packets still travel through the TCP/IP stack, so it is not a like-for-like replacement for socket-map bypass. With the default settings, `cilium-dbg status` reports `Host: Legacy` routing and `IPTables` masquerading. With `CILIUM_BPF_MASQUERADE=true`, it reports `Host: BPF` routing and `BPF` masquerading. The workshop cluster does not run a socket-map bypass. The README describes a separate experiment that measured one.

Verify that `kube-proxy` is absent:

```bash
kubectl --context kind-agentic-steering -n kube-system get pods -l k8s-app=kube-proxy
```

Open the Hubble UI in a local browser at `http://127.0.0.1:18120` to inspect the flows across namespaces.

## Module 2: Install Kubernetes Gateway API, GAIE, and Envoy Control Plane

Install the pinned [Kubernetes Gateway API](https://gateway-api.sigs.k8s.io/) `v1.7.0` Custom Resource Definitions (CRDs), the [Gateway API Inference Extension (GAIE)](https://gateway-api-inference-extension.sigs.k8s.io/) `v1.6.2` `InferencePool` CRD (`inference.networking.k8s.io/v1`), and [Istio](https://istio.io/) `1.30.9` in **gateway-only mode** with `ENABLE_GATEWAY_API_INFERENCE_EXTENSION=true`:

```bash
./scripts/install-gateway.sh
```

In this configuration, `istiod` provisions a single shared Envoy gateway proxy Pod (`agent-gateway-istio`) for L7 routing. The workload Pods in `agent-swarm` remain without a sidecar (`istio-injection: disabled`).

## Module 3: Deploy the Multi-Agent Inference Pool and Dual Routes

Deploy the three-replica [llm-d-inference-sim](https://github.com/llm-d/llm-d-inference-sim) (`v1.1.0`) StatefulSet (`vllm-sim-0`, `vllm-sim-1`, `vllm-sim-2`), the [llm-d Router](https://github.com/llm-d/llm-d-router) Endpoint Picker (`EPP`, `v1.1.0`) with its `InferencePool`, both `HTTPRoute` objects, and the single-Pod `sidecar-compare` Deployment that is used for the memory accounting:

```bash
./scripts/deploy-swarm.sh
```

> [!NOTE]
> **`Gateway` Status on Local `kind`:** Without a LoadBalancer controller (such as MetalLB), `kubectl get gateway` reports `PROGRAMMED=False` (`AddressNotAssigned`) at the Gateway address level, even though the `http` listener is `Programmed=True` and traffic flows through `Service/agent-gateway-nodeport` (`30080 -> 18080`) from the workstation and through `Service/agent-gateway-istio` inside the cluster.

Confirm from the workstation that both routes return HTTP `200 OK` from the same shared Envoy gateway proxy on `http://127.0.0.1:18080`:

```bash
# Default Envoy L7 baseline (Kubernetes Service backend using Envoy LEAST_REQUEST)
curl -sS -i -X POST http://127.0.0.1:18080/v1/chat/completions \
  -H 'Host: static.swarm.local' \
  -H 'Content-Type: application/json' \
  -d '{"model":"Qwen/Qwen2.5-7B-Instruct","messages":[{"role":"user","content":"Check route"}],"max_tokens":8}'

# Dynamic queue-depth and KV-cache steering (GAIE InferencePool + llm-d EPP)
curl -sS -i -X POST http://127.0.0.1:18080/v1/chat/completions \
  -H 'Host: steered.swarm.local' \
  -H 'Content-Type: application/json' \
  -d '{"model":"Qwen/Qwen2.5-7B-Instruct","messages":[{"role":"user","content":"Check route"}],"max_tokens":8}'
```

The steered response carries `x-went-into-resp-headers: true`, which is a debugging header that the `llm-d` Endpoint Picker adds while it handles response headers over gRPC `ext_proc` (`pkg/epp/handlers/response.go` in `llm-d-router` `v1.1.0`). Its presence shows that the request passed through the Endpoint Picker. The `x-inference-pod` header appears on both routes and identifies the serving replica.

## Module 4: Deploy the In-Cluster Swarm Client and the Deadline Routes

Deploy the Deployment `swarm-client` and the two deadline routes. The swarm client is an idle Pod without a sidecar, placed on the worker Node next to the gateway proxy Pod. The demo and benchmark scripts pipe the swarm driver into this Pod, so the swarm agents open their connections from inside the cluster and call the gateway through its ClusterIP Service (`http://agent-gateway-istio.agent-swarm.svc.cluster.local`):

```bash
./scripts/deploy-swarm-client.sh
```

The deadline routes `static-deadline.swarm.local` and `steered-deadline.swarm.local` use the same two backends as the routes of Module 3. They differ only in the route timeout, which is `2s` on both instead of `120s`.

## Module 5: Verify the Sidecarless eBPF-Powered Dataplane From Inside the Cluster

Collect the evidence that the connections of the swarm client take the Cilium eBPF path:

```bash
./demo/check-ebpf-incluster.sh
```

The script sends four requests from the swarm client Pod and prints the following:

- **Cilium Status:** The number of `kube-proxy` Pods (`0`), and the `KubeProxyReplacement`, `Routing`, `Masquerading`, and `Socket LB` lines of the Cilium agent on the Node of the swarm client.
- **Socket Programs:** The cgroup programs `cil_sock4_connect` and `cil_sock4_getpeername`, which perform the translation at `connect()` time.
- **Socket Trace Events:** For each connection, a `pre-xlate-fwd` event with the ClusterIP of the gateway Service, followed by a `post-xlate-fwd` event with the address of the gateway Pod.
- **Connection Tracking:** Entries from the swarm client directly to the address of the gateway Pod, and `0` entries to the Service ClusterIP, proving that connect-time translation happened before any packet was created and bypassed `iptables` Network Address Translation (NAT).

> [!NOTE]
> **Visibility of the Socket Trace Events:** At the default monitor aggregation of Cilium (`medium`), the socket trace events are rate-limited to one per aggregation interval, so only a few of them appear. With `CILIUM_MONITOR_AGGREGATION=none`, every translation is reported. That setting makes every packet produce a trace event, so Hubble only reaches back a few seconds, and its effect on the measured latencies was not measured.

To save the output to a file, pass a path as the first argument:

```bash
./demo/check-ebpf-incluster.sh results/runs/local-incluster/ebpf-evidence.txt
```

## Module 6: Observe Dynamic Steering and Real Timeouts Under Saturation

Run the interactive live steering demonstration from the swarm client Pod. The script saturates `vllm-sim-0` with eight concurrent long-context requests (`max-num-seqs=4`, which drives both `vllm:num_requests_waiting` and `vllm:kv_cache_usage_perc` up), and then dispatches identical multi-agent bursts to `static.swarm.local` and `steered.swarm.local`:

```bash
./demo/show-steering-incluster.sh
```

The expected behavior is the following:

- **Default Envoy L7 (`static.swarm.local`, `LEAST_REQUEST`):** Tracks only the in-flight requests that are visible to that Envoy proxy. It remains blind to external load, backend waiting queues, and Key-Value (KV) cache occupancy on `vllm-sim-0`, which causes queueing delays and tail latency spikes.
- **Dynamic EPP Steering (`steered.swarm.local`):** Scrapes the live Prometheus metrics from all replicas, scores queue depth and KV-cache occupancy, and steers the incoming swarm traffic away from `vllm-sim-0` onto the idle replicas `vllm-sim-1` and `vllm-sim-2`.

Run the same demonstration on the deadline routes. The script prints the HTTP status counts of both routes:

```bash
./demo/show-steering-incluster.sh --deadline
```

On these routes, the gateway answers HTTP `504` when the route timeout of `2s` expires. A request that waits behind the queue of the saturated replica therefore fails on the baseline route, while the steered route avoids that replica. In the stored run, `17/72` requests on the baseline route returned HTTP `504`, against `0/72` on the steered route.

## Module 7: Run the In-Cluster Benchmark and Report

Run the three-round interleaved benchmark from the swarm client Pod. It covers balanced fanout, one saturated replica, two saturated replicas, three-stage multi-agent fanout-join pipelines, the two deadline scenarios, and container memory accounting:

```bash
./demo/bench-incluster.sh results/runs/local-incluster
```

The script also renders a zero-JavaScript HTML report for the run at `results/runs/local-incluster/report.html`, together with `summary.md` and `summary.json`. The committed `results/incluster-20261210/` stays unchanged. To render the report again from any in-cluster run directory:

```bash
python3 ./demo/report_incluster.py --in results/runs/local-incluster --out results/runs/local-incluster/report.html
```

## Module 8 (Optional): Measure the Context-Window Scenario

Deploy a second model pool whose two replicas have different context windows (`--max-model-len` of `1024` and `8192` tokens), a second Endpoint Picker with the `context-length-aware` plugin, and two routes over that pool. This step adds three Pods to the cluster:

```bash
./scripts/deploy-context-window.sh
```

Send long prompts, which fit only the larger replica, and short prompts, which fit both replicas, over `static-context.swarm.local` and `steered-context.swarm.local`:

```bash
./demo/bench-context-window.sh results/runs/local-incluster
```

The script writes `context_window_requests.csv` to the run directory and renders the report of Module 7 again, so that it includes this scenario. The expected behavior is the following:

- **Default Envoy L7 (`static-context.swarm.local`):** Sends a share of the long prompts to the replica with the smaller context window, which rejects them with HTTP `400`.
- **Dynamic EPP Steering (`steered-context.swarm.local`):** Sends every long prompt to the replica whose label `llm-d.ai/context-length-range` contains the estimated token count of the request.

> [!NOTE]
> **Static Labels:** The plugin reads a range that each Pod declares in a label. The scenario therefore shows the matching of a request to a suitable replica, and not the detection of a live saturation level.

## Module 9 (Optional): Benchmark Three-Endpoint Gateway API and Envoy Parallel Traffic

Measure the combined Sidecarless eBPF-Powered Dataplane and shared Envoy Gateway API path across three distinct L7 endpoints (`/catalog`, `/catalog/product?productId=42`, and `/catalog/menu/items`). The script temporarily deploys three `fortio` backend Services, a `fortio` client Pod, and the `HTTPRoute` `catalog-endpoints-route` behind `agent-gateway`, verifies L7 path routing and Cilium `socketLB` translation, benchmarks concurrency `1`, `8`, and `64` with keep-alive enabled and disabled plus a simultaneous mixed parallel burst (`3 x 8 = 24` concurrent connections), and removes its temporary Pods on exit:

```bash
./demo/bench-gateway-endpoints.sh results/runs/local-gateway-endpoints
```

The script prints the per-endpoint and combined parallel summary tables and writes `summary.md` and `runs.csv` to the output directory, leaving the committed `results/gateway-endpoints-20261210/` unchanged. In the stored run, keep-alive delivered `5,505 req/s` combined across all three endpoints against `2,645 req/s` without keep-alive (`2.08x` throughput gain) with `0` non-200 responses.

## Module 10 (Optional): Place the Apigee Emulator in Front of the Gateway

Start the Apigee Emulator container on the workstation, and deploy the Application Programming Interface (API) proxy with the gateway port of the lab cluster as its upstream:

```bash
./apigee/scripts/start.sh
UPSTREAM_PORT="${GATEWAY_HOST_PORT:-18080}" ./apigee/scripts/deploy.sh
```

Run the demonstration requests once:

```bash
./apigee/scripts/demo.sh
```

The expected behavior is the following:

- **Valid API Key:** The request returns HTTP `200`. The response names the consumer app that Apigee resolved, the request quota, the token count, and the replica that the Endpoint Picker chose.
- **No API Key:** Apigee rejects the request with HTTP `401` before it reaches the cluster.
- **Token Budget Used Up:** Apigee rejects the consumer app with HTTP `429` (`LLMTokenQuotaViolation`) once it has used its budget of `60` tokens per minute, while a second consumer app is still served.

When a previous run has already used the token budget of the current minute, the script waits for the next quota interval before its first step. Stop the emulator after the demo:

```bash
./apigee/scripts/stop.sh
```

> [!IMPORTANT]
> **Emulator Scope:** The Apigee documentation states that the emulator simulates an Apigee installation "for testing purposes" and that it "does not have identical functionality". This module shows where API management fits in front of the gateway. Apigee decides which consumer may call and how much, and the gateway with the Endpoint Picker still decides which replica answers. Refer to [apigee/README.md](apigee/README.md) for the policies and the limits.

## Module 11: Cleanup

Remove the cluster of the workshop without affecting other local `kind` clusters. The script deletes the cluster named by `CLUSTER_NAME`, which is `agentic-steering` by default:

```bash
./cleanup.sh
```

> [!NOTE]
> **Earlier Variant with a Workstation Client:** The original scripts `./demo/check-ebpf.sh`, `./demo/show-steering.sh`, and `./demo/bench-all.sh` run the swarm client on the workstation and enter the cluster through the gateway `NodePort`. They remain available, and `python3 ./demo/report.py` renders their reports. On that path, `socketLB` is not on the request path.
