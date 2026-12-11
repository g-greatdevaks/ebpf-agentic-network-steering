# eBPF-Powered Agentic Network Steering: Dynamic L7 Traffic Allocation for Multi-Agent Swarms

<div align="center">
  <img src="https://img.shields.io/badge/Cilium-v1.20.5-blue?logo=cilium&logoColor=white" alt="Cilium version" />
  <img src="https://img.shields.io/badge/Gateway%20API-v1.7.0-blue?logo=kubernetes&logoColor=white" alt="Kubernetes Gateway API version" />
  <img src="https://img.shields.io/badge/GAIE-v1.6.2-blue?logo=kubernetes&logoColor=white" alt="Gateway API Inference Extension version" />
  <img src="https://img.shields.io/badge/Istio-1.30.9-blue?logo=istio&logoColor=white" alt="Istio version" />
  <img src="https://img.shields.io/badge/llm--d%20Router-v1.1.0-blue" alt="llm-d Router version" />
  <img src="https://img.shields.io/badge/License-Apache%202.0-green" alt="License" />
</div>

This repository contains the code and lab material for the talk titled "eBPF-Powered Agentic Network Steering: Dynamic L7 Traffic Allocation for Multi-Agent Swarms", which got presented at The Linux Foundation's [ONE Summit Japan 2026](https://events.linuxfoundation.org/open-networking-edge-summit-japan/). The talk demonstrates how the Layer 7 (L7) traffic of multi-agent Artificial Intelligence (AI) swarms can be steered away from saturated model replicas using live queue depth and Key-Value (KV) cache metrics, without per-Pod sidecar proxies and without any custom proxy code.

The lab runs on a two-Node [kind](https://kind.sigs.k8s.io/) cluster. [Cilium](https://cilium.io/) replaces `kube-proxy` with its [eBPF](https://ebpf.io/what-is-ebpf/) (extended Berkeley Packet Filter) dataplane, a single shared Envoy gateway proxy (Deployment) handles the L7 routing, and the [llm-d Router](https://github.com/llm-d/llm-d-router) Endpoint Picker (EPP) selects a model replica for every request. The swarm agents run in a Pod inside the cluster and call the gateway through its Kubernetes Service, so every measured request is Pod-to-Pod traffic on the sidecarless path.

The repository also includes the benchmarks that compare this model-aware steering against the default `LEAST_REQUEST` load balancing of Envoy on the same gateway. The benchmarks cover latency, real timeouts, and requests that exceed the context window of a replica. A separate experiment measures what the eBPF layer does and does not buy on a hop between two Pods of the same Node, and an optional demo places an Apigee Application Programming Interface (API) proxy, run in the Apigee Emulator, in front of the gateway.

**Talk Details**

- **Event:** [ONE Summit Japan](https://events.linuxfoundation.org/open-networking-edge-summit-japan/) (The Linux Foundation), Tokyo, Japan, December 10–11, 2026, #ONESummit
- **Session:** eBPF-Powered Agentic Network Steering: Dynamic L7 Traffic Allocation for Multi-Agent Swarms
- **Speakers:** Anmol Krishan Sachdeva and Ayo Salawu

---

## 🎯 Core Objectives

This lab is designed to demonstrate model-aware L7 traffic steering for multi-agent swarms on a sidecarless Kubernetes dataplane. It also shows, with measurements, what the steering and the eBPF layer change and what they do not:

- **Demonstrate the Sidecarless eBPF-Powered Dataplane on the Swarm's Path:** Run the swarm agents as a Pod inside the cluster, with Cilium `kubeProxyReplacement=true` and cgroup socket-level load balancing (`socketLB`), with no `kube-proxy` and no sidecar container in the workload Pods, and show the translation of its connections with socket trace events.
- **Steer by Model State:** Route every request through a Gateway API Inference Extension (GAIE) `InferencePool` and the llm-d EPP, which scores queue depth, KV-cache usage, and prefix affinity of every replica.
- **Measure Against the Default Envoy Load Balancing:** Compare latency, latency threshold breaches, HTTP `504` timeouts, stalled pipelines, and context-window rejections (HTTP `400`) on two routes of the same gateway, in three interleaved rounds.
- **Measure the eBPF Layer on a Same-Node Hop:** Compare Cilium with `kindnet` and `kube-proxy` on one hop between two Pods of the same Node, and measure a socket-map bypass separately, across payload sizes and for streamed traffic.
- **Account for Memory:** Compare the memory of a per-Pod Envoy sidecar with the memory of the shared gateway proxy and the shared EPP.
- **Show Where Apigee Fits:** Place an Apigee API proxy, run in the Apigee Emulator, in front of the gateway, to separate API management (which consumer may call, and how much) from model-aware steering (which replica answers).
- **State the Limits:** Outline the simulator scope, the single worker Node, the measured architectural trade-offs, and the run-to-run variation.

---

## 📅 Talk Agenda

| Slides | Focus |
| :-- | :-- |
| **Slides 1–4** | Cover, Speakers, Session Disclaimers and Scope, and Agenda |
| **Slides 5–8** | **Multi-Agent Swarms and the Problem:** what a swarm, model replica, and swarm path are; fanout-join stalls and straggler math; why default L7 load balancing and Kubernetes Event-Driven Autoscaling (KEDA) fall short alongside the model-aware routing ecosystem; per-Pod sidecar memory cost |
| **Slides 9–11** | **Sidecarless eBPF-Powered Dataplane:** unified two-layer blueprint (independent modular layers); Layer 1 eBPF packet flow, masquerading, connection-tracking proof, and Hubble; measured eBPF, socket-map bypass, and three-endpoint Gateway API and Envoy parallel results |
| **Slide 12** | **Model-Aware L7 Steering:** side-by-side flow comparison (default Envoy `LEAST_REQUEST` vs. GAIE `InferencePool` and llm-d EPP) |
| **Slides 13–16** | **Live Demos and Measured Results:** Demo 1 (eBPF and Hubble User Interface (UI) walkthrough), Demo 2 (saturation, steering, and timeouts), latency results, and timeouts, stalled pipelines, and context-window results |
| **Slides 17–18** | **API Management Layer:** north-south access control, consumer identity, and token quotas alongside inference routing; why separate from Envoy, Gateway Extension (`ext_proc`) vs. Front Proxy patterns, and Live Demo 3 |
| **Slides 19–22** | Key Takeaways and Scope, Closing and Q&A, Appendix A (Memory Footprint and Open-Source Stack), and Appendix B (Dataplane and Multi-Endpoint Gateway Measurements in Detail) |

The deck contains 22 slides: 20 talk slides and 2 appendix slides.

---

## 📖 Tech Stack Primer

This section outlines the core concepts and building blocks used in this lab for readers of all experience levels:

### 🤖 Multi-Agent Swarm, Model Replica, and Swarm Path

A **multi-agent swarm** is a coordinated group of specialized AI agents (in this lab, a planner, three parallel workers, and a synthesizer) that break one user task into multiple concurrent and sequential inference calls. A **model replica** is one independent Pod serving a copy of the same model, with its own waiting queue, compute capacity, and KV cache. The **swarm path** is the in-cluster network path that every agent request follows from the swarm client Pod, through the Kubernetes Service and the Sidecarless eBPF-Powered Dataplane, into the shared Envoy gateway proxy, and out to the selected model replica Pod.

### 🐝 Cilium and Hubble (Sidecarless eBPF-Powered Dataplane)

[Cilium](https://cilium.io/) is the Container Network Interface (CNI) plugin that provides the **Sidecarless eBPF-Powered Dataplane** of the lab cluster. The kind cluster is created without a default CNI and without `kube-proxy` ([`cluster/kind-config.yaml`](cluster/kind-config.yaml)), and Cilium is installed with the following settings ([`scripts/install-cilium.sh`](scripts/install-cilium.sh)):

- **`kubeProxyReplacement=true`:** Cilium handles Kubernetes Services with eBPF service maps, so the cluster runs without `kube-proxy` and without its `iptables` service-chain rules (`KUBE-SERVICES`).
- **`socketLB.enabled=true`:** Socket-level load balancing rewrites the destination of a connection from the Service ClusterIP address to the address of a backend Pod. It acts once per connection, inside the `connect()` system call, for connections opened by Pods and by the Node. Because translation happens before any packet is created, the connection-tracking (CT) table records entries to the backend Pod IP and zero entries to the ClusterIP, bypassing `iptables` Network Address Translation (NAT). The packets of the connection are still built and delivered by the Transmission Control Protocol / Internet Protocol (TCP/IP) stack.
- **eBPF Masquerading and eBPF Host Routing (`bpf.masquerade=true`, Optional):** Masquerading rewrites Pod source IP addresses to the Node IP address for traffic leaving the Node. Setting `bpf.masquerade=true` alongside `kubeProxyReplacement=true` replaces `iptables` Source Network Address Translation (SNAT) with eBPF masquerading and unlocks eBPF host routing (`Host: BPF` in `cilium-dbg status`), where Cilium moves a packet from one Pod's virtual Ethernet device directly to the peer's with `bpf_redirect_peer()` instead of passing through host routing and netfilter. The default lab leaves this off; the measured runs enable it through `CILIUM_BPF_MASQUERADE=true`.
- **[Hubble](https://docs.cilium.io/en/stable/observability/hubble/):** Provides kernel-level flow visibility. The lab exposes the Hubble UI at `http://127.0.0.1:18120`.

> [!NOTE]
> **Socket-Map Evolution:** Upstream Cilium deprecated `--sockops-enable` (`sockmap`) in v1.13 and removed it in v1.14 ([cilium/cilium#23556](https://github.com/cilium/cilium/issues/23556)) because the feature was no longer maintained. That option was a socket-map bypass: a `sockops` program and an `sk_msg` program that place the bytes of a `sendmsg()` call directly on the receive queue of the peer socket on the same Node, which is the only one of these mechanisms that skips the TCP/IP stack for the payload. Cilium `v1.20.5` does not provide it. This lab runs Cilium eBPF `kubeProxyReplacement` with cgroup socket-level load balancing (`socketLB`) instead, which translates the Service address once per `connect()` and leaves the packets on the TCP/IP stack. `socketLB` is not a like-for-like replacement for socket-map bypass. A socket-map bypass was measured separately, with the open-source agent of the authors' [ebpf-driven-dlp](https://github.com/g-greatdevaks/ebpf-driven-dlp) project, and the lab cluster does not run it. Refer to the **eBPF Layer on a Same-Node Hop** section for the results.

### 🚪 Kubernetes Gateway API and GAIE

- **[Kubernetes Gateway API](https://gateway-api.sigs.k8s.io/):** Provides the `Gateway`, the `GatewayClass`, and the `HTTPRoute` objects of the lab ([`manifests/gateway/`](manifests/gateway/)). The two default routes carry `timeouts.request: 120s`, and the two deadline routes carry `timeouts.request: 2s`.
- **[Gateway API Inference Extension (GAIE)](https://gateway-api-inference-extension.sigs.k8s.io/):** Provides the `InferencePool` resource (`inference.networking.k8s.io/v1`), the `InferenceObjective` resource for request priority and criticality policies, and the `ext_proc` contract through which the gateway proxy asks an endpoint picker which replica should serve a request.

### 🧩 Istio in Gateway-Only Mode

[Istio](https://istio.io/) is installed with `ENABLE_GATEWAY_API_INFERENCE_EXTENSION=true` ([`scripts/install-gateway.sh`](scripts/install-gateway.sh)). In this lab, `istiod` provisions a single shared Envoy gateway proxy Pod (`agent-gateway-istio`) for L7 routing. The namespace `agent-swarm` carries the label `istio-injection: disabled`, so its workload Pods, including the swarm client Pod, run without a sidecar.

### 🧠 llm-d Router Endpoint Picker (EPP)

The [llm-d Router](https://github.com/llm-d/llm-d-router) EPP is the model-aware part of the lab. It scrapes the `/metrics` endpoint of every model replica and scores each replica on queue depth (`queue-scorer`), KV-cache usage (`kv-cache-utilization-scorer`), and prefix affinity (`prefix-cache-scorer`). The gateway proxy calls it for every request on the steered route over gRPC `ext_proc`.

The default configuration of the EPP contains no plugin that looks at the context window of a replica. llm-d Router `v1.1.0` ships a plugin of type `context-length-aware` for this purpose. The plugin compares the estimated token count of a request with the range that each Pod declares in the label `llm-d.ai/context-length-range`, and with `enableFiltering: true` it removes the Pods whose range does not contain the request. The lab uses it in an optional second pool ([`manifests/context-window/`](manifests/context-window/)). The ranges are static labels, so the plugin matches a request to a suitable replica and does not detect a live, changing saturation level.

### 🔑 API Management Layer and Apigee

**Why Add API Management on Top of Envoy:** Envoy and Kubernetes Gateway API handle transport, Transport Layer Security (TLS) termination, and request routing, not enterprise API products, developer portals, consumer application credentials, monetization, cross-team token budgets, or prompt security (such as Model Armor). Conversely, Apigee cannot replace the llm-d EPP because Apigee does not scrape live vLLM queue depth or KV-cache utilization metrics from model replicas. The two layers answer separate questions and complement each other: API management decides which consumer may call and how much budget it has, while the gateway and EPP decide which model replica answers.

**Integration Patterns to Consider for Production vs. the Local Lab Pattern:**

1. **Gateway Extension (`ext_proc` on the same shared Envoy proxy, can be considered for production, not run in this lab):**
   - **Apigee X (General Availability (GA), September 2025):** Attaches to Google Kubernetes Engine (GKE) Inference Gateway (GKE `1.34+`, single-cluster only; [concepts page](https://docs.cloud.google.com/kubernetes-engine/docs/concepts/about-gke-inference-gateway) and [how-to page](https://docs.cloud.google.com/kubernetes-engine/docs/how-to/customize-gke-inference-gateway-configurations)) via `ApigeeBackendService` and `GCPTrafficExtension` (`networking.gke.io/v1`) as an `ext_proc` callout alongside the llm-d EPP, with optional Model Armor prompt security chained in the same `GCPTrafficExtension`. The documented Apigee `GCPTrafficExtension` sample subscribes to `RequestHeaders`, `ResponseHeaders`, and `ResponseBody` (`RequestBody` can be added when body inspection is needed), with `timeout: 1s` and `failOpen: false`.
   - **Apigee hybrid (Preview, hybrid `1.15.0+`):** Runtime Pods run in-cluster (GKE, Amazon Elastic Kubernetes Service (EKS), or Azure Kubernetes Service (AKS)) and attach via `APIMExtensionPolicy` against a `gatewayClassName: istio` Gateway, keeping traffic on the cluster's eBPF dataplane.
2. **Front Proxy (Lab Demo Pattern):** The optional demo in [`apigee/`](apigee/) runs an Apigee API proxy in the [Apigee Emulator](https://docs.cloud.google.com/apigee/docs/api-platform/local-development/vscode/manage-apigee-emulator) as a separate hop in front of `agent-gateway` to demonstrate live `VerifyAPIKey`, `Quota`, and `LLMTokenQuota` policies without a Google Cloud project. The Apigee documentation states that the emulator simulates an Apigee installation "for testing purposes" and that it "does not have identical functionality", so the demo illustrates where API management fits in the request path rather than production latency, scale, or availability.

**Open-Source Equivalents:** Every managed Google Cloud component shown in Pattern A has a CNCF / open-source counterpart: GKE Inference Gateway corresponds to Kubernetes Gateway API + GAIE + llm-d Router (used directly in this lab); Apigee corresponds to Envoy Gateway with Envoy `ext_authz` / `ext_proc` (or CNCF Kuadrant); and Model Armor corresponds to open-source prompt guardrails such as NeMo Guardrails, LLM Guard, or kernel eBPF DLP.

### 🧱 llm-d-inference-sim, kind, and fortio

- **[llm-d-inference-sim](https://github.com/llm-d/llm-d-inference-sim):** Serves as the model backend. It is an open-source, CPU-only, OpenAI-compatible vLLM simulator that models prefill and decode latency, a bounded KV cache, and waiting queues, and exposes real vLLM Prometheus metrics (`vllm:num_requests_waiting`, `vllm:kv_cache_usage_perc`) for deterministic testing without Graphics Processing Units (GPUs). The lab runs three replicas (StatefulSet `vllm-sim`), each with `max-num-seqs=4` and a KV cache of 256 blocks ([`manifests/inference/vllm-sim-deployment.yaml`](manifests/inference/vllm-sim-deployment.yaml)).
- **[kind](https://kind.sigs.k8s.io/):** Runs the cluster `agentic-steering` with one control-plane Node and one worker Node labeled `tier=agent-pool`.
- **[fortio](https://fortio.org/):** Serves as the load generator and the echo server of the separate dataplane experiment ([`experiments/dataplane/`](experiments/dataplane/)) and the optional three-endpoint Gateway API benchmark ([`demo/bench-gateway-endpoints.sh`](demo/bench-gateway-endpoints.sh)).

---

## ⚖️ Default Envoy Load Balancing vs. Model-Aware Steering

Multi-agent AI swarms generate non-deterministic, high-fanout L7 traffic inside Kubernetes clusters. This section outlines the two routing approaches that the lab compares, and the reason the difference matters for swarms.

### Default Envoy Load Balancing

Standard L7 load balancers, including the default `LEAST_REQUEST` policy of Envoy, only track the in-flight connections that are visible to a single proxy instance. They have no visibility into the inference queue depth of a backend (`vllm:num_requests_waiting`), its KV-cache saturation (`vllm:kv_cache_usage_perc`), or load that reaches the backend from elsewhere. In the lab, this is the route `static.swarm.local`, which points to a Kubernetes Service.

### Model-Aware Steering

On the route `steered.swarm.local`, the gateway proxy delegates the choice of the replica to the llm-d EPP through a GAIE `InferencePool`. Unlike the default load balancing, the EPP reads the live metrics of all replicas and steers requests away from a replica whose queue or KV cache is saturated.

### Why Not Just Autoscale With KEDA?

Kubernetes Event-Driven Autoscaling (KEDA) scales Pod replica counts horizontally (including scaling to and from zero) over seconds to minutes through the Kubernetes External Metrics API, and it does not modify Cilium or per-request L7 routing. Model-aware L7 steering makes a per-request decision in milliseconds across the replicas that are already running while horizontal autoscaling catches up. The two complement each other: steering absorbs sudden fanout bursts and hot queues immediately, while autoscaling adjusts total fleet capacity over longer demand shifts.

### Model-Aware Routing Ecosystem

GAIE (`InferencePool` and `InferenceObjective`) with the `llm-d` Router EPP sits alongside open-source model-aware routing peers such as vLLM AIBrix, SGLang Router, and vLLM Semantic Router. GAIE standardizes the Kubernetes Gateway API contract (`ext_proc` between the gateway proxy and an endpoint picker) so the same routing API works across compliant Gateway implementations without custom proxy forks.

### Per-Pod Sidecars vs. a Shared Gateway

Traditional per-Pod sidecar proxies add memory to every agent Pod and every model Pod, so the total grows linearly with the number of Pods. The lab instead uses one shared gateway proxy and one shared EPP, and it keeps the workload Pods without a sidecar. In the measurements below, an idle `istio-proxy` sidecar held `33.3 MiB` in its Pod, while the workload Pods of the lab carry no proxy memory.

### The Risk: Fanout-Join Amplification

A swarm pipeline in the lab has three stages: one planner call, three parallel worker calls, and one synthesizer call. Any single parallel worker that reaches a saturated replica stalls the entire pipeline. Under uniform selection across three replicas with one saturated replica, the probability that at least one of the three parallel workers reaches it is `1 - (2/3)^3 = 70.4%`.

### How a Saturated or Unsuitable Replica Shows Up

The lab measures three ways in which a wrong choice of replica reaches the caller:

- **Latency Growth:** On the default routes (`timeouts.request: 120s`), a request that reaches a saturated replica waits in its queue and returns HTTP `200` late.
- **Timeouts and Stalled Pipelines:** On the deadline routes (`timeouts.request: 2s` on both routes), the same request ends with HTTP `504` from the gateway, and a pipeline whose call fails twice does not start its later stages.
- **Context-Window Rejections:** In the optional second pool, a prompt that is longer than the context window of a replica (`max-model-len`) ends with HTTP `400` from that replica.

---

## 📐 Architectural Topology

### 0. Per-Pod Sidecar Pattern (Removed) vs. Sidecarless Pattern (Used in This Lab)

In a traditional Kubernetes service mesh (such as classic Istio sidecar mode), an `istio-proxy` (Envoy) sidecar container is injected into **every** workload Pod (both the calling agent Pods and every model replica Pod), and Pod-level `iptables` rules redirect traffic through two proxy hops per call. This lab removes those per-Pod sidecars completely, relying on Cilium eBPF once per Node in the Linux kernel and a single shared Envoy gateway + llm-d EPP for the pool:

```text
  TRADITIONAL: Per-Pod Sidecar Pattern (Removed)
  +-------------------------+                   +-----------------------------+
  | Pod: swarm-client       |                   | Pod: vllm-sim-0..2 (x3)     |
  |  [ Agent container   ]  |                   |  [ Model container       ]  |
  |           |             |                   |             ^               |
  |           v (iptables)  |                   |             | (iptables)    |
  |  [ istio-proxy 33 MiB] -+--- 2 proxy hops ->+- [ istio-proxy 33 MiB each] |
  +-------------------------+                   +-----------------------------+
  (Every Pod pays ~33.3 MiB idle proxy RAM -> 100 Pods = 3.25 GiB baseline)

  THIS LAB: Sidecarless eBPF + One Shared Gateway
  +-------------------+      +--------------------------+      +---------------------+
  | Pod: swarm-client | ---> | One Shared Envoy + EPP   | ---> | Pods: vllm-sim-0..2 |
  | 1 container (0MiB)|      | (36.8 MiB + 28.9 MiB)    |      | 1 container (0 MiB) |
  +-------------------+      +--------------------------+      +---------------------+
  ========================= Linux Kernel: Cilium eBPF ================================
         (1 cilium-agent per Node, 159.7 MiB mean RSS; 0 kube-proxy, 0 sidecars)
```

### 1. Swarm Request Path Inside the Cluster

This diagram illustrates the request path of the lab. The swarm client Pod, the Envoy gateway proxy Pod, the EPP, and the three model replicas run on the same worker Node. Both routes share the same gateway proxy and the same three model replicas, and they differ only in how the replica is chosen:

```text
  Pod swarm-client: Multi-Agent Swarm (Planner -> 3 Parallel Workers -> Synthesizer), no sidecar
                                |
                                |  connect() to Service agent-gateway-istio (ClusterIP, port 80)
                                v  (Cilium socketLB: ClusterIP -> gateway Pod IP, once per connect(); zero kube-proxy)
                  +-----------------------------+
                  |  Shared Envoy Proxy Pod     |  (Kubernetes Gateway API v1.7.0 / Istio 1.30.9 gateway-only)
                  +--------------+--------------+
                                 |
           +---------------------+---------------------+
           | Host: static.swarm.local                  | Host: steered.swarm.local
           v (K8s Service: Default Envoy LEAST_REQUEST) v (GAIE v1.6.2 InferencePool + gRPC ext_proc)
           |                                    +------+------------------------------+
           |                                    | llm-d Endpoint Picker (EPP v1.1.0)  |
           |                                    |  - queue-scorer                     |
           |                                    |  - kv-cache-utilization-scorer      |
           |                                    |  - prefix-cache-scorer              |
           |                                    +------+------------------------------+
           |                                           | scrapes /metrics (running, waiting, kv_cache)
           +---------------------+---------------------+
                                 |
                                 v  (Replicas reached by Pod IP; sidecarless Pods in agent-swarm: no proxy memory per Pod)
            +--------------------+--------------------+--------------------+
            |   vllm-sim-0       |   vllm-sim-1       |   vllm-sim-2       |
            | (max-num-seqs=4,   | (max-num-seqs=4,   | (max-num-seqs=4,   |
            |  kv-cache=256 blk) |  kv-cache=256 blk) |  kv-cache=256 blk) |
            +--------------------+--------------------+--------------------+
```

The deadline routes `static-deadline.swarm.local` and `steered-deadline.swarm.local` use the same two backends and differ from the routes in the diagram only in the route timeout (`2s` instead of `120s`).

> [!IMPORTANT]
> **Measured Path and eBPF Scope:** The swarm client in the demos and benchmarks runs in the Pod `swarm-client`, on the same worker Node as the Envoy gateway proxy Pod. It calls the gateway through the ClusterIP Service `agent-gateway-istio`, so `socketLB` translates the Service address to the address of the gateway Pod once per `connect()`, and the gateway proxy connects directly to the Pod IP addresses of the replicas. The stored evidence shows this translation for every traced connection, and it shows `Host: BPF` routing on the measured cluster. The lab benchmark does not isolate the latency of the eBPF layer. That latency was measured in a separate experiment on single-Node kind clusters ([`experiments/dataplane/RESULTS.md`](experiments/dataplane/RESULTS.md)), where Cilium was not faster than `kindnet` with `kube-proxy` on the same-Node hop. The socket-map bypass of that experiment is not part of the lab cluster.

### 2. Apigee in Front of the Gateway (Optional Front Proxy Lab Pattern)

This diagram illustrates the optional Front Proxy lab demo path with API management in front of the gateway. The Apigee API proxy runs in the Apigee Emulator container on the workstation as a separate hop in front of `agent-gateway`. It decides which consumer may call and how much, and the gateway with the EPP still decides which replica answers. For production deployments, prefer the Gateway Extension (`ext_proc`) pattern on the same shared Envoy proxy (Apigee X via `ApigeeBackendService` and `GCPTrafficExtension` on GKE Inference Gateway, or Apigee hybrid `1.15.0+` via `APIMExtensionPolicy` on an Istio Gateway), as detailed in the Tech Stack Primer:

```text
  Client on the workstation (curl with header x-api-key)
                |
                v  http://127.0.0.1:19998/v1
  +----------------------------------------------+
  |  Apigee Emulator container                   |  North-south API management:
  |  API proxy swarm-inference                   |  which consumer may call, and how much
  |  (VerifyAPIKey, PromptTokenLimit, Quota,     |
  |   LLMTokenQuota)                             |
  +----------------------+-----------------------+
                         |
                         v  gateway host port (18080 by default), Host: steered.swarm.local, API key removed
  +----------------------------------------------+
  |  Shared Envoy Proxy Pod                      |  East-west model-aware steering:
  +----------------------+-----------------------+  which replica answers
                         |
                         v  gRPC ext_proc
            llm-d Endpoint Picker (EPP)
                         |
                         v
        vllm-sim-0  /  vllm-sim-1  /  vllm-sim-2
```

In this path, the request enters the cluster from the workstation through the `NodePort` of the gateway, so `socketLB` is not on it. The steered route and the gateway configuration are unchanged. Refer to [`apigee/README.md`](apigee/README.md) for the policies, the observed output, and the limits of the emulator.

---

## 🛠️ Prerequisites, Version Matrix, and Setup Paths

This section details the system requirements, the version matrix, and the setup paths.

### 💻 Host Support

Every measurement in this repository was taken on one Linux workstation (`x86_64`, 16 CPUs, kernel `7.1.6`). Other operating systems and architectures have not been tested.

### 🚀 Setup Path Options

The lab environment can be bootstrapped using one of two methods:

#### Path A: Dev Container

This path runs the tools inside a container defined in [`.devcontainer/devcontainer.json`](.devcontainer/devcontainer.json), with its own Docker daemon, kubectl, Helm, Python 3.12, and kind `v0.33.0`.

- **Requirements:** Docker Engine, and VS Code with the [Dev Containers extension](https://marketplace.visualstudio.com/items?itemName=ms-vscode-remote.remote-containers) installed.
- **Status:** This path has not been tested end to end. The lab was verified on a local Linux workstation (Path B).
- **Instructions:**

1. Open the repository folder in VS Code.
2. Open the Command Palette and execute `Dev Containers: Reopen in Container`. The container runs `./scripts/preflight.sh` once it is created and prints the result.
3. Run `./setup.sh`, and then proceed to the **Interactive Execution Playbook** section.

#### Path B: Local Linux Workstation (Tested)

This path uses the tools installed directly on the host. Every measurement in this repository was taken on this path.

- **Requirements:** The tools listed below. The `./scripts/preflight.sh` script checks that each of them is available and that the Docker daemon is reachable.

### 📋 Tool Requirements

| Tool | Requirement | Purpose |
| :-- | :-- | :-- |
| **Docker** | running daemon | Runs the kind Nodes and, for the optional Apigee demo, the Apigee Emulator container |
| **kind** | installed | Creates the local cluster `agentic-steering` |
| **kubectl** | installed | Kubernetes command-line client |
| **Helm** | `v3.14+` with Open Container Initiative (OCI) chart support | Installs Cilium, Istio, and the llm-d EPP |
| **Python** | `v3.10+`, standard library only | Benchmark driver, report, and slide tooling |
| **curl** | installed | Route checks and the Apigee demo |

The optional Apigee demo pulls the image `gcr.io/apigee-release/hybrid/apigee-emulator:2.0.4` (about 1.2 GB), and the Apigee release notes for that version state that the container "needs at least 3.5 GB of memory". Refer to [`apigee/README.md`](apigee/README.md) for details.

### ⚙️ Default Cluster and Measured Cluster

The scripts read their settings from environment variables with defaults in [`scripts/lib.sh`](scripts/lib.sh). The two configurations below differ only in these variables:

- **Default Cluster:** Without any variable set, `./setup.sh` creates the cluster `agentic-steering`, publishes the gateway on `http://127.0.0.1:18080` and the Hubble UI on `http://127.0.0.1:18120`, and installs Cilium with the settings listed in the Tech Stack Primer. In this configuration, `cilium-dbg status` reports `Host: Legacy` routing and `IPTables` masquerading, as recorded for the same datapath values in sections 7.2 and 11.7 of [`experiments/dataplane/RESULTS.md`](experiments/dataplane/RESULTS.md).
- **Measured Cluster:** The dataset quoted in this document was taken on the cluster `agentic-steering-v2`, which was built by the same scripts with the variables listed in [`results/incluster-20261210/README.md`](results/incluster-20261210/README.md). A second cluster name and a second pair of host ports allow it to run next to the default cluster.

| Variable | Default | Measured Runs | Effect |
| :-- | :-- | :-- | :-- |
| `CLUSTER_NAME` | `agentic-steering` | `agentic-steering-v2` | Name of the kind cluster and of the kubectl context (`kind-<name>`) |
| `GATEWAY_HOST_PORT` | `18080` | `28080` | Host port of the gateway `NodePort` |
| `HUBBLE_UI_HOST_PORT` | `18120` | `28120` | Host port of the Hubble UI |
| `CILIUM_BPF_MASQUERADE` | `false` | `true` | Sets the Helm value `bpf.masquerade=true`, the precondition for eBPF host routing (`Host: BPF`) |
| `CILIUM_MONITOR_AGGREGATION` | empty (chart default `medium`) | `none` | Sets the Helm value `bpf.monitorAggregation=none`, so that every socket trace event is reported |

Export the variables before running any script of the lab to reproduce the measured configuration:

```bash
export CLUSTER_NAME=agentic-steering-v2 GATEWAY_HOST_PORT=28080 HUBBLE_UI_HOST_PORT=28120
export CILIUM_BPF_MASQUERADE=true CILIUM_MONITOR_AGGREGATION=none
```

> [!NOTE]
> **Why Monitor Aggregation Is Set to `none`:** At the chart default (`medium`), Cilium emits only the connect-initiated socket trace events and rate-limits them to one per aggregation interval (`bpf/lib/trace_sock.h` in Cilium `v1.20.5`), so most translations of a burst are not reported. With `none`, every `pre-xlate-fwd` and `post-xlate-fwd` event of the swarm client is visible. The setting also makes every packet produce a trace event. Hubble reported about 750 flows per second and a full ring buffer of 4,095 flows while the evidence was captured, so it only reaches back a few seconds on the measured cluster. The effect of this setting on the measured latencies was not measured.

> [!WARNING]
> **eBPF Host Routing and Istio:** The Cilium `v1.20.5` tuning guide (`Documentation/operations/performance/tuning.rst`) states "BPF Host Routing is incompatible with Istio" and refers to [cilium/cilium#36022](https://github.com/cilium/cilium/issues/36022), which is titled "Incompatibility between Istio ambient mode readiness probes and Cilium eBPF Routing". Istio Ambient Mode is Istio's sidecarless mesh mode that uses per-Node `ztunnel` Layer 4 (L4) proxies and optional L7 waypoint proxies. This lab runs Istio in gateway-only mode rather than Ambient Mode; the gateway stayed Ready and all benchmark requests succeeded. A separate request to the sidecar-injected comparison Pod also returned HTTP `200` with `server: istio-envoy`.

### 📌 Pinned Open-Source Stack

The table lists the versions that the lab was run with. The versions of the cluster stack are pinned in [`scripts/lib.sh`](scripts/lib.sh), and the last three rows name the file that pins them:

| Layer | Project | Pinned Version | Role |
| --- | --- | --- | --- |
| Kernel eBPF Dataplane | [Cilium](https://cilium.io/) | `v1.20.5` | `kubeProxyReplacement=true`, cgroup `socketLB`, and optional eBPF host routing |
| eBPF Observability | [Hubble](https://docs.cilium.io/en/stable/observability/hubble/) | `v1.20.5` | Kernel-level flow visibility and Hubble UI (`http://127.0.0.1:18120`) |
| Gateway Specification | [Kubernetes Gateway API](https://gateway-api.sigs.k8s.io/) | `v1.7.0` | `Gateway`, `GatewayClass`, and `HTTPRoute` definitions |
| Inference Routing CRD | [Gateway API Inference Extension (GAIE)](https://gateway-api-inference-extension.sigs.k8s.io/) | `v1.6.2` | `InferencePool` (`inference.networking.k8s.io/v1`) and `ext_proc` contract |
| Shared Envoy Proxy | [Istio](https://istio.io/) (gateway-only) | `1.30.9` | Provisions single shared Envoy gateway proxy Pod (`ENABLE_GATEWAY_API_INFERENCE_EXTENSION=true`); zero sidecars in `agent-swarm` |
| Model-Aware Scorer | [llm-d Router (EPP)](https://github.com/llm-d/llm-d-router) | `v1.1.0` | Endpoint Picker scoring live queue depth, KV-cache usage, and prefix affinity; optional `context-length-aware` plugin |
| Inference Backend | [llm-d-inference-sim](https://github.com/llm-d/llm-d-inference-sim) | `v1.1.0` | CPU-reproducible OpenAI-compatible vLLM simulator exposing real Prometheus metrics |
| Swarm Client | Python container image | `3.13.18-alpine3.24` | Idle Pod that the benchmark driver runs in ([`manifests/swarm/swarm-client.yaml`](manifests/swarm/swarm-client.yaml)) |
| API Management (Optional) | [Apigee Emulator](https://docs.cloud.google.com/apigee/docs/api-platform/local-development/vscode/manage-apigee-emulator) | `2.0.4`, with digest | Runs the API proxy of the optional demo ([`apigee/scripts/lib.sh`](apigee/scripts/lib.sh)) |
| Dataplane Experiment | [fortio](https://fortio.org/) | `1.77.0`, with digest | Load generator and echo server of the separate experiment ([`experiments/dataplane/manifests/fortio.yaml`](experiments/dataplane/manifests/fortio.yaml)) |

### 🔗 Dependency Tree

This section outlines how the components of the lab depend on each other:

- **Docker:** Required by kind and by the Apigee Emulator container.
- **kind Cluster `agentic-steering`:** Depends on Docker. The cluster is created without a default CNI and without `kube-proxy`.
- **Cilium:** Depends on the cluster. It is installed before every other component, because the cluster has no other CNI.
- **Gateway API and GAIE Custom Resource Definitions (CRDs):** Required by the Istio gateway and by the `InferencePool`.
- **Istio (`istiod`):** Depends on the CRDs. It provisions the Envoy gateway proxy once the `Gateway` is applied, and it injects the sidecar in the namespace `sidecar-compare`.
- **Simulator StatefulSet `vllm-sim`:** Depends on the cluster. Both routes send their requests to its three replicas.
- **llm-d EPP and `InferencePool`:** Depend on the GAIE CRDs and on the simulator Pods, which the pool selects with the label `app: vllm-sim`.
- **Deployment `vllm-sim-sidecar`:** Depends on `istiod`. It is used only to measure the memory of a per-Pod sidecar.
- **Deployment `swarm-client` and the Deadline Routes:** Depend on the components above (`./setup.sh`). They are applied by `./scripts/deploy-swarm-client.sh`, and every in-cluster demo and benchmark requires them.
- **Context-Window Pool (Optional):** Depends on `./setup.sh` and on `./scripts/deploy-swarm-client.sh`. It adds three Pods: two simulator replicas with different context windows and a second EPP.
- **Apigee Emulator (Optional):** Depends on Docker and on the gateway port that the cluster publishes on the workstation. It does not change the cluster.

---

## 📂 Repository Layout and File Mapping

This repository is structured as a self-contained lab environment. The role of each core directory and file is outlined below:

- **[`cluster/kind-config.yaml`](cluster/kind-config.yaml)**: Defines the kind cluster `agentic-steering` with `disableDefaultCNI: true` and `kubeProxyMode: "none"`, and maps the two host ports of the lab.

- **[`manifests/`](manifests/)**: Contains the declarative Kubernetes manifests:

   - [`gateway/gateway.yaml`](manifests/gateway/gateway.yaml): Defines the `Gateway` `agent-gateway` and the `NodePort` Service through which the workstation reaches it.
   - [`gateway/httproute-static.yaml`](manifests/gateway/httproute-static.yaml): Defines the baseline route `static.swarm.local`, which points to the Service `vllm-sim-static`.
   - [`gateway/httproute-steered.yaml`](manifests/gateway/httproute-steered.yaml): Defines the steered route `steered.swarm.local`, which points to the `InferencePool` `agent-model-pool`.
   - [`gateway/httproute-deadline.yaml`](manifests/gateway/httproute-deadline.yaml): Defines the deadline routes `static-deadline.swarm.local` and `steered-deadline.swarm.local`, which use the same two backends with `timeouts.request: 2s` on both.
   - [`inference/namespace.yaml`](manifests/inference/namespace.yaml): Defines the namespaces `agent-swarm` (sidecar injection disabled) and `sidecar-compare` (sidecar injection enabled).
   - [`inference/vllm-sim-deployment.yaml`](manifests/inference/vllm-sim-deployment.yaml): Defines the simulator StatefulSet with three replicas and its two Services.
   - [`inference/epp-values.yaml`](manifests/inference/epp-values.yaml): Holds the Helm values for the llm-d EPP and its `InferencePool`.
   - [`inference/sidecar-comparison.yaml`](manifests/inference/sidecar-comparison.yaml): Defines the single sidecar-injected Pod that is used for the memory comparison.
   - [`swarm/swarm-client.yaml`](manifests/swarm/swarm-client.yaml): Defines the Deployment `swarm-client`, an idle Pod without a sidecar on the worker Node, in which the benchmark driver runs.
   - [`context-window/ctx-sims.yaml`](manifests/context-window/ctx-sims.yaml): Defines the two simulator replicas of the optional second pool, with `max-model-len` `1024` and `8192`, and the Service `ctx-sim-static`.
   - [`context-window/epp-values.yaml`](manifests/context-window/epp-values.yaml): Holds the Helm values for the second EPP and its `InferencePool` `ctx-model-pool`, with the `context-length-aware` plugin.
   - [`context-window/httproutes.yaml`](manifests/context-window/httproutes.yaml): Defines the routes `static-context.swarm.local` and `steered-context.swarm.local` over the second pool.
   - [`gateway-endpoints/catalog-endpoints.yaml`](manifests/gateway-endpoints/catalog-endpoints.yaml): Defines the optional three-endpoint L7 catalog routing workload (`/catalog`, `/catalog/product?productId=42`, `/catalog/menu/items`), its three backend Services, its `fortio` client Pod, and the `HTTPRoute` `catalog-endpoints-route` on `Host: catalog.swarm.local`.
   - [`observability/hubble-ui-nodeport.yaml`](manifests/observability/hubble-ui-nodeport.yaml): Exposes the Hubble UI through a `NodePort` Service.

- **[`scripts/`](scripts/)**: Contains the idempotent bootstrap, installation, and lint scripts:

   - [`lib.sh`](scripts/lib.sh): Shared settings and helpers, including every pinned version and the environment variables of the measured cluster.
   - [`preflight.sh`](scripts/preflight.sh): Checks the required tools and the Docker daemon.
   - [`create-cluster.sh`](scripts/create-cluster.sh): Creates the kind cluster if it does not exist.
   - [`install-cilium.sh`](scripts/install-cilium.sh): Installs Cilium with the eBPF `kube-proxy` replacement, `socketLB`, and Hubble, and with the two optional settings of the measured cluster.
   - [`install-gateway.sh`](scripts/install-gateway.sh): Installs the Gateway API CRDs, the GAIE CRDs, and Istio.
   - [`deploy-swarm.sh`](scripts/deploy-swarm.sh): Deploys the simulator replicas, the llm-d EPP with its `InferencePool`, the `Gateway` with both routes, and the sidecar comparison Pod.
   - [`deploy-swarm-client.sh`](scripts/deploy-swarm-client.sh): Deploys the in-cluster swarm client Pod and the two deadline routes.
   - [`deploy-context-window.sh`](scripts/deploy-context-window.sh): Deploys the optional second pool, the second EPP, and the two context-window routes.
   - [`lint.sh`](scripts/lint.sh): Runs syntax checks for shell, Python, YAML, and JSON, and a check for sensitive strings.

- **[`demo/`](demo/)**: Houses the demo scripts and the benchmarks:

   - [`check-ebpf-incluster.sh`](demo/check-ebpf-incluster.sh): Collects the evidence that the connections of the swarm client take the Cilium eBPF path, including the socket trace events.
   - [`show-steering-incluster.sh`](demo/show-steering-incluster.sh): Runs the live steering demonstration from the swarm client Pod, on the default routes or, with `--deadline`, on the deadline routes.
   - [`bench-incluster.sh`](demo/bench-incluster.sh): Runs the three-round interleaved benchmark from the swarm client Pod, including the two deadline scenarios, and renders a report for that run.
   - [`bench-context-window.sh`](demo/bench-context-window.sh): Runs the optional context-window scenario from the swarm client Pod.
   - [`bench-gateway-endpoints.sh`](demo/bench-gateway-endpoints.sh): Temporarily deploys the three-endpoint catalog workload on `agent-gateway`, verifies L7 path routing and Cilium `socketLB` translation, benchmarks concurrency `1`, `8`, and `64` with keep-alive on and off plus a simultaneous mixed parallel burst, and removes its temporary Pods on exit.
   - [`report_incluster.py`](demo/report_incluster.py): Turns a stored in-cluster run into one self-contained HTML report without JavaScript, together with `summary.md` and `summary.json`.
   - [`bench/bench_steering.py`](demo/bench/bench_steering.py): Implements the swarm traffic driver and the benchmark harness, using only the Python standard library.
   - [`check-ebpf.sh`](demo/check-ebpf.sh), [`show-steering.sh`](demo/show-steering.sh), and [`bench-all.sh`](demo/bench-all.sh): Earlier variants of the three steps above, with the swarm client on the workstation.
   - [`report.py`](demo/report.py): Turns a stored run of the earlier variant into one self-contained HTML report without JavaScript.

- **[`results/`](results/)**: Contains the stored measurements. [`results/README.md`](results/README.md) describes each entry:

   - [`incluster-20261210/`](results/incluster-20261210/): Holds the three-round run with the in-cluster swarm client, which is the dataset quoted in this document, together with its report, its eBPF evidence, and its notes.
   - [`gateway-endpoints-20261210/`](results/gateway-endpoints-20261210/): Holds the optional three-endpoint Gateway API and Envoy benchmark (`/catalog`, `/catalog/product?productId=42`, `/catalog/menu/items`) across concurrency `1`, `8`, and `64` with keep-alive on and off, plus simultaneous mixed parallel traffic.
   - [`baseline/`](results/baseline/): Holds an earlier three-round run with the swarm client on the workstation.
   - [`report.html`](results/report.html): Shows the `baseline/` run as charts and tables.
   - [`rerun-20261209/`](results/rerun-20261209/): Holds a second run with the swarm client on the workstation, on a rebuilt cluster, kept to show the run-to-run variation.

- **[`experiments/dataplane/`](experiments/dataplane/)**: Contains the separate dataplane experiment on the same-Node hop, which runs on its own kind clusters and not on the lab cluster:

   - [`RESULTS.md`](experiments/dataplane/RESULTS.md): Describes the method, the evidence, the results, and the limits of the experiment.
   - [`kind/`](experiments/dataplane/kind/), [`manifests/`](experiments/dataplane/manifests/), and [`scripts/`](experiments/dataplane/scripts/): Hold the cluster definitions, the workloads, and the numbered scripts of the experiment.
   - [`tools/stream.py`](experiments/dataplane/tools/stream.py): Implements the streaming server and client of the experiment.
   - [`results/`](experiments/dataplane/results/): Holds the raw measurements and the captured evidence.

- **[`apigee/`](apigee/)**: Contains the optional Apigee Emulator demo. [`apigee/README.md`](apigee/README.md) describes it in full:

   - [`scripts/`](apigee/scripts/): Holds the scripts that start the emulator (`start.sh`), deploy the API proxy (`deploy.sh`), run the demonstration requests (`demo.sh`), and stop the emulator (`stop.sh`).
   - [`src/main/apigee/`](apigee/src/main/apigee/): Holds the API proxy `swarm-inference`, the environment `local`, and the test resources, in the structure of an Apigee workspace.

- **[`slides/`](slides/)**: Contains the sources of the talk deck and a local runner for its demo commands. [`slides/README.md`](slides/README.md) describes how the deck is built and served.
- **[`setup.sh`](setup.sh)**: Bootstrap script. Automates the preflight check, the cluster, Cilium, the gateway stack, and the swarm components.
- **[`cleanup.sh`](cleanup.sh)**: Deletes the kind cluster named by `CLUSTER_NAME` (`agentic-steering` by default).
- **[`Makefile`](Makefile)**: Task runner. The `make help` target lists every target.
- **[`workshop.md`](workshop.md)**: The module-by-module lab playbook.
- **[`CONTRIBUTING.md`](CONTRIBUTING.md)**: Guidelines explaining how to propose changes.
- **[`LICENSE`](LICENSE)**: Apache License 2.0.
- **[`.devcontainer/devcontainer.json`](.devcontainer/devcontainer.json)**: Dev container with Docker, kubectl, Helm, Python, and kind.

---

## 🔌 Local Traffic Layout: Ports and Routes

All routes are served by the same gateway proxy on the same port, and the `Host` header of a request decides which route it takes.

### Addresses Inside the Cluster

The swarm client Pod reaches the gateway through its ClusterIP Service at `http://agent-gateway-istio.agent-swarm.svc.cluster.local` (port `80`):

| `Host` Header | Backend | Route Timeout | Purpose |
| :-- | :-- | :-- | :-- |
| `static.swarm.local` | Service `vllm-sim-static` | `120s` | Baseline route with the default `LEAST_REQUEST` load balancing of Envoy |
| `steered.swarm.local` | `InferencePool` `agent-model-pool` through the llm-d EPP | `120s` | Steered route |
| `static-deadline.swarm.local` | Service `vllm-sim-static` | `2s` | Baseline route with a short deadline |
| `steered-deadline.swarm.local` | `InferencePool` `agent-model-pool` through the llm-d EPP | `2s` | Steered route with the same short deadline |
| `static-context.swarm.local` (optional) | Service `ctx-sim-static` | `120s` | Baseline route over the context-window pool |
| `steered-context.swarm.local` (optional) | `InferencePool` `ctx-model-pool` through the second EPP | `120s` | Steered route over the context-window pool |

### Addresses on the Workstation

The table lists the default host ports. On the measured cluster, the gateway port is `28080` and the Hubble UI port is `28120`:

| Address on the workstation | Reaches | Purpose |
| :-- | :-- | :-- |
| `http://127.0.0.1:18080` with one of the `Host` headers above | `NodePort` `30080`, and then the Envoy gateway proxy | Route checks from the workstation, the earlier variant of the demos, and the upstream of the Apigee API proxy |
| `http://127.0.0.1:18120` | `NodePort` `31235` and then the Hubble UI | Flow visibility |
| `http://127.0.0.1:19998` | Traffic port of the Apigee Emulator (`8998` in the container) | API proxy base URL `http://127.0.0.1:19998/v1` of the optional Apigee demo |
| `http://127.0.0.1:19080` | Control port of the Apigee Emulator (`8080` in the container) | Deployment interface of the emulator |
| `http://127.0.0.1:8788` | Local slide runner (`make slides`) | Talk deck; this is not part of the cluster |

---

## 🚀 Interactive Execution Playbook

The steps below run with the default settings. To reproduce the measured configuration instead, export the variables listed in the **Default Cluster and Measured Cluster** section before the first step, and keep them exported for every later step.

### 1. Bootstrap the Environment

Initialize the two-Node kind cluster, the Cilium eBPF dataplane, the Gateway API, the Istio gateway-only Envoy, the llm-d EPP, and the three `llm-d-inference-sim` replicas by running the setup script:

```bash
./setup.sh
```

The script can be run again at any time. The same steps are also available one by one in [`scripts/`](scripts/), and [workshop.md](workshop.md) walks through them module by module.

### 2. Deploy the Swarm Client

Deploy the swarm client Pod on the worker Node, next to the gateway proxy Pod, and apply the two deadline routes:

```bash
./scripts/deploy-swarm-client.sh
```

The script is kept separate from `./setup.sh`, so an existing cluster changes only when this script is run against it.

### 3. Verify the Dataplane From Inside the Cluster

Collect the evidence that the connections of the swarm client take the Cilium eBPF path. The script sends four requests from the swarm client Pod and prints the Cilium status of its Node, the attached socket programs, the socket trace events, the Hubble flows, and the connection-tracking entries:

```bash
./demo/check-ebpf-incluster.sh
```

On the default cluster, the socket trace events are rate-limited, so only a few of them appear. On the measured cluster, every connection shows a `pre-xlate-fwd` event with the Service address followed by a `post-xlate-fwd` event with the address of the gateway Pod.

### 4. Run the Live Steering Demonstration

Run the live saturation and dynamic steering demonstration from the swarm client Pod. The script saturates `vllm-sim-0` and then sends the same multi-agent burst over both routes:

```bash
./demo/show-steering-incluster.sh
```

Run the same demonstration on the deadline routes, where the gateway answers HTTP `504` once the route timeout of `2s` expires. The script prints the HTTP status counts of both routes:

```bash
./demo/show-steering-incluster.sh --deadline
```

### 5. Run the In-Cluster Benchmark

Run the full three-round interleaved benchmark from the swarm client Pod. It covers the four scenarios on the default routes and the two scenarios on the deadline routes. Each run writes its raw data and its own report under `results/runs/`, and it leaves the committed [results/incluster-20261210/](results/incluster-20261210/) unchanged:

```bash
./demo/bench-incluster.sh
```

### 6. Run the Context-Window Scenario (Optional)

Deploy the second pool, whose two replicas have context windows of `1024` and `8192` tokens, together with a second EPP that uses the `context-length-aware` plugin. This step adds three Pods to the cluster:

```bash
./scripts/deploy-context-window.sh
```

Send long and short prompts over the two context-window routes and count the HTTP status codes per route:

```bash
./demo/bench-context-window.sh
```

### 7. Run the Three-Endpoint Gateway API and Envoy Benchmark (Optional)

Temporarily deploy three backend Services (`/catalog`, `/catalog/product?productId=42`, and `/catalog/menu/items`) behind `agent-gateway`, verify L7 path routing and Cilium `socketLB` translation, benchmark concurrency `1`, `8`, and `64` with keep-alive enabled and disabled plus a simultaneous mixed parallel burst (`3 x 8 = 24` concurrent connections), and remove the temporary Pods automatically on exit:

```bash
./demo/bench-gateway-endpoints.sh
```

Results are written to `results/runs/` without altering the committed [results/gateway-endpoints-20261210/](results/gateway-endpoints-20261210/) dataset.

### 8. Run the Apigee Emulator Demo (Optional)

Start the Apigee Emulator container on the workstation. The first start pulls the pinned image:

```bash
./apigee/scripts/start.sh
```

Deploy the API proxy and the test resources. `UPSTREAM_PORT` has to match the gateway host port of the lab cluster, which is `18080` by default and `28080` on the measured cluster:

```bash
UPSTREAM_PORT="${GATEWAY_HOST_PORT:-18080}" ./apigee/scripts/deploy.sh
```

Run the demonstration requests once. A request with a valid API key returns HTTP `200` from a replica that the EPP chose, a request without an API key returns HTTP `401` before it reaches the cluster, and a consumer app that has used its budget of `60` tokens per minute receives HTTP `429`, while a second consumer app is still served:

```bash
./apigee/scripts/demo.sh
```

When a previous run has already used the token budget of the current minute, the script waits for the next quota interval before its first step. Stop the emulator after the demo:

```bash
./apigee/scripts/stop.sh
```

### 9. Serve the Talk Deck (Optional)

Serve the interactive presentation locally on `http://127.0.0.1:8788`:

```bash
make slides
```

### 10. Static Checks (Optional)

Run the syntax and hygiene checks. No cluster is needed for this step:

```bash
make lint
```

### 11. Teardown the Lab

Delete the cluster by running:

```bash
./cleanup.sh
```

> [!NOTE]
> **Earlier Variant with a Workstation Client:** The original demos and the original benchmark run the swarm client on the workstation and enter the cluster through the gateway `NodePort`. They remain available as `./demo/check-ebpf.sh`, `./demo/show-steering.sh`, and `./demo/bench-all.sh`. On that path, `socketLB` is not on the request path, because no socket is opened inside a Pod. The datasets [results/baseline/](results/baseline/) and [results/rerun-20261209/](results/rerun-20261209/) were taken with this variant.

---

## 📊 Measured Results

This section details the measurements taken with this lab, along with the method that was used to take them.

**Method Note:** The measurements were captured on Linux `7.1.6` (`x86_64`, 16 CPUs) on the cluster `agentic-steering-v2`, across 3 interleaved rounds that alternate the order `static -> dynamic` and `dynamic -> static`. The swarm client ran in the Pod `swarm-client` on the same worker Node as the gateway proxy Pod, and it called the gateway through its ClusterIP Service with a new connection for every request. On the default routes, each routing mode received `216` single inference requests plus `36` three-stage agent pipelines, which is `216 + 36 x 5 = 396` inference calls per routing mode. On the deadline routes, each routing mode received `72` single requests and `36` pipelines. The latency thresholds are `1500 ms` for a single request and `3000 ms` for a three-stage pipeline. Latency is measured in the swarm client Pod, and the percentiles cover HTTP `200` responses. The full dataset is available in [results/incluster-20261210/](results/incluster-20261210/), the tables are available in [summary.md](results/incluster-20261210/summary.md), and the design choices and limits are available in [NOTES.md](results/incluster-20261210/NOTES.md).

### Latency, Threshold Breaches, and Share of Requests on Saturated Replicas

The table covers the default routes (`timeouts.request: 120s`). All `432` single requests and all `72` pipelines returned HTTP `200` on both routes, so the damage shows as latency only:

| Scenario | Routing Mode | p50 | p90 | p99 | Threshold Breaches | Saturated-Replica Share |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| Balanced fanout (no saturated replica) | Default Envoy L7 (`LEAST_REQUEST`) | `235.5 ms` | `513.7 ms` | `563.7 ms` | `0 / 72` | N/A |
| Balanced fanout (no saturated replica) | Dynamic EPP Steering | `236.2 ms` | `454.1 ms` | `540.4 ms` | `0 / 72` | N/A |
| One saturated replica (`vllm-sim-0`) | Default Envoy L7 (`LEAST_REQUEST`) | `234.5 ms` | `3873.9 ms` | `5171.8 ms` | `12 / 72` | `16.7%` (`12/72`) |
| One saturated replica (`vllm-sim-0`) | Dynamic EPP Steering | `294.9 ms` | **`582.8 ms`** | **`611.4 ms`** | **`0 / 72`** | **`0.0%`** (`0/72`) |
| Two saturated replicas (`vllm-sim-0` and `vllm-sim-1`) | Default Envoy L7 (`LEAST_REQUEST`) | `303.1 ms` | `4160.8 ms` | `4650.1 ms` | `29 / 72` | `43.1%` (`31/72`) |
| Two saturated replicas (`vllm-sim-0` and `vllm-sim-1`) | Dynamic EPP Steering | `481.9 ms` | **`856.4 ms`** | **`1027.7 ms`** | **`0 / 72`** | **`0.0%`** (`0/72`) |
| Three-stage pipeline (`vllm-sim-0` saturated) | Default Envoy L7 (`LEAST_REQUEST`) | `4549.7 ms` | `8752.1 ms` | `9643.7 ms` | `24 / 36` | `19.4%` (`35/180`) |
| Three-stage pipeline (`vllm-sim-0` saturated) | Dynamic EPP Steering | **`698.0 ms`** | **`939.5 ms`** | **`1063.7 ms`** | **`0 / 36`** | **`0.0%`** (`0/180`) |

### Tail Latency

Dynamic EPP steering reduced the p99 latency by **`8.46x`** with one saturated replica (`5171.8 ms` -> `611.4 ms`) and by **`4.52x`** with two saturated replicas (`4650.1 ms` -> `1027.7 ms`). No request on the steered route breached the threshold, against `12/72` and `29/72` on the baseline route. On the steered route, all requests were served by the replicas that were not saturated (`39` and `33` requests on two replicas in the first case, and `72` requests on one replica in the second case), and its median was higher than on the baseline route in both saturation scenarios (`294.9 ms` against `234.5 ms`, and `481.9 ms` against `303.1 ms`).

Split by round, the p99 with one saturated replica was `4614.5 ms`, `5239.0 ms`, and `4394.6 ms` on the baseline route, and `613.1 ms`, `590.1 ms`, and `556.9 ms` on the steered route. Each round holds 24 requests per route, so the p99 of a round is close to its slowest request.

### Three-Stage Multi-Agent Pipeline

In the three-stage pipeline (Planner -> 3 parallel Workers -> Synthesizer), any single parallel worker that reaches a saturated replica stalls the entire pipeline. Under uniform 1/3 selection across 3 parallel workers, `1 - (2/3)^3 = 70.4%` of the pipelines reach the saturated replica. With the `LEAST_REQUEST` policy of Envoy, **`66.7%`** (`24/36`) of the full three-stage pipelines breached the `3000 ms` threshold (`p99 = 9643.7 ms`), and `35/180` calls reached the saturated replica. Dynamic EPP steering sent **`0/180`** calls to the saturated replica and cut the pipeline p99 by **`9.07x`** (`9643.7 ms` -> `1063.7 ms`, `0/36` breaches).

### Timeouts and Stalled Pipelines

The deadline routes carry `timeouts.request: 2s` on both routes, and `vllm-sim-0` is saturated. The gateway answers HTTP `504` when the route timeout expires. In the pipelines, every call is attempted at most twice, and a pipeline stalls when a call fails on both attempts, in which case its later stages are not started:

| Measurement | Default Envoy L7 (`LEAST_REQUEST`) | Dynamic EPP Steering |
| --- | ---: | ---: |
| Single requests with HTTP `200` | `55 / 72` | **`72 / 72`** |
| Single requests with HTTP `504` | `17 / 72` (`23.6%`) | **`0 / 72`** |
| Pipelines completed | `29 / 36` | **`36 / 36`** |
| Pipelines stalled | `7 / 36` (`19.4%`) | **`0 / 36`** |
| HTTP attempts of the pipelines | `213`, of which `39` retries | `180`, of which `0` retries |
| HTTP `504` among those attempts | `46` | **`0`** |

A pipeline without failures makes five attempts, which is `36 x 5 = 180` attempts per route, and every retry is an extra request to the gateway. Six of the seven stalled pipelines stalled in the fanout stage and one in the synthesizer stage. The value of `2s` (2 seconds) lies between the latency on idle replicas (about `0.2` to `0.6` seconds) and the wait behind the full queue of the saturated replica (about `4` to `5` seconds at p99 on the baseline route). It is a lab-scale value, and not a production recommendation.

### Context Window

This scenario uses the optional second pool, with one replica that accepts `1024` tokens and one that accepts `8192` tokens, and it was measured after the main benchmark had finished. Each cell holds `36` requests. The simulator counted the long prompts as `3110` tokens, so they fit only the larger replica:

| Prompt | Default Envoy L7 (`LEAST_REQUEST`) | Dynamic EPP Steering (`context-length-aware`) |
| --- | ---: | ---: |
| Long (`3110` tokens) | `12` x HTTP `200`, `24` x HTTP `400` (`66.7%` failed) | **`36` x HTTP `200`** |
| Short | `36` x HTTP `200` | `36` x HTTP `200` |

The rejected requests carried the message "This model's maximum context length is 1024 tokens." The steered route sent all `36` long prompts to the larger replica. The ranges that the plugin reads are static labels on the Pods (`0-1024` and `0-8192`), so this scenario shows the matching of a request to a suitable replica, and not the detection of a live saturation level. In the main pool, the signals that the EPP reads live are the queue depth and the KV-cache usage.

### Decision Overhead

The median time added outside the model server (client latency minus the `x-envoy-upstream-service-time` response header, over all `216` single requests of a route in [requests.csv](results/incluster-20261210/requests.csv)) is `16.9 ms` on the steered route and `7.2 ms` on the baseline route, which is a difference of `+9.7 ms` between the unrounded medians (`16.870 - 7.205 = 9.665`). The figure is computed with the method of [`demo/report.py`](demo/report.py). Both medians are higher than in the earlier runs with a workstation client (`8.8 ms` and `4.5 ms` in `baseline/`), and the cause was not investigated. End to end, the balanced scenario differs by `+0.7 ms` at p50 (`236.2 ms` vs. `235.5 ms`, `+0.3%`), and the steered route is lower by `23.3 ms` at p99 (`540.4 ms` vs. `563.7 ms`, `-4.1%`). Three rounds of 24 requests are too few to separate these differences from the run-to-run variation.

### Memory

The memory figures are the Resident Set Size (RSS) of each container, read through `crictl stats` in one snapshot after the run. The workload Pods in `agent-swarm` carry **no** Envoy sidecar container and therefore no per-Pod proxy memory. The shared components of the lab hold the following: the shared Envoy gateway proxy `36.8 MiB` RSS cluster-wide, the shared llm-d EPP `28.9 MiB` RSS per pool, and the Cilium agent `159.7 MiB` mean RSS per Node (`139.4 MiB` and `180.1 MiB`). In comparison, the injected `istio-proxy` Envoy sidecar in `sidecar-compare` held **`33.3 MiB` RSS per Pod**, measured at idle. This is a lower bound for a sidecar that carries traffic. A linear extrapolation gives `33.3 x 100 / 1024 = 3.25 GiB` across 100 Pods, before active traffic buffers or the xDS tables of a production service mesh. This figure is an extrapolation, and not a measurement.

### Dataplane State

The measured cluster runs `0` `kube-proxy` Pods, and `cilium-dbg status` reports `KubeProxyReplacement: True`, `Socket LB: Enabled`, `Socket LB Coverage: Full`, `Host: BPF` routing, and `BPF` masquerading on both Nodes ([cluster-config.txt](results/incluster-20261210/cluster-config.txt)). For every traced connection of the swarm client, `cilium-dbg monitor -v -t trace-sock` shows the Service address before the translation and the address of the gateway Pod after it ([ebpf-evidence.txt](results/incluster-20261210/ebpf-evidence.txt)):

```text
CPU 07: [pre-xlate-fwd] cgroup_id: 404606738 sock_cookie: 5137926, dst [10.96.251.193]:80 tcp
CPU 07: [post-xlate-fwd] cgroup_id: 404606738 sock_cookie: 5137926, dst [10.244.1.153]:80 tcp
```

The connection-tracking table held `1,550` entries from the swarm client to the address of the gateway Pod and `0` entries to the Service ClusterIP address. Those counts prove that connect-time translation (`socketLB`) rewrote the destination to the gateway Pod IP before any packet was created, bypassing `iptables` NAT completely. This evidence confirms that the Sidecarless eBPF-Powered Dataplane is on the path of the swarm; it does not contain a latency figure for that layer.

### eBPF Layer on a Same-Node Hop

A separate experiment measured one hop in isolation: a client Pod that calls a server Pod on the same Node through a ClusterIP Service. It ran on single-Node kind clusters of its own, with [fortio](https://fortio.org/) `1.77.0` as client and server, 8 connections, and a 64-byte response unless stated otherwise. The method, the evidence, and the limits are described in [`experiments/dataplane/RESULTS.md`](experiments/dataplane/RESULTS.md). The workstation was busy with unrelated work during every run, so the ranges are wide, and differences of a few percent are not meaningful.

#### Cilium vs. `kindnet` with `kube-proxy`

The table shows the median latency (p50) over the repetitions, with the smallest and the largest repetition in brackets. The Cilium profiles of this comparison used the datapath values of the lab, with Hubble enabled and without the Hubble flow metrics list of the lab:

| Mode | `kindnet` with `kube-proxy` | Cilium (`socketLB`) | Cilium with eBPF Host Routing |
| --- | ---: | ---: | ---: |
| Keep-alive connections, 4,000 requests per second | `0.444 ms` (`0.412..0.607`) | `0.462 ms` (`0.429..0.613`) | `0.420 ms` (`0.413..0.424`) |
| New connection per request, 1,500 requests per second | `1.218 ms` (`1.139..1.740`) | `1.673 ms` (`1.391..2.064`) | `1.366 ms` (`1.315..1.446`) |

Each Cilium measurement was also divided by the baseline measurement taken right next to it. With keep-alive connections, the median of these p50 ratios was `1.010` and `0.944` for the two Cilium profiles, and the ranges of the ratios include `1` in both cases. With a new connection per request, Cilium was slower in every one of the 6 pairs, with p50 ratios from `1.157` to `1.186` and from `1.135` to `1.199`, which is 14% to 20% more time per request. The experiment does not establish a difference between the two Cilium profiles for this hop.

#### Socket-Map Bypass

Cilium `v1.20.5` contains no socket-map bypass, so this part used the Node agent of the authors' open-source [ebpf-driven-dlp](https://github.com/g-greatdevaks/ebpf-driven-dlp) project on top of Cilium `socketLB`. The agent is a Data Leak Prevention (DLP) guard, and it ran in observe mode in three variants: no agent, scan only (redirect off), and redirect on. The counters of the agent show that every message was redirected with redirect on, and none with redirect off.

**First Experiment (64-Byte Responses, Six DLP Rules):** With keep-alive connections at 4,000 requests per second, the p50 was `0.393 ms` with no agent, `0.407 ms` with the scan only, and `0.345 ms` with the redirect, which is about 12% lower than with no agent (`0.345 / 0.393 = 0.878`). The maximum rate rose from `22,610` to `27,185` requests per second (`27,185 / 22,610 = 1.20`). The p99 did not change in a separable way (`1.105 ms` against `1.071 ms`, with overlapping ranges). With a new connection per request, the p50 ranges of all variants overlap at a fixed rate, and the maximum rate was about 5% higher (`6,911 / 6,595 = 1.05`).

**Payload Sweep (Minimal Rule Set, Keep-Alive, Maximum Rate):** The server response carries the payload. The ratio is the median of the three per-repetition ratios, so it can differ from the quotient of the two medians in the same row:

| Response Size | No Agent (requests per second) | Redirect (requests per second) | Ratio (Redirect / No Agent) |
| --- | ---: | ---: | ---: |
| 64 B | `24,724` | `29,939` | `1.21` |
| 1 KiB | `24,338` | `28,360` | `1.13` |
| 16 KiB | `19,945` | `15,430` | `0.82` |
| 128 KiB | `14,878` | `5,892` | `0.40` |
| 256 KiB | `11,069` | `3,702` | `0.33` |
| 1 MiB | `5,178` | `1,133` | `0.22` |
| 5 MiB | `1,468` | `261` | `0.15` |
| 10 MiB | `813` | `132` | `0.16` |

From 16 KiB upward, the agent made the hop slower than no agent, with or without the redirect. The scan-only variant was slower still at every size, so the redirect itself did not cause the loss. The experiment does not show how much of the cost at large payloads comes from the per-byte walk of this agent and how much is inherent in the `sk_msg` path of the kernel, because a redirect without any inspection was not measured.

**Streaming (2,000 Frames of 64 to 256 Bytes on One Connection):** When the frames were sent as fast as possible, the stream time fell from `32.1 ms` to `22.2 ms` (ratio `0.69`). When one frame was sent every 200 microseconds, the frame latency at p50 fell from `75.2` to `50.9` microseconds (ratio `0.68`). The p99 of the fast case did not improve. These values were measured from Python processes, so the absolute values include the send and wake-up time of Python.

**Concurrency (1 KiB Responses, Maximum Rate):** The ratio is again the median of the three per-repetition ratios:

| Connections | Connection Use | No Agent (requests per second) | Redirect (requests per second) | Ratio (Redirect / No Agent) |
| ---: | --- | ---: | ---: | ---: |
| 1 | Keep-alive | `4,723` | `5,825` | `1.25` |
| 8 | Keep-alive | `24,022` | `28,234` | `1.16` |
| 64 | Keep-alive | `64,730` | `75,469` | `1.16` |
| 1 | New connection per request | `1,125` | `1,230` | `1.04` |
| 8 | New connection per request | `6,361` | `6,366` | `1.01` |
| 64 | New connection per request | `11,359` | `11,166` | `1.04` |

With keep-alive connections, the bypass gave 16% to 25% more requests per second at every concurrency, and the ranges of the ratios do not include `1` (`1.119..1.266`, `1.155..1.312`, and `1.135..1.238`). With a new connection per request, the ratios were `1.04`, `1.01`, and `1.04`, and the ranges of two of the three cells include `1` (`1.018..1.133`, `0.960..1.023`, and `0.876..1.076`), so the experiment shows no measurable gain for this traffic.

**Request Direction (Payload in the Request, Keep-Alive, 8 Connections, Maximum Rate):** With the payload in the request instead of the response, the throughput with the redirect was `0.825` times that of no agent at 16 KiB (`16,786` -> `13,841` requests per second, with a range of the ratio from `0.711` to `1.116`), `0.403` times at 1 MiB (`2,487` -> `985`), and `0.318` times at 10 MiB (`362` -> `118`). The request direction therefore shows the same picture as the response direction for large payloads. These cells were not free of rule matches: fortio fills the request body with random bytes, and the agent counted matches in two of the six agent cells at 10 MiB, both with the scan only, and during some warm-ups. In observe mode a match only increments a counter, but those cells did more work than a scan without matches. Only three sizes were measured in this direction.

#### Cilium Settings on the Same-Node Hop

A further run changed one Cilium setting at a time and divided each block by the nearest block of the lab profile, which here includes the Hubble metrics list of the lab (Hubble Relay and the Hubble UI were left out). Each block measured a new connection per request at 1,500 requests per second and keep-alive connections at 4,000 requests per second, with 8 connections, and with a 64-byte and a 16 KiB response. The table shows the paired p50 ratio as the median of the pairs, with the smallest and the largest pair in brackets. A ratio below `1` means that the changed setting was faster:

| Setting / Reference | Pairs | New Connection, 64 B | New Connection, 16 KiB | Keep-Alive, 64 B | Keep-Alive, 16 KiB |
| --- | ---: | ---: | ---: | ---: | ---: |
| Hubble metrics list removed / lab profile | 3 | `0.917` (`0.900..1.022`) | `0.945` (`0.911..0.963`) | `0.986` (`0.948..0.995`) | `0.995` (`0.883..1.125`) |
| Hubble disabled / lab profile | 3 | `0.856` (`0.837..0.857`) | `0.787` (`0.628..0.874`) | `0.955` (`0.923..1.015`) | `0.976` (`0.970..0.991`) |
| Native routing / lab profile | 3 | `1.043` (`1.009..1.077`) | `1.026` (`0.803..1.026`) | `0.991` (`0.976..1.058`) | `0.993` (`0.961..1.000`) |
| eBPF host routing / lab profile | 4 | `1.038` (`0.981..1.099`) | `0.987` (`0.765..1.082`) | `0.983` (`0.964..1.044`) | `0.999` (`0.952..1.047`) |
| netkit / eBPF host routing | 2 | `1.053` (`1.047..1.060`) | `1.050` (`0.952..1.148`) | `1.093` (`1.047..1.139`) | `0.982` (`0.971..0.992`) |

- **Only Disabling Hubble Shows a Clear Effect:** With Hubble disabled entirely, the median time of a request that opens its own connection was about 14% lower at 64 B (`1 - 0.856 = 0.144`, with all three pairs between `0.837` and `0.857`) and about 21% lower at 16 KiB (`1 - 0.787 = 0.213`). With keep-alive connections, the change was 2% to 5%, with one pair above `1`.
- **The Hubble Result Is the Cost of Flow Visibility:** The lab keeps Hubble enabled on purpose, because the Hubble UI and the flows and socket trace events in `./demo/check-ebpf-incluster.sh` are part of what it demonstrates. Removing only the Hubble metrics list gave 5% to 8% at the median for new connections, and the range includes `1` in the 64-byte cell. Which part of Hubble costs time on new connections was not investigated.
- **Native Routing, eBPF Host Routing, and netkit Show No Clear Gain:** The ratios were `0.99` to `1.04` for native routing instead of the VXLAN tunnel and `0.98` to `1.04` for eBPF host routing. netkit, compared with eBPF host routing in two pairs, was about 5% slower for new connections at 64 B and 5% to 14% slower for keep-alive connections at 64 B, and its 16 KiB cells show no clear direction (`0.952..1.148` and `0.971..0.992`). Two pairs are weak evidence either way.

The comparison with `kindnet` and `kube-proxy` above found Cilium 14% to 20% slower for new connections, and the Hubble effect measured here is of the same size. That is a comparison across two different runs and clusters, and not a measurement that Hubble explains that gap.

#### Plain Reading

- **eBPF Is on the Path of the Swarm:** The cluster runs without `kube-proxy`, `socketLB` translates the Service address once per `connect()`, and the measured cluster reports `Host: BPF`. The socket trace events and the `1,550` Pod IP / `0` ClusterIP connection-tracking entries prove this.
- **Why Cilium Was 14% to 20% Slower on New Connections and Not Faster on This Same-Node Hop:** Against `kindnet` with `kube-proxy`, Cilium was within a few percent on keep-alive connections and 14% to 20% slower at p50 when every request opened a new connection. Disabling Hubble cut new-connection p50 by 14% to 21%, which is the cost of per-connection flow visibility (that cost largely disappears on keep-alive connections, where the change was 2% to 5%). On a local same-Node hop, the Linux TCP/IP stack already delivers packets in about `0.4 ms`, while Cilium `v1.20.5` keeps packet payloads on TCP/IP (`socketLB` removes `iptables` overhead at `connect()`). Layer 1's measured benefit in this stack is zero per-Pod sidecar memory, zero `kube-proxy`, and Hubble flow visibility, rather than lower same-Node hop latency.
- **A Socket-Map Bypass Helps Small Messages and Token Streams on Connections That Stay Open:** On established same-Node connections, it lowered the median latency of small requests by about 12%, it raised the throughput of 1 KiB responses by 16% to 25% at 1, 8, and 64 connections, and it shortened a stream of small frames by about 31% (`22.2 / 32.1 = 0.69`).
- **A Socket-Map Bypass Shows No Measurable Gain When Every Request Opens a New Connection:** The ratios were `1.01` to `1.04` at 1, 8, and 64 connections. This is how the swarm client of the lab connects.
- **A Socket-Map Bypass with This Agent Slows Large Payloads:** At 10 MiB, the throughput was `0.16` times that of no agent with the payload in the response and `0.32` times with the payload in the request.
- **The Bypass Reduces the Latency of the Hop and Does Not Eliminate It:** The median went from `0.393 ms` to `0.345 ms`. The bypass is not part of Cilium since v1.14, and the lab cluster does not run it.

#### The Hop in Proportion

The same-Node hop took about `0.4 ms` at the median with keep-alive connections (`0.393 ms`, no agent), while a model request in the balanced scenario of this lab took about `235 ms` at the median (`235.5 ms`). The hop is therefore `0.393 / 235.5 = 0.17%` of a model request. With a new connection per request, which is how the swarm client connects, the hop took `1.308 ms` at the median, which is `1.308 / 235.5 = 0.56%`. The two figures come from different clusters and workloads, so the proportion is an order of magnitude, and not a measurement of the lab path. In this lab, the choice of the replica moved the p99 latency by several seconds (`5171.8 ms` against `611.4 ms` with one saturated replica), while the hop accounts for `0.4 ms` to `1.3 ms`.

### Multi-Endpoint L7 Routing Through Gateway API and Envoy

To measure the full combined path (`Pod -> Cilium eBPF socketLB -> Shared Envoy Gateway API HTTPRoute -> distinct backend Pods`) across varying HTTP endpoints, concurrency levels, and connection reuse modes, [`demo/bench-gateway-endpoints.sh`](demo/bench-gateway-endpoints.sh) deployed three temporary `fortio` backend Services behind `agent-gateway` on `agentic-steering-v2` under `Host: catalog.swarm.local`: `/catalog` (`catalog-root`, `256 B` body), `/catalog/product?productId=42` (`catalog-product`, headers-only echo with query string preserved), and `/catalog/menu/items` (`catalog-menu`, `4 KiB` body). `cilium-dbg monitor -v -t trace-sock` confirmed `socketLB` translation (`10.96.251.193:80 -> 10.244.1.111:80`), and header checks confirmed each path landed on its matching `HTTPRoute` rule ([results/gateway-endpoints-20261210/](results/gateway-endpoints-20261210/)).

Each cell ran `fortio load -qps 0` for `5s` after a `1s` warm-up across two repetitions (alternating keep-alive order). All `42` measured runs returned **`0` non-200 responses**:

| Endpoint | Concurrency | Keep-Alive req/s | Keep-Alive p50 / p99 ms | No-Keep-Alive req/s | No-Keep-Alive p50 / p99 ms | Throughput Gain (KA / No-KA) |
| :--- | ---: | ---: | ---: | ---: | ---: | ---: |
| `/catalog` (`256 B`) | `1` | `729` | `1.32` / `2.66` | `426` | `2.30` / `4.19` | `1.71x` |
| `/catalog` (`256 B`) | `8` | `3,359` | `2.28` / `5.28` | `1,518` | `4.90` / `17.34` | `2.21x` |
| `/catalog` (`256 B`) | `64` | `3,794` | `15.98` / `29.58` | `1,931` | `30.80` / `105.39` | `1.96x` |
| `/catalog/product?productId=42` | `1` | `758` | `1.27` / `2.49` | `435` | `2.27` / `3.95` | `1.74x` |
| `/catalog/product?productId=42` | `8` | `4,318` | `1.78` / `4.24` | `1,550` | `4.79` / `16.53` | `2.78x` |
| `/catalog/product?productId=42` | `64` | `5,297` | `12.67` / `24.74` | `2,655` | `26.22` / `57.26` | `2.00x` |
| `/catalog/menu/items` (`4 KiB`) | `1` | `874` | `1.14` / `2.29` | `489` | `2.06` / `4.17` | `1.79x` |
| `/catalog/menu/items` (`4 KiB`) | `8` | `2,977` | `3.17` / `5.86` | `1,981` | `4.06` / `12.06` | `1.50x` |
| `/catalog/menu/items` (`4 KiB`) | `64` | `4,326` | `15.72` / `24.93` | `2,480` | `26.58` / `60.50` | `1.74x` |

When all three endpoints were driven simultaneously in parallel (`8` connections per endpoint = `24` concurrent connections total), aggregate throughput was **`5,505 req/s`** with keep-alive (`p50 = 3.77..4.82 ms`, `p99 = 9.05..9.87 ms`) against **`2,645 req/s`** without keep-alive (`p50 = 8.47..8.58 ms`, `p99 = 26.87..27.22 ms`), a **`2.08x`** throughput gain (`5505 / 2645 = 2.08`) and roughly `2.8x` lower tail latency from connection reuse alone, with zero errors across all three L7 routes ([summary.md](results/gateway-endpoints-20261210/summary.md)). This measurement ran on a single busy workstation with `2` repetitions per cell and `monitorAggregation=none` active on `agentic-steering-v2`, so absolute rates are indicative for this cluster rather than production ceilings.

### Earlier Runs with a Workstation Client

Two earlier runs, [results/baseline/](results/baseline/) and [results/rerun-20261209/](results/rerun-20261209/), had the swarm client on the workstation and entered through a `NodePort`, so `socketLB` was not on their request path. They gave the same routing outcome as the in-cluster dataset, with `0` requests to saturated replicas and `0` threshold breaches on the steered route, but different magnitudes: the p99 ratios were `6.76x`, `5.01x`, and `9.01x` in `baseline/` and `8.21x`, `5.02x`, and `8.44x` in `rerun-20261209/`, against `8.46x`, `4.52x`, and `9.07x` in the in-cluster dataset. The idle sidecar measured `27.0 MiB`, `34.9 MiB`, and `33.3 MiB` RSS in the three runs, and the difference between the median decision overheads was `+4.3 ms` and `+3.0 ms`, against `+9.7 ms` in the in-cluster dataset. The ratios and the sidecar figure are indicative values for this simulator setup, and not constants.

---

## 📝 Architectural Notes and Measured Trade-offs

This section summarizes the key architectural trade-offs and measured boundaries of the lab in one place:

| Architectural Area | Measured Behavior and Lab Scope |
| :-- | :-- |
| **Socket-map bypass on intra-Node hops** | Cilium `v1.20.5` has no socket-map bypass (removed upstream in v1.14). On this hop, Cilium rewrites the Service address to the Pod address once per `connect()` (`socketLB`) and keeps packet payloads on Linux TCP/IP. A socket-map bypass was measured separately with the authors' open-source agent on top of `socketLB`: it lowered median latency of small requests on established same-Node connections by about 12% (`0.393 ms` -> `0.345 ms`), shortened a stream of small frames by about 31%, showed no measurable gain when every request opens a new connection, and reduced throughput for payloads from 16 KiB upward. It reduces rather than eliminates TCP latency, and the lab cluster does not run it. |
| **eBPF dataplane on same-Node hops** | eBPF is on the path of the swarm (zero `kube-proxy`, `socketLB`, and `Host: BPF` routing), confirmed by socket trace events and `1,550` Pod IP / `0` ClusterIP connection-tracking entries. On the isolated same-Node hop, Cilium was within a few percent of `kindnet` with `kube-proxy` on keep-alive connections and 14% to 20% slower at p50 with a new connection per request. Disabling Hubble cut new-connection p50 by 14% to 21%, showing the cost of per-connection flow visibility. Layer 1's measured benefits are zero per-Pod sidecar memory, zero `kube-proxy`, and Hubble observability. |
| **Context-window routing** | In the main pool, the EPP reads queue depth and KV-cache usage live. Context-window matching is handled by the llm-d `context-length-aware` plugin using static labels per replica in a separate heterogeneous pool, where `24/36` long prompts failed with HTTP `400` on the baseline route and `0/36` on the steered route. |
| **Timeouts and stalled pipelines** | Real timeouts were reproduced with a route timeout of `2s` on both routes: `17/72` requests returned HTTP `504` and `7/36` pipelines stalled on the baseline route, against `0` and `0` on the steered route. Knock-on degradation of healthy replicas was not measured. |
| **Cluster topology** | The lab runs in a single `kind` cluster, and all workload Pods run on one worker Node. |

---

## ⚠️ Words of Caution

This section outlines the points that require attention before running or adapting the lab:

- **Simulator, Not GPU Hardware:** The benchmarks run on a single Linux workstation with a two-Node kind cluster and the open-source CPU-based vLLM simulator ([llm-d-inference-sim](https://github.com/llm-d/llm-d-inference-sim) `v1.1.0`), and not on physical Graphics Processing Unit (GPU) hardware. The latency figures illustrate queueing and routing dynamics under controlled saturation. They are not claims about GPU throughput.
- **The Default Cluster Differs From the Measured Cluster:** Without the environment variables of the measured runs, the lab reports `Host: Legacy` routing and shows only a few socket trace events. Export the variables before `./setup.sh` to reproduce the stored evidence.
- **Monitor Aggregation `none` Is a Demonstration Setting:** It makes every packet produce a trace event, and Hubble then only reaches back a few seconds. Its effect on the measured latencies was not measured.
- **eBPF Host Routing and Istio:** The Cilium tuning guide notes an incompatibility between BPF Host Routing and Istio, citing [cilium/cilium#36022](https://github.com/cilium/cilium/issues/36022) (Istio Ambient Mode readiness probes). This lab runs Istio in gateway-only mode rather than Ambient Mode; the gateway stayed Ready and all benchmark requests succeeded.
- **The Swarm Client Opens a New Connection per Request:** The benchmark driver sends `Connection: close` with every request ([`demo/bench/bench_steering.py`](demo/bench/bench_steering.py)), so `socketLB` translates every request, and no figure in the lab benchmark covers reused connections.
- **The Socket-Map Bypass Is Not Part of the Lab Cluster:** It is not a feature of Cilium `v1.20.5`. It was measured in a separate experiment with the Node agent of the authors' separate open-source project, [ebpf-driven-dlp](https://github.com/g-greatdevaks/ebpf-driven-dlp).
- **The Bypass Slows Large Payloads:** With that agent, the throughput fell to `0.82` times that of no agent at 16 KiB and to `0.16` times at 10 MiB. The bypass also showed no measurable gain when every request opens a new connection, which is how the swarm client connects.
- **Flow Visibility Has a Cost on New Connections:** In the dataplane experiment, a request that opens its own connection took about 14% to 21% less time at the median with Hubble disabled. The lab keeps Hubble enabled on purpose.
- **The Deadline Is a Lab-Scale Value:** The route timeout of `2s` fits the compressed timings of the simulator. It is not a production recommendation.
- **Context-Window Routing Uses Static Labels in a Separate Pool:** The `context-length-aware` plugin reads a label on each Pod, and the scenario runs in a second pool with a second EPP. The main pool does not use the plugin.
- **The Apigee Emulator Is Not Production Apigee:** The Apigee documentation describes the emulator as a tool "for testing purposes" that "does not have identical functionality". The Apigee hop was not benchmarked, and Apigee does not choose replicas or read queue depth in this lab.
- **One Run of Three Rounds:** The quoted dataset is one run with `72` requests per route and scenario and `36` pipelines per route. The p99 over 72 samples is close to the slowest request.
- **One Worker Node:** All workload Pods, including the swarm client Pod, run on one worker Node of one cluster.
- **Busy Workstation:** During the in-cluster run, the workstation ran four kind clusters and was at its limit of inotify instances. `containerd` logged that it could not watch out-of-memory events for 23 containers and Pod sandboxes. All Pods were Running with zero restarts, and whether anything else was affected was not verified.
- **`Gateway` Status on kind:** Without a LoadBalancer controller, `kubectl get gateway` reports `PROGRAMMED=False` (`AddressNotAssigned`) even though the `http` listener is programmed and traffic flows through the Services of the gateway.
- **The Quoted Dataset Can Be Replaced:** Running `./demo/bench-incluster.sh results/incluster-20261210` replaces the committed dataset. This document and the slides quote that dataset, so both need an update afterwards.
- **Test Data Is Synthetic:** All prompts, multi-agent payloads, and telemetry fixtures are synthetic.

---

## 🏭 Production Tips

This section outlines recommendations for using the approach outside the lab. Each recommendation rests on something that was measured or read in this repository, which is named in brackets:

- **Validate on Real Model Servers:** Repeat the measurements on the target model servers and hardware before relying on the ratios (the lab uses a CPU-based simulator).
- **Treat the Ratios as Indicative:** Repeat the benchmark several times, and compare the routing outcome before the magnitudes (the three stored runs gave the same routing outcome with p99 ratios from `6.76x` to `8.46x` for one saturated replica).
- **Derive Route Timeouts From Measured Latency:** Choose a route timeout from the latency of the target model servers, and count the HTTP `504` responses per route (the value of `2s` in the lab lies between the idle latency and the wait behind a full queue of the simulator).
- **Bound the Retries of a Pipeline:** Limit the number of attempts per call, because every retry is an extra request to a pool that is already under load (`39` of the `213` attempts on the baseline deadline route were retries).
- **Reuse Connections Between Agents and the Gateway:** Prefer keep-alive connections where the client allows it (in the dataplane experiment, the hop took `0.462 ms` at p50 with keep-alive connections at 4,000 requests per second and `1.673 ms` with a new connection per request at 1,500 requests per second, on the Cilium profile of the lab).
- **Weigh Flow Visibility Against the Cost per Connection:** Keep Hubble where its flows are needed, and measure its cost with the connection behavior of the workload (disabling Hubble lowered the median time of connection-per-request traffic by about 14% to 21%, and that of keep-alive traffic by 2% to 5%).
- **Measure a Socket-Map Bypass With the Payload Sizes of the Workload:** Test small messages, streams, and large payloads separately, and check the tools that observe packets on the Pod device before relying on a bypass (the bypass helped up to 1 KiB on keep-alive connections, showed no measurable gain with a new connection per request, and slowed the hop from 16 KiB upward, and its effect on Hubble flow events and per-packet policy was not tested).
- **Check eBPF Host Routing Against the Istio Mode in Use:** Read the Cilium tuning guide and the linked issue before enabling `bpf.masquerade=true` next to Istio (the guide states an incompatibility, and the linked issue concerns ambient mode).
- **Declare the Context Window of Every Replica:** Label the Pods of a pool with different context windows, and enable filtering in the `context-length-aware` plugin (`24/36` long prompts failed on the baseline route of the heterogeneous pool, and none failed on the steered route).
- **Run API Management on an Apigee Runtime:** Use the emulator only to develop and test the API proxy (the documentation states that the emulator "does not have identical functionality").
- **Review the Availability of the EPP:** The lab runs one EPP replica ([`manifests/inference/epp-values.yaml`](manifests/inference/epp-values.yaml)). Every request on the steered route passes through it.
- **Keep the Versions Pinned:** Pin every chart, image, and CRD release, and change them deliberately ([`scripts/lib.sh`](scripts/lib.sh)).
- **Check the Dataplane State After Installation:** Run `./demo/check-ebpf-incluster.sh` to confirm what Cilium reports for the `kube-proxy` replacement, `Socket LB`, routing, and masquerading (the default cluster reports `Host: Legacy`, and the measured cluster reports `Host: BPF`).

---

## ⚠️ Limitations

This section outlines what the lab does not show, to provide a balanced overview. Each item was measured or read in this repository:

### 1. Simulator Scope

- **The Limit:** The model backend is a CPU-based simulator. Nothing was measured on GPU hardware or with a real model server.
- **Mitigation Strategy:** Repeat the benchmark on the target model servers.

### 2. No Latency Gain From the eBPF Layer

- **The Limit:** The lab benchmark does not isolate the latency of the eBPF layer. The separate experiment on a same-Node hop found Cilium within a few percent of `kindnet` with `kube-proxy` on keep-alive connections and 14% to 20% slower at p50 with a new connection per request. Among the single Cilium settings, only disabling Hubble changed the hop measurably, and native routing, eBPF host routing, and netkit showed no clear gain. That experiment ran on single-Node kind clusters on a busy workstation, with 3 repetitions per Cilium profile.
- **Trade-off:** The eBPF layer removes `kube-proxy` and the per-Pod sidecars. The benefit of the sidecarless layer that the lab measured is memory, and not latency.

### 3. Socket-Map Bypass Outside the Lab Cluster

- **The Limit:** Cilium `v1.20.5` has no socket-map bypass, and the lab cluster does not run one. The bypass was measured with the Node agent of the authors' separate open-source project, in observe mode, with one agent version. It slowed the hop for payloads from 16 KiB upward, and it showed no measurable gain when every request opens a new connection.
- **Trade-off:** The bypass helps small messages and token streams on established same-Node connections, and it costs throughput on large payloads.

### 4. Open Points of the Dataplane Sweep

- **The Limit:** The follow-up sweep of the dataplane experiment left the following points unverified:
  - Whether a socket-map redirect without any inspection avoids the loss on large payloads is not established. The cause of the slowdown was not separated into the per-byte walk of this agent and the `sk_msg` path of the kernel, and no inspection-free socket-map tool was run.
  - The payload and concurrency sweeps ran at maximum rate only. Latency at a fixed, lower rate was not measured for them.
  - The request-direction cells were not free of rule matches, and only three sizes were measured in that direction.
  - The streaming values are measured from Python processes, with one frame size pattern (64 to 256 bytes) and one pacing (200 microseconds).
  - Which part of Hubble costs time on new connections was not investigated, and Hubble Relay and the Hubble UI were not installed in the sweep. The comparison with `kindnet` and `kube-proxy` is across runs.
  - netkit was measured in 2 blocks only, with the VXLAN tunnel instead of native routing, and with freshly recreated Pods in each block.
  - The runs lasted 5 to 6 seconds per cell, with 3 repetitions, on a workstation with a 1-minute load average between 6 and 30. No statistical test was attempted.

### 5. New Connection per Request

- **The Limit:** The swarm client opens a new connection for every request. The lab benchmark therefore does not cover agents that reuse connections, and it pays the connection setup on every request.
- **Mitigation Strategy:** Measure with the connection behavior of the target agents.

### 6. Timeouts Without Knock-On Effects

- **The Limit:** The deadline scenarios reproduce HTTP `504` responses and stalled pipelines with a lab-scale route timeout of `2s`. A knock-on degradation of the healthy replicas was not measured.

### 7. Context Window by Static Labels

- **The Limit:** The context-window scenario runs in a separate pool, and the plugin reads static labels. The token count is the built-in estimate of the EPP, which can differ from the count of the model server near a boundary. In the main pool, the saturation signals are the queue depth and the KV-cache metric of the simulator (`vllm:kv_cache_usage_perc`).

### 8. Small Sample and Run-to-Run Variation

- **The Limit:** The quoted tables are one run of three rounds. Three rounds of 24 requests are too few to separate the decision overhead of the steered route from the run-to-run variation, and the p99 ratios differed between the three stored runs.

### 9. Single Node, Single Cluster

- **The Limit:** All workload Pods run on one worker Node of one cluster. The effect of spreading the swarm client and the model replicas over several Nodes or clusters was not measured.

### 10. Idle Sidecar Comparison

- **The Limit:** The sidecar memory was measured on one idle Pod (`33.3 MiB` in the quoted run, and `27.0 MiB` and `34.9 MiB` in the earlier runs). The figure for 100 Pods is a linear extrapolation, and not a measurement.

### 11. Apigee Emulator Only

- **The Limit:** The Apigee demo ran only on Apigee Emulator `2.0.4` using the Front Proxy pattern, and not on Apigee X or Apigee hybrid. Neither Gateway Extension production integration (`ApigeeBackendService` and `GCPTrafficExtension` on GKE Inference Gateway for Apigee X, or `APIMExtensionPolicy` on an Istio Gateway for Apigee hybrid) was run in this lab. The extra hop was not benchmarked, and a streamed request was not handled by the configured policies ([`apigee/README.md`](apigee/README.md)).
- **Mitigation Strategy:** Run the same API proxy on an Apigee runtime (or attach via the Gateway Extension pattern) before drawing conclusions about production behavior.

### 12. eBPF Host Routing Next to Istio

- **The Limit:** The measured cluster enables eBPF host routing (`bpf.masquerade=true`) while the Cilium tuning guide documents an incompatibility with Istio Ambient Mode ([cilium/cilium#36022](https://github.com/cilium/cilium/issues/36022)). This lab runs Istio in gateway-only mode rather than Ambient Mode; the gateway stayed Ready and all benchmark requests succeeded.

---

## 🧠 Key Takeaways

- **Default Load Balancing Does Not See Model State:** The `LEAST_REQUEST` policy of Envoy sent `16.7%` to `43.1%` of the single requests to saturated replicas, while the steered route sent none.
- **Model-Aware Steering Removed the Threshold Breaches:** The p99 latency dropped by `8.46x` and `4.52x` in the two saturation scenarios, with `0` breaches on the steered route.
- **Fanout-Join Pipelines Amplify One Slow Replica:** `24/36` three-stage pipelines breached the threshold on the baseline route, against `0/36` on the steered route.
- **With a Deadline, Latency Becomes Failure:** With a route timeout of `2s`, `17/72` requests returned HTTP `504` and `7/36` pipelines stalled on the baseline route, against none on the steered route.
- **A Router That Knows the Prompt Length Avoids Context-Window Rejections:** `24/36` long prompts failed with HTTP `400` on the baseline route of the heterogeneous pool, against `0/36` with the `context-length-aware` plugin.
- **eBPF Is on the Path, and It Is Not a Latency Fast Path Here:** The socket trace events show the translation of every connection, and Cilium was not faster than `kindnet` with `kube-proxy` on the same-Node hop.
- **The Hop Is Small Next to a Model Request:** The same-Node hop is about `0.17%` of the median model request of the lab (`0.393 / 235.5`).
- **A Socket-Map Bypass Is a Separate Mechanism With a Trade-off:** It helped small messages and token streams on connections that stay open, it showed no measurable gain with a new connection per request, it slowed large payloads, and it is not part of Cilium `v1.20.5` or of the lab cluster.
- **Flow Visibility Is the One Cilium Setting That Changed the Hop:** Disabling Hubble lowered the median time of connection-per-request traffic by about 14% to 21%, and the lab keeps Hubble enabled on purpose.
- **The Sidecarless Benefit Measured Here Is Memory:** The workload Pods carry no proxy memory, while an idle sidecar held `33.3 MiB` in its Pod.
- **API Management and Model-Aware Steering Are Separate Layers:** Apigee, shown here in the Apigee Emulator, decides which consumer may call and how much, and the gateway with the EPP decides which replica answers.
- **Existing Open-Source Projects Are Enough for the Steering:** The steering stack is composed entirely of open-source Cloud Native Computing Foundation (CNCF) and Kubernetes SIG-Network projects, with no custom proxy code.
- **The Numbers Are Indicative:** They come from a CPU-based simulator on one workstation, and the three stored runs gave different magnitudes.

---

## 👥 Speakers

### Anmol Krishan Sachdeva

- **Title**: Staff Architect and Delivery Executive, Google
- **LinkedIn**: [linkedin.com/in/greatdevaks](https://www.linkedin.com/in/greatdevaks)
- **X**: [@greatdevaks](https://x.com/greatdevaks)
- **GitHub**: [@g-greatdevaks](https://github.com/g-greatdevaks)

### Ayo Salawu

- **Title**: Senior Software Engineer, Google
- **LinkedIn**: [linkedin.com/in/ayo-salawu-b9b3015](https://www.linkedin.com/in/ayo-salawu-b9b3015/)
- **X**: [@cloudasal](https://x.com/cloudasal)

---

## ⚠️ Disclaimer

- The content and views presented during the session and in this repository are the authors' own and not of any organizations they are associated with or employed at.
- **The code shown in this repository is for illustration and educational purposes only.**
  - It is not production-grade; error handling, security, and scalability are not fully addressed.
- All test data is synthetic.
- This repository is the reference blueprint for the talk. Refer to the Limitations section before using it outside a test cluster.

---

## 📜 License

This repository is licensed under the [Apache License 2.0](LICENSE).

---

## 🙏 Acknowledgments

This lab is built on the work of the following projects:

- [Cilium](https://cilium.io/) and [Hubble](https://docs.cilium.io/en/stable/observability/hubble/), for the eBPF dataplane and the flow visibility.
- The [Kubernetes Gateway API](https://gateway-api.sigs.k8s.io/) and the [Gateway API Inference Extension](https://gateway-api-inference-extension.sigs.k8s.io/).
- [Istio](https://istio.io/) and Envoy, for the shared gateway proxy.
- [llm-d](https://github.com/llm-d/llm-d-router), for the Endpoint Picker and for [llm-d-inference-sim](https://github.com/llm-d/llm-d-inference-sim).
- [kind](https://kind.sigs.k8s.io/) and [Kubernetes](https://kubernetes.io/).
- [fortio](https://fortio.org/), for the load generator and the echo server of the dataplane experiment.
- The [Apigee Emulator](https://docs.cloud.google.com/apigee/docs/api-platform/local-development/vscode/manage-apigee-emulator), for the local runtime of the API proxy in the optional demo, and the [Apigee Extension Processor gRPC Sample](https://github.com/GoogleCloudPlatform/apigee-samples/tree/main/extension-processor-grpc) for the `ext_proc` integration reference.
