# Slide Outline: eBPF-Powered Agentic Network Steering

## Intent

This file maps the 22-slide talk deck (20 core talk slides and 2 appendix slides) built by [`build.py`](build.py). Measured numbers are loaded directly from the committed result files at build time so slides never drift from the raw datasets.

- **Event:** ONE Summit Japan 2026 (The Linux Foundation), Tokyo, Japan
- **Speakers:** Anmol Krishan Sachdeva (Staff Architect and Delivery Executive, Google) and Ayo Salawu (Senior Software Engineer, Google)
- **Repository:** https://github.com/g-greatdevaks/ebpf-agentic-network-steering

## Slide Sequence

| Slide | Title | Content |
| :-- | :-- | :-- |
| 1 | Cover | Clean title and speaker names (matching Talk 1). |
| 2 | Speakers | Portraits, roles, bios, LinkedIn, and X links. |
| 3 | Session Disclaimers and Scope | Personal views, synthetic data, single-cluster lab scope, and explanation of `llm-d-inference-sim`. |
| 4 | Agenda | Five parts: Swarms and the Routing Problem, Sidecarless eBPF-Powered Dataplane, Model-Aware L7 Steering, Live Demos and Measured Results, and API Management Layer. |
| 5 | What Is a Multi-Agent AI Swarm on Kubernetes? | Visual flow diagram defining multi-agent swarm (Planner -> 3 Workers -> Synthesizer), model replica (`vllm-sim-0..2`), and the swarm path. |
| 6 | Why Swarms Stall: Fanout-Join Amplification and KV-Cache State | Visual stall diagram, KV-cache bottlenecks, and plain-English straggler math (`1 - (2/3)^3 = 70.4%`). |
| 7 | Why Standard L7 Load Balancers and Autoscalers Fall Short | Visual showing Envoy `LEAST_REQUEST` blindness to external load, KEDA vs. per-request routing comparison, and the model-aware routing ecosystem (GAIE, llm-d Router, vLLM AIBrix, SGLang Router, vLLM Semantic Router). |
| 8 | Why Not a Per-Pod Service Mesh? The Memory Cost of Sidecars | Bridges L7 routing needs to our sidecarless design: idle sidecar RSS (`33.3 MiB/Pod`, `3.25 GiB` for 100 Pods) vs. `0 MiB` in workload Pods vs. shared Envoy + EPP, plus per-Node Cilium note. |
| 9 | Unified Blueprint: Combining Layer 1 and Layer 2 | Unified two-layer architecture diagram explaining why both layers exist: eBPF requires no per-Pod sidecars and substitutes for `kube-proxy` in the kernel (cannot read vLLM queues), while GAIE + llm-d EPP steers requests on live queues (on any CNI). |
| 10 | Layer 1: Sidecarless eBPF-Powered Dataplane | Packet flow diagram (`connect()` `socketLB`, `Host: BPF`, `Masquerading: BPF`, Hubble), meaning of `1,550` Pod vs. `0` ClusterIP connection-tracking entries, and Istio Ambient Mode note. |
| 11 | Layer 1 Measured: eBPF, Socket-Map Bypass, and Multi-Endpoint Gateway API | Cilium vs. kube-proxy (and why Hubble explains new-connection cost), socket-map bypass significance and payload/stream trade-offs (removed in Cilium v1.14), and 3-endpoint Gateway API + Envoy parallel keep-alive vs. no-keep-alive results. |
| 12 | Layer 2: Default Envoy Route vs. Model-Aware Steered Route | Side-by-side flow diagram comparing `static.swarm.local` (`LEAST_REQUEST`) against `steered.swarm.local` (GAIE `InferencePool` + llm-d EPP). |
| 13 | Live Demo 1: Sidecarless eBPF-Powered Dataplane and Hubble UI | Interactive runner for `check-ebpf-incluster.sh`, cluster object listing, and step-by-step Hubble UI walkthrough. |
| 14 | Live Demo 2: Saturation, Dynamic Steering, and Real Timeouts | Plain-English saturation burst and 2-second deadline timeout demo. |
| 15 | Measured Results: Tail Latency and Pipeline Impact | Grouped p99 chart and full latency table (`8.46x`, `4.52x`, `9.07x`). |
| 16 | Measured Results: Timeouts, Stalled Pipelines, and Context Window | 2-second `HTTPRoute` timeout (`timeouts.request: 2s`) HTTP 504s, stalled pipelines/retry inflation (max 2 attempts/call), and heterogeneous context-window HTTP 400 prevention (`llm-d.ai/context-length-range` labels + EPP filter). |
| 17 | API Management Layer: Why Add It and Architecture Variants | Why Envoy alone does not cover enterprise API management, why Apigee complements (rather than replaces) EPP, Gateway Extension (`ext_proc`, for production consideration) vs. Front Proxy (Emulator) diagram, and open-source equivalents for GKE Inference Gateway, Apigee, and Model Armor. |
| 18 | Live Demo 3: API Management Policies Ahead of Steered Inference | Interactive runner for `./apigee/scripts/demo.sh` (HTTP 200, 401, 429). |
| 19 | Key Takeaways and Practical Scope | Summary comparison table, four takeaways, and honest lab scope. |
| 20 | Thank You and Q&A | Both speakers' circular photos, names, roles, LinkedIn & X handles, repository URL, and scannable QR code (matching Talk 1). |
| 21 | Appendix A: Memory Footprint and Open-Source Stack | Full container RSS table and pinned open-source links. |
| 22 | Appendix B: Dataplane and Multi-Endpoint Gateway Measurements | Full 3-endpoint Gateway API + Envoy matrix, socket-map payload sweep, and Cilium single-knob tuning table. |

## Sources of the Numbers

| Slides | Source |
| :-- | :-- |
| 5, 6, 7, 12, 15, 16, 19 | `results/incluster-20261210/` |
| 8, 9, 10, 21 | `results/incluster-20261210/memory.csv` and `ebpf-evidence.txt` |
| 11, 22 | `experiments/dataplane/results/raw/` and `results/gateway-endpoints-20261210/summary.md` |
| 17, 18 | `apigee/README.md` |
