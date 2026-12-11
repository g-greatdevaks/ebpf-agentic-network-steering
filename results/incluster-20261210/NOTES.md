NOTES AND LIMITS FOR THIS DATASET
=================================

Source citations name the file and line in the upstream repository at the pinned tag:
cilium v1.20.5, llm-d-router v1.1.0, llm-d-inference-sim v1.1.0.

1. Where the traffic runs
-------------------------
- The swarm driver ran in the swarm-client Pod (one container, no sidecar; namespace
  label istio-injection=disabled) on the worker Node. The gateway proxy Pod, the Endpoint
  Picker and the three simulator Pods ran on the same Node (pod-placement.txt).
- The driver called the gateway through its ClusterIP Service. ebpf-evidence.txt shows,
  for connections opened while it was captured, the Cilium socket-LB events
  "pre-xlate-fwd" (destination = ClusterIP) and "post-xlate-fwd" (destination = gateway
  Pod IP), and no connection-tracking entry addressed to the ClusterIP.
- The saturating background load is sent from the same Pod directly to simulator Pod
  addresses (headless Service names). It stands for other tenants of a replica and does
  not pass through the gateway.

2. What the eBPF evidence does and does not show
------------------------------------------------
- Shown: kube-proxy is absent; Cilium reports "KubeProxyReplacement: True",
  "Socket LB: Enabled", "Socket LB Coverage: Full", "Routing: ... Host: BPF" and
  "Masquerading: BPF"; the cgroup programs cil_sock4_connect and cil_sock4_getpeername
  are attached; the swarm client's connect() calls to the gateway Service are
  translated to the gateway Pod address at the socket.
- Not shown: any latency figure for the eBPF layer. Nothing in this dataset isolates
  the cost or the saving of socket LB or of eBPF host routing.
- Not present in Cilium v1.20.5: a sockmap or sockops program that redirects data
  between two local sockets and bypasses the TCP/IP stack. A case-insensitive search
  for "sockops", "sock_ops", "sockmap" and "sk_msg" in Documentation/, bpf/, pkg/option/,
  daemon/ and install/ matches only the kernel header bpf/include/linux/bpf.h. Socket LB
  is a different mechanism: it rewrites the destination address once, at connect()
  time; the packets of the connection still traverse the TCP/IP stack.
- eBPF host routing and Istio: Documentation/operations/performance/tuning.rst line 190
  states "BPF Host Routing is incompatible with Istio (see :gh-issue:`36022` for
  details)." Issue 36022 is titled "Incompatibility between Istio ambient mode readiness
  probes and Cilium eBPF Routing". This cluster runs Istio only as a gateway controller,
  plus one sidecar-injected comparison Pod; it does not run ambient mode. Observed with
  "Host: BPF": the gateway Pod stayed Ready, every request of the main benchmark on the
  default routes returned HTTP 200, and a request to the sidecar-injected Pod returned
  HTTP 200 with "server: istio-envoy" (ebpf-evidence.txt, section 9). This is an
  observation on this cluster, not a statement that the combination is supported.
- Why socket-LB events can appear to be missing: (a) bpf/lib/trace_sock.h lines 94-157:
  with monitor aggregation enabled (chart default "medium") only connect-initiated
  events are emitted and they are rate-limited to one per aggregation interval, so this
  cluster sets bpf.monitorAggregation=none; (b) "cilium-dbg monitor -t trace-sock"
  printed no events here without "-v"; (c) a client outside the cluster that enters
  through a NodePort opens no socket inside a Pod, so there is nothing to translate.

3. Deadline scenarios
---------------------
- Mechanism: HTTPRoute timeouts.request, identical (2s) on the static and the steered
  deadline route (manifests/gateway/httproute-deadline.yaml). A route timeout is
  enforced by the gateway for every caller and Envoy answers HTTP 504, which can be
  counted per route; a client-side deadline would only surface as a client exception.
- Value: the simulator's timings are compressed. On idle replicas the swarm requests
  of this run took about 0.2 s to 0.6 s (balanced scenario, p50 to p99), and the lab
  threshold for one request is 1.5 s. 2s is above that and below the wait behind the
  full queue of the saturated replica (about 4 s to 5 s at p99 on the static route).
  It is a lab-scale value, not a production recommendation.
- Pipelines: every call is attempted at most twice. A pipeline is counted as stalled
  when a call fails on both attempts; its later stages are not started. Retries are
  extra requests, visible as "HTTP attempts" above five per pipeline.
- The default routes keep timeouts.request: 120s; on them every request of this run
  returned HTTP 200 and the damage shows as latency only.

4. Queue depth and context saturation: what the Endpoint Picker reads
---------------------------------------------------------------------
- The main pool uses the chart default plugins (observed in ConfigMap
  agent-model-pool-epp): queue-scorer (weight 2), kv-cache-utilization-scorer
  (weight 2), prefix-cache-scorer (weight 3). The same defaults are in
  llm-d-router pkg/epp/config/loader/defaults.go lines 51-54.
- Metric names scraped from each replica (llm-d-router
  pkg/epp/framework/plugins/datalayer/extractor/metrics/factories.go lines 121-127):
  vllm:num_requests_waiting, vllm:num_requests_running, vllm:kv_cache_usage_perc.
- queue-scorer: min-max normalised waiting-queue size
  (.../scheduling/scorer/queuedepth/queue.go lines 110-115).
- kv-cache-utilization-scorer: score = 1 - KV-cache usage
  (.../scheduling/scorer/kvcacheutilization/kvcache_utilization.go line 93).
- In the simulator, vllm:kv_cache_usage_perc = used blocks / --kv-cache-size
  (llm-d-inference-sim pkg/kvcache/block_cache.go lines 318 and 362), and blocks are
  built from the prompt tokens of the requests in progress (pkg/kvcache/kv_cache.go
  line 107). In this lab it is therefore the share of the 256-block KV cache held by
  the prompts currently being served: a live memory-occupancy signal, not a comparison
  of one request with the model's context window.
- The default Endpoint Picker configuration contains no plugin that looks at the
  context window. In scenarios 1 to 5, "context saturation" is represented by
  vllm:kv_cache_usage_perc (together with queue depth).

5. Context-window scenario
--------------------------
- The simulator enforces --max-model-len on the prompt: a request is rejected with
  HTTP 400 when prompt tokens + 1 exceed it (llm-d-inference-sim
  pkg/common/utils.go lines 45-49 and pkg/endpoint/request.go lines 239-244). The
  rejection changes no load metric that the default scorers read.
- llm-d-router v1.1.0 ships a plugin of type "context-length-aware"
  (.../scheduling/scorer/contextlengthaware/context_length_aware.go lines 39-42). It
  compares the request's token count with a "min-max" range that each Pod declares in
  the label llm-d.ai/context-length-range, and with enableFiltering it removes Pods
  whose range does not contain the request (same file, lines 206-221; README.md lines
  18-28). It is not part of the default configuration.
- The scenario uses a second pool (manifests/context-window/): replicas with
  --max-model-len 1024 and 8192, labelled "0-1024" and "0-8192", and a second Endpoint
  Picker with that plugin and enableFiltering: true. Long prompts were counted by the
  simulator as 3110 tokens (the 400 response says so); short prompts fit both.
- What this shows: a load balancer that does not look at the request sends oversized
  prompts to a replica that must reject them, and a router that knows prompt length
  and each replica's window does not. What it does not show: detection of a live,
  changing saturation level. The ranges are static labels, and the token count is the
  Endpoint Picker's built-in estimate (README.md lines 124-127: "approximates 4 bytes
  per token"), which can differ from the model server's count near a boundary.

6. General limits
-----------------
- One machine, one two-Node kind cluster, simulators instead of model servers,
  synthetic prompts, one run of three rounds (72 requests per route and scenario,
  36 pipelines per route). p99 over 72 samples is close to the slowest request.
- The memory figures are one snapshot; the sidecar Pod is idle, so its figure is a
  lower bound for a sidecar that carries traffic.
- With bpf.monitorAggregation=none every packet produces a trace event (Hubble reported
  about 750 flows per second and a full 4095-flow ring buffer while the evidence was
  captured), so Hubble only reaches back a few seconds on this cluster. The default lab
  cluster keeps the chart default (medium). The effect of this setting on the measured
  latencies was not measured.

7. Host condition during the run
--------------------------------
- The workstation ran four kind clusters and was at its inotify instance limit
  (fs.inotify.max_user_instances = 256). containerd on the Nodes of this cluster logged
  "failed to watch oom events ... failed to create inotify fd: too many open files" for
  23 containers and Pod sandboxes, among them the gateway proxy, the sidecar comparison
  Pod, the swarm client and the context-window Pods. All Pods were Running with zero
  restarts and served the run. Whether anything other than the out-of-memory event
  watch of those containers was affected was not verified.
