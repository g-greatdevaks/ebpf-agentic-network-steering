# In-cluster benchmark summary

- Generated (UTC): 2026-12-10T17:44:53Z; rounds: 3; cluster: `agentic-steering-v2`
- Swarm client: in-cluster Pod `swarm-client-5878bbcc89-zhmkf` on Node `agentic-steering-v2-worker`, gateway URL `http://agent-gateway-istio.agent-swarm.svc.cluster.local`
- Versions: {"cilium": "1.20.5", "gateway_api": "v1.7.0", "gaie": "v1.6.2", "istio_gateway": "1.30.9", "llmd_router": "v1.1.0", "llmd_inference_sim": "v1.1.0"}

## 1. Fanout bursts on the default routes (timeouts.request 120s)

All rounds pooled. Latency is measured in the swarm client Pod, in milliseconds, over HTTP 200 responses. A threshold breach is a response slower than 1500 ms or any non-200 response.

| Scenario | Route | Requests | HTTP status | p50 ms | p90 ms | p99 ms | Threshold breaches | Served by sim-0 / sim-1 / sim-2 | Share on saturated replicas |
|---|---|---|---|---|---|---|---|---|---|
| Balanced fanout | Envoy default (LEAST_REQUEST) | 72 | 200: 72 | 235.5 | 513.7 | 563.7 | 0 | 26 / 23 / 23 | no replica saturated |
| Balanced fanout | Steered (InferencePool + EPP) | 72 | 200: 72 | 236.2 | 454.1 | 540.4 | 0 | 21 / 26 / 25 | no replica saturated |
| One saturated replica | Envoy default (LEAST_REQUEST) | 72 | 200: 72 | 234.5 | 3873.9 | 5171.8 | 12 | 12 / 29 / 31 | 12/72 (16.7%) |
| One saturated replica | Steered (InferencePool + EPP) | 72 | 200: 72 | 294.9 | 582.8 | 611.4 | 0 | 0 / 39 / 33 | 0/72 (0.0%) |
| Two saturated replicas | Envoy default (LEAST_REQUEST) | 72 | 200: 72 | 303.1 | 4160.8 | 4650.1 | 29 | 14 / 17 / 41 | 31/72 (43.1%) |
| Two saturated replicas | Steered (InferencePool + EPP) | 72 | 200: 72 | 481.9 | 856.4 | 1027.7 | 0 | 0 / 0 / 72 | 0/72 (0.0%) |

## 2. One saturated replica, round by round

The same scenario split by round, to show the spread inside this run. Each cell covers 24 requests, so p99 is close to the slowest request of the round.

| Round | Route | Requests | HTTP status | p50 ms | p99 ms | Threshold breaches | Requests served by the saturated replica |
|---|---|---|---|---|---|---|---|
| 1 | Envoy default (LEAST_REQUEST) | 24 | 200: 24 | 248.7 | 4614.5 | 3 | 3 |
| 1 | Steered (InferencePool + EPP) | 24 | 200: 24 | 324.1 | 613.1 | 0 | 0 |
| 2 | Envoy default (LEAST_REQUEST) | 24 | 200: 24 | 226.0 | 5239.0 | 5 | 5 |
| 2 | Steered (InferencePool + EPP) | 24 | 200: 24 | 320.2 | 590.1 | 0 | 0 |
| 3 | Envoy default (LEAST_REQUEST) | 24 | 200: 24 | 232.7 | 4394.6 | 4 | 4 |
| 3 | Steered (InferencePool + EPP) | 24 | 200: 24 | 210.1 | 556.9 | 0 | 0 |

## 3. Three-stage agent pipelines on the default routes, one saturated replica

Planner, then three parallel workers, then a synthesizer (five requests per pipeline). vllm-sim-0 is saturated. A threshold breach is a pipeline slower than 3000 ms or with any non-200 response.

| Route | Pipelines with all calls HTTP 200 | p50 ms | p90 ms | p99 ms | Threshold breaches | Calls served by the saturated replica |
|---|---|---|---|---|---|---|
| Envoy default (LEAST_REQUEST) | 36/36 | 4549.7 | 8752.1 | 9643.7 | 24 | 35/180 (19.4%) |
| Steered (InferencePool + EPP) | 36/36 | 698.0 | 939.5 | 1063.7 | 0 | 0/180 (0.0%) |

## 4. Fanout bursts on the deadline routes (timeouts.request 2s on both), one saturated replica

Same burst as the one-saturated-replica scenario, sent to the deadline hostnames. Envoy answers HTTP 504 when the route timeout expires. A 504 response carries no replica name, so the last column counts HTTP 200 responses only. Latency percentiles also cover HTTP 200 responses only.

| Route | Requests | HTTP status | Failed requests | p50 ms | p90 ms | p99 ms | HTTP 200 served by sim-0 / sim-1 / sim-2 |
|---|---|---|---|---|---|---|---|
| Envoy default (LEAST_REQUEST) | 72 | 200: 55, 504: 17 | 17/72 (23.6%) | 187.4 | 381.1 | 490.4 | 0 / 23 / 32 |
| Steered (InferencePool + EPP) | 72 | 200: 72 | 0/72 (0.0%) | 272.4 | 545.3 | 655.4 | 0 / 36 / 36 |

## 5. Three-stage agent pipelines on the deadline routes (timeouts.request 2s), one saturated replica

Each call is attempted at most 2 times. A pipeline stalls when a call still fails after its last attempt; later stages are then not started. A pipeline without failures makes five HTTP attempts. Latency covers completed pipelines.

| Route | Pipelines | Completed | Stalled | Stalled at stage | HTTP attempts | Of which retries | HTTP status of attempts | p50 ms (completed) | p99 ms (completed) |
|---|---|---|---|---|---|---|---|---|---|
| Envoy default (LEAST_REQUEST) | 36 | 29 | 7 | fanout: 6, synthesizer: 1 | 213 | 39 | 200: 167, 504: 46 | 2461.3 | 6416.6 |
| Steered (InferencePool + EPP) | 36 | 36 | 0 | - | 180 | 0 | 200: 180 | 719.6 | 1139.6 |

## 6. Context-window scenario: prompts longer than one replica's context window

A second pool with two replicas of different context windows (--max-model-len 1024 and 8192). Long prompts fit only the 8192-token replica; short prompts fit both. The static route balances over a Kubernetes Service; the steered route uses a second Endpoint Picker with the context-length-aware plugin, which compares the request's estimated token count with the range each Pod declares in a label. Example body of a failed request: {"error":{"message":"This model's maximum context length is 1024 tokens. However, you requested 3110 tokens in the messages. Please reduce the length of the messages","type":"BadRequestError","param":

| Route | Prompt | Requests | HTTP status | Failed requests | HTTP 200 served by |
|---|---|---|---|---|---|
| Envoy default (LEAST_REQUEST) | long | 36 | 200: 12, 400: 24 | 24/36 (66.7%) | ctx-sim-large-7c5cb7cc7b-hrnrf: 12 |
| Envoy default (LEAST_REQUEST) | short | 36 | 200: 36 | 0/36 (0.0%) | ctx-sim-large-7c5cb7cc7b-hrnrf: 9, ctx-sim-small-dd9f5b7b4-hcdxf: 27 |
| Steered (InferencePool + EPP) | long | 36 | 200: 36 | 0/36 (0.0%) | ctx-sim-large-7c5cb7cc7b-hrnrf: 36 |
| Steered (InferencePool + EPP) | short | 36 | 200: 36 | 0/36 (0.0%) | ctx-sim-small-dd9f5b7b4-hcdxf: 36 |

## 7. Container memory (resident set size, MiB), one snapshot after the run

Read with crictl stats on the kind Nodes. Envoy sidecar containers in agent-swarm outside the gateway Pod: 0. The sidecar Pod in sidecar-compare receives no benchmark traffic, so its figure is an idle value.

| Container group | Containers | Mean RSS MiB |
|---|---|---|
| Cilium agent, one per Node | 2 | 159.7 |
| Shared Envoy gateway proxy, one Pod | 1 | 36.8 |
| Model container next to the sidecar, sidecar-compare | 1 | 13.1 |
| Shared Endpoint Picker (EPP), one Pod | 1 | 28.9 |
| Swarm client container, sidecarless, agent-swarm | 1 | 5.5 |
| Model container, sidecarless, per Pod, agent-swarm | 3 | 24.4 |
| Envoy sidecar container (istio-proxy), per Pod, sidecar-compare | 1 | 33.3 |

## 8. eBPF path evidence

See `ebpf-evidence.txt` in this directory.
