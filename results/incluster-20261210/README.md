# In-cluster benchmark dataset (2026-12-10)

## Intent

This folder holds one full benchmark run in which the swarm client ran inside the cluster, as a Pod, instead of on the workstation. It exists so that the measurements match the traffic the talk describes: Pod-to-Pod requests from agents to the gateway, on a sidecarless path. The files were produced by the commands in the "How to reproduce" section and were not edited by hand, except this `README.md` and `NOTES.md`.

## Scope

The run compares two ways of choosing a model replica behind the same Envoy gateway proxy on one workstation: the Envoy default (`LEAST_REQUEST` over a Kubernetes Service) and the steered route (Gateway API Inference Extension `InferencePool` with the llm-d Endpoint Picker). The model servers are `llm-d-inference-sim` simulators and every prompt is synthetic. The figures are not capacity figures and they do not measure the latency of the eBPF layer.

## Cluster

The run used the `kind` cluster `agentic-steering-v2`, built by the repository scripts with these settings:

- **Cluster name and host ports:** `CLUSTER_NAME=agentic-steering-v2`, `GATEWAY_HOST_PORT=28080`, `HUBBLE_UI_HOST_PORT=28120`.
- **Cilium options beyond the defaults:** `CILIUM_BPF_MASQUERADE=true` (Helm value `bpf.masquerade=true`) and `CILIUM_MONITOR_AGGREGATION=none` (Helm value `bpf.monitorAggregation=none`). The complete Helm values and the resulting `cilium-dbg status` lines are in `cluster-config.txt`.
- **Everything else:** identical to the default lab (`./setup.sh`), plus the swarm client Pod and the deadline routes (`./scripts/deploy-swarm-client.sh`).

The context-window scenario was deployed and measured after the main benchmark had finished (`./scripts/deploy-context-window.sh`), so its three extra Pods were not running during sections 1 to 5 of the report. `cluster-config.txt` and `ebpf-evidence.txt` were captured after it was deployed.

## Files

| File | Content |
|---|---|
| `report.html` | Self-contained report rendered from the files below. |
| `summary.md`, `summary.json` | The tables of the report in Markdown and JSON. |
| `meta.json` | Versions, simulator settings, thresholds, client location, deadline settings. |
| `requests.csv`, `distribution.csv`, `pipelines.csv` | The four scenarios of the original benchmark (default routes). |
| `deadline_requests.csv`, `deadline_pipelines.csv`, `deadline_pipeline_attempts.csv` | The two deadline scenarios (`timeouts.request: 2s` on both routes). |
| `context_window_requests.csv`, `context-window-pods.txt` | The context-window scenario and the two replicas it used. |
| `memory.csv` | Container memory snapshot taken after the main run. |
| `ebpf-evidence.txt` | Output of `./demo/check-ebpf-incluster.sh`. |
| `cluster-config.txt` | Cilium Helm values, Cilium status lines per Node, Helm releases. |
| `pod-placement.txt` | Pods of the `agent-swarm` namespace when the main run started. |
| `NOTES.md` | Design choices, source citations and limits. It is embedded in the report. |

## How to reproduce

```bash
export CLUSTER_NAME=agentic-steering-v2 GATEWAY_HOST_PORT=28080 HUBBLE_UI_HOST_PORT=28120
export CILIUM_BPF_MASQUERADE=true CILIUM_MONITOR_AGGREGATION=none

./setup.sh                             # cluster, Cilium, Gateway API, Istio gateway, EPP, simulators
./scripts/deploy-swarm-client.sh       # swarm client Pod and the two deadline routes
./demo/bench-incluster.sh results/incluster-20261210

./scripts/deploy-context-window.sh     # optional second pool for the context-window scenario
./demo/bench-context-window.sh results/incluster-20261210
./demo/check-ebpf-incluster.sh results/incluster-20261210/ebpf-evidence.txt
python3 ./demo/report_incluster.py --in results/incluster-20261210 --out results/incluster-20261210/report.html
```

Latencies vary between runs. The per-round table in the report shows the spread inside this run.
