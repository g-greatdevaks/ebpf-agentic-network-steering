#!/usr/bin/env python3
"""Multi-agent swarm steering driver and interleaved benchmark harness.

Uses only the Python 3 standard library. Drives OpenAI-compatible
/v1/chat/completions traffic through an Envoy Gateway API proxy comparing:
  - static.swarm.local  -> Kubernetes Service (default Envoy LEAST_REQUEST L7)
  - steered.swarm.local -> GAIE InferencePool + llm-d EPP (queue + KV-cache aware)

The driver runs in one of two places:
  - on the workstation (default): replicas are reached through kubectl port-forward and
    the gateway through the kind NodePort mapping;
  - inside the cluster (--in-cluster): the driver runs in the swarm-client Pod, reaches
    replicas through the headless Service DNS names and the gateway through its
    in-cluster Service, so every request is Pod-to-Pod traffic. demo/bench-incluster.sh
    pipes this file into the Pod; nothing but the Python standard library is needed.
"""

from __future__ import annotations

import argparse
import concurrent.futures
import csv
import datetime
import http.client
import json
import os
import platform
import re
import statistics
import subprocess
import sys
import threading
import time
import urllib.parse
import urllib.request
from typing import Any


MODEL_NAME = "Qwen/Qwen2.5-7B-Instruct"
REPLICAS = ["vllm-sim-0", "vllm-sim-1", "vllm-sim-2"]
POD_PORTS = {"vllm-sim-0": 18200, "vllm-sim-1": 18201, "vllm-sim-2": 18202}
# Base URL per replica; filled in by PortForwardManager (workstation) or
# InClusterPodAccess (swarm-client Pod).
POD_URLS: dict[str, str] = {}

# Hostnames of the two default routes (timeouts.request: 120s) and of the two
# deadline routes (same backends, short timeouts.request; see
# manifests/gateway/httproute-deadline.yaml).
ROUTE_HOSTS = {
    ("static", False): "static.swarm.local",
    ("dynamic", False): "steered.swarm.local",
    ("static", True): "static-deadline.swarm.local",
    ("dynamic", True): "steered-deadline.swarm.local",
}

# Hostnames of the context-window scenario (manifests/context-window/): a second pool
# whose two replicas have context windows of 1024 and 8192 tokens.
CONTEXT_HOSTS = {
    "static": "static-context.swarm.local",
    "dynamic": "steered-context.swarm.local",
}

# Synthetic multi-agent role prompts (zero sensitive data).
AGENT_SYSTEM_PREFIXES = [
    "You are the Topology Planner agent in a Kubernetes multi-agent swarm. Produce routing graphs.",
    "You are the Telemetry Correlator agent in a Kubernetes multi-agent swarm. Rank anomalous pods.",
    "You are the Policy Verifier agent in a Kubernetes multi-agent swarm. Validate SLA constraints.",
    "You are the Capacity Forecaster agent in a Kubernetes multi-agent swarm. Estimate queue growth.",
    "You are the Incident Synthesizer agent in a Kubernetes multi-agent swarm. Summarize mitigations.",
    "You are the Canary Auditor agent in a Kubernetes multi-agent swarm. Inspect tail latency shifts.",
]

SHARED_SYSTEM_PREFIX = AGENT_SYSTEM_PREFIXES[0]

# Long synthetic context. Measured effect with max-num-seqs=4: four running requests hold
# 75.8% of the 256-block KV cache (vllm:kv_cache_usage_perc) and further requests queue.
HEAVY_CONTEXT_BODY = (
    "Telemetry snapshot window cluster-edge-west-04 node-pool inference-a "
    "active_workflows 128 queue_depth_series 1 2 4 6 8 5 3 7 9 11 8 4 "
    "kv_cache_blocks_allocated 12 18 24 31 42 49 54 58 60 62 "
    "recent_events retry_timeout upstream_reset context_eviction prefix_miss. "
    * 16
)


def sanitize_kernel_release(rel: str) -> str:
    """Keep only the upstream semantic Linux kernel version (strip distro/host suffixes)."""
    return re.sub(r"-.*$", "", rel)


def parse_prometheus_metrics(text: str) -> dict[str, float]:
    """Parse Prometheus exposition text into summed metric values by metric name."""
    totals: dict[str, float] = {}
    for line in text.splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        parts = line.split()
        if len(parts) < 2:
            continue
        raw_name = parts[0]
        metric_name = raw_name.split("{", 1)[0]
        try:
            val = float(parts[-1])
        except ValueError:
            continue
        totals[metric_name] = totals.get(metric_name, 0.0) + val
    return totals


def fetch_metrics(pod: str, timeout: float = 2.0) -> dict[str, float]:
    """Scrape /metrics from one replica (port-forwarded or reached by Pod DNS name)."""
    base = POD_URLS.get(pod)
    if not base:
        return {}
    url = f"{base}/metrics"
    try:
        with urllib.request.urlopen(url, timeout=timeout) as resp:
            body = resp.read().decode("utf-8", errors="replace")
        return parse_prometheus_metrics(body)
    except Exception:
        return {}


def get_completed_requests(metrics: dict[str, float]) -> int:
    """Return total completed inference requests from vLLM simulator metrics."""
    for key in (
        "vllm:e2e_request_latency_seconds_count",
        "vllm:request_success_total",
        "vllm:time_to_first_token_seconds_count",
    ):
        if key in metrics:
            return int(round(metrics[key]))
    return 0


def send_completion(
    host_port: str,
    host_header: str,
    prompt: str,
    max_tokens: int = 24,
    timeout: float = 30.0,
    system_prefix: str = SHARED_SYSTEM_PREFIX,
) -> dict[str, Any]:
    """Send one OpenAI-compatible /v1/chat/completions request."""
    parsed = urllib.parse.urlparse(host_port)
    netloc_host = parsed.hostname or "127.0.0.1"
    netloc_port = parsed.port or 80
    payload = json.dumps(
        {
            "model": MODEL_NAME,
            "messages": [
                {"role": "system", "content": system_prefix},
                {"role": "user", "content": prompt},
            ],
            "max_tokens": max_tokens,
            "temperature": 0.1,
        }
    ).encode("utf-8")

    headers = {
        "Content-Type": "application/json",
        "Host": host_header,
        "Connection": "close",
    }

    t0 = time.perf_counter()
    status = 0
    upstream_ms = -1.0
    served_pod = ""
    err = ""
    detail = ""
    try:
        conn = http.client.HTTPConnection(netloc_host, netloc_port, timeout=timeout)
        conn.request("POST", "/v1/chat/completions", body=payload, headers=headers)
        resp = conn.getresponse()
        status = resp.status
        served_pod = resp.getheader("x-inference-pod") or ""
        up_hdr = resp.getheader("x-envoy-upstream-service-time")
        if up_hdr is not None:
            try:
                upstream_ms = float(up_hdr)
            except ValueError:
                upstream_ms = -1.0
        body = resp.read()
        if status != 200:
            detail = " ".join(body.decode("utf-8", errors="replace").split())[:200]
        conn.close()
    except Exception as exc:
        err = type(exc).__name__
    elapsed_ms = (time.perf_counter() - t0) * 1000.0
    return {
        "status": status,
        "served_pod": served_pod,
        "latency_ms": round(elapsed_ms, 2),
        "upstream_ms": round(upstream_ms, 2) if upstream_ms >= 0 else -1.0,
        "error": err,
        "detail": detail,
    }


class PortForwardManager:
    """Manages kubectl port-forward subprocesses for replica metrics and saturation."""

    def __init__(self, context: str, namespace: str) -> None:
        self.context = context
        self.namespace = namespace
        self.procs: list[subprocess.Popen[bytes]] = []

    def __enter__(self) -> "PortForwardManager":
        targets: list[tuple[str, int, int]] = [
            (f"pod/{pod}", port, 8000) for pod, port in POD_PORTS.items()
        ]

        for target, local_port, remote_port in targets:
            cmd = [
                "kubectl",
                "--context",
                self.context,
                "-n",
                self.namespace,
                "port-forward",
                target,
                f"{local_port}:{remote_port}",
            ]
            proc = subprocess.Popen(
                cmd,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
            self.procs.append(proc)

        for pod, port in POD_PORTS.items():
            POD_URLS[pod] = f"http://127.0.0.1:{port}"

        # Wait until all 3 simulator metrics ports respond.
        deadline = time.time() + 15.0
        while time.time() < deadline:
            if all(fetch_metrics(pod, timeout=1.0) for pod in REPLICAS):
                return self
            time.sleep(0.3)
        raise RuntimeError("Timed out waiting for kubectl port-forward to vllm-sim pods.")

    def __exit__(self, *_args: Any) -> None:
        for proc in self.procs:
            proc.terminate()
        for proc in self.procs:
            try:
                proc.wait(timeout=3.0)
            except subprocess.TimeoutExpired:
                proc.kill()


class InClusterPodAccess:
    """Reaches each replica by its StatefulSet DNS name from inside the cluster."""

    def __init__(self, namespace: str) -> None:
        self.namespace = namespace

    def __enter__(self) -> "InClusterPodAccess":
        for pod in REPLICAS:
            POD_URLS[pod] = (
                f"http://{pod}.vllm-sim-headless.{self.namespace}.svc.cluster.local:8000"
            )
        deadline = time.time() + 30.0
        while time.time() < deadline:
            if all(fetch_metrics(pod, timeout=1.0) for pod in REPLICAS):
                return self
            time.sleep(0.5)
        raise RuntimeError("Timed out waiting for vllm-sim pods through the headless Service.")

    def __exit__(self, *_args: Any) -> None:
        return None


def pod_access(args: argparse.Namespace) -> Any:
    """Pick how the driver reaches individual replicas."""
    if args.in_cluster:
        return InClusterPodAccess(args.namespace)
    return PortForwardManager(args.context, args.namespace)


class ReplicaSaturator:
    """Pins realistic heavy long-context inference load directly onto target replicas."""

    def __init__(self, target_concurrency: dict[str, int], max_tokens: int = 96) -> None:
        self.target_concurrency = target_concurrency
        self.max_tokens = max_tokens
        self.stop_event = threading.Event()
        self.threads: list[threading.Thread] = []
        self.lock = threading.Lock()
        self.sent_counts: dict[str, int] = {p: 0 for p in REPLICAS}

    def start(self, warmup_sec: float = 2.0) -> None:
        self.stop_event.clear()
        for pod, workers in self.target_concurrency.items():
            base_url = POD_URLS[pod]
            for idx in range(workers):
                t = threading.Thread(
                    target=self._worker,
                    args=(pod, base_url, idx),
                    daemon=True,
                )
                t.start()
                self.threads.append(t)
        if self.threads and warmup_sec > 0:
            time.sleep(warmup_sec)

    def _worker(self, pod: str, base_url: str, worker_idx: int) -> None:
        seq = 0
        while not self.stop_event.is_set():
            seq += 1
            prompt = f"[heavy-context-{pod}-w{worker_idx}-{seq}] {HEAVY_CONTEXT_BODY}"
            res = send_completion(
                base_url,
                "localhost",
                prompt,
                max_tokens=self.max_tokens,
                timeout=30.0,
                system_prefix=SHARED_SYSTEM_PREFIX,
            )
            if res["status"] == 200:
                with self.lock:
                    self.sent_counts[pod] += 1

    def snapshot_counts(self) -> dict[str, int]:
        with self.lock:
            return dict(self.sent_counts)

    def stop_and_drain(self, wait_drain_sec: float = 20.0) -> None:
        self.stop_event.set()
        for t in self.threads:
            t.join(timeout=wait_drain_sec)
        self.threads.clear()
        # Wait until all replicas drain running + waiting queues back to zero.
        deadline = time.time() + wait_drain_sec
        while time.time() < deadline:
            busy = False
            for pod in REPLICAS:
                m = fetch_metrics(pod, timeout=1.5)
                if (
                    m.get("vllm:num_requests_running", 0.0) > 0
                    or m.get("vllm:num_requests_waiting", 0.0) > 0
                ):
                    busy = True
                    break
            if not busy:
                break
            time.sleep(0.25)
        time.sleep(0.5)


def percentile(values: list[float], pct: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    k = (len(ordered) - 1) * (pct / 100.0)
    f = int(k)
    c = min(f + 1, len(ordered) - 1)
    if f == c:
        return ordered[f]
    return ordered[f] + (ordered[c] - ordered[f]) * (k - f)


def sample_cluster_state() -> dict[str, dict[str, float]]:
    state: dict[str, dict[str, float]] = {}
    for pod in REPLICAS:
        m = fetch_metrics(pod, timeout=1.5)
        state[pod] = {
            "running": m.get("vllm:num_requests_running", 0.0),
            "waiting": m.get("vllm:num_requests_waiting", 0.0),
            "kv_cache_pct": round(m.get("vllm:kv_cache_usage_perc", 0.0) * 100.0, 2),
            "completed": float(get_completed_requests(m)),
        }
    return state


def run_burst_window(
    gateway_url: str,
    mode: str,
    total_requests: int,
    concurrency: int,
    max_tokens: int,
    sla_ms: float,
    saturator: ReplicaSaturator | None,
    prompt_tag: str,
    deadline_route: bool = False,
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Run one burst window against static or steered route and collect telemetry."""
    host_header = ROUTE_HOSTS[(mode, deadline_route)]

    before_metrics = {p: fetch_metrics(p) for p in REPLICAS}
    before_sat = saturator.snapshot_counts() if saturator else {p: 0 for p in REPLICAS}

    # Background telemetry sampler during the burst window.
    telemetry_stop = threading.Event()
    samples: list[dict[str, dict[str, float]]] = []

    def _sampler() -> None:
        while not telemetry_stop.is_set():
            samples.append(sample_cluster_state())
            time.sleep(0.25)

    sampler_thread = threading.Thread(target=_sampler, daemon=True)
    sampler_thread.start()

    results: list[dict[str, Any]] = []

    def _one_req(req_idx: int) -> dict[str, Any]:
        # Distinct specialist agent roles across swarm workers.
        sys_prefix = AGENT_SYSTEM_PREFIXES[req_idx % len(AGENT_SYSTEM_PREFIXES)]
        prompt = (
            f"Agent worker-{req_idx % 8} task {prompt_tag}-{req_idx}: "
            "Evaluate pod saturation metrics and propose traffic weights for tier-1 model endpoints. "
            "Provide a concise summary."
        )
        res = send_completion(
            gateway_url,
            host_header,
            prompt,
            max_tokens=max_tokens,
            timeout=30.0,
            system_prefix=sys_prefix,
        )
        res["req_idx"] = req_idx
        res["sla_breach"] = int(res["status"] != 200 or res["latency_ms"] > sla_ms)
        return res

    with concurrent.futures.ThreadPoolExecutor(max_workers=concurrency) as pool:
        futs = [pool.submit(_one_req, i) for i in range(total_requests)]
        for fut in concurrent.futures.as_completed(futs):
            results.append(fut.result())

    telemetry_stop.set()
    sampler_thread.join(timeout=2.0)

    after_metrics = {p: fetch_metrics(p) for p in REPLICAS}
    after_sat = saturator.snapshot_counts() if saturator else {p: 0 for p in REPLICAS}

    # Exact swarm-originated request distribution directly from x-inference-pod response header.
    pod_hits: dict[str, int] = {p: 0 for p in REPLICAS}
    for r in results:
        sp = r.get("served_pod", "")
        if sp in pod_hits:
            pod_hits[sp] += 1
    if sum(pod_hits.values()) == 0 and not deadline_route:
        for pod in REPLICAS:
            total_delta = get_completed_requests(after_metrics[pod]) - get_completed_requests(
                before_metrics[pod]
            )
            sat_delta = after_sat[pod] - before_sat[pod]
            pod_hits[pod] = max(0, total_delta - sat_delta)

    # Normalize minor async overlap from in-flight saturator completions to total ok count.
    ok_count = sum(1 for r in results if r["status"] == 200)
    avg_waiting: dict[str, float] = {}
    avg_kv_pct: dict[str, float] = {}
    for pod in REPLICAS:
        w_vals = [s[pod]["waiting"] for s in samples if pod in s]
        k_vals = [s[pod]["kv_cache_pct"] for s in samples if pod in s]
        avg_waiting[pod] = round(statistics.mean(w_vals), 2) if w_vals else 0.0
        avg_kv_pct[pod] = round(statistics.mean(k_vals), 2) if k_vals else 0.0

    latencies = [r["latency_ms"] for r in results if r["status"] == 200]
    status_counts: dict[str, int] = {}
    for r in results:
        key = str(r["status"]) if r["status"] else f"client_error:{r['error']}"
        status_counts[key] = status_counts.get(key, 0) + 1
    summary = {
        "mode": mode,
        "status_counts": status_counts,
        "ok": ok_count,
        "total": total_requests,
        "sla_breaches": sum(r["sla_breach"] for r in results),
        "p50_ms": round(percentile(latencies, 50), 1),
        "p90_ms": round(percentile(latencies, 90), 1),
        "p99_ms": round(percentile(latencies, 99), 1),
        "mean_ms": round(statistics.mean(latencies), 1) if latencies else 0.0,
        "pod_hits": pod_hits,
        "avg_waiting": avg_waiting,
        "avg_kv_pct": avg_kv_pct,
    }
    return results, summary


def run_agent_pipelines(
    gateway_url: str,
    mode: str,
    num_pipelines: int,
    concurrency: int,
    sla_ms: float,
    saturator: ReplicaSaturator | None,
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Run 3-stage multi-agent DAG pipelines (Planner -> 3 parallel Workers -> Synthesizer)."""
    host_header = ROUTE_HOSTS[(mode, False)]

    def _one_pipeline(pipe_idx: int) -> dict[str, Any]:
        t_start = time.perf_counter()
        # Stage 1: Planner
        r_plan = send_completion(
            gateway_url,
            host_header,
            f"Pipeline {pipe_idx} Planner: Decompose cluster anomaly triage into 3 specialist subtasks.",
            max_tokens=16,
        )
        # Stage 2: 3 parallel specialist workers (fanout-join bottlenecked by slowest worker)
        with concurrent.futures.ThreadPoolExecutor(max_workers=3) as wpool:
            wfuts = [
                wpool.submit(
                    send_completion,
                    gateway_url,
                    host_header,
                    f"Pipeline {pipe_idx} Worker-{w}: Inspect telemetry shard {w} and compute anomaly score.",
                    20,
                )
                for w in range(3)
            ]
            w_res = [f.result() for f in wfuts]
        fanout_max = max(r["latency_ms"] for r in w_res)
        # Stage 3: Synthesizer
        r_synth = send_completion(
            gateway_url,
            host_header,
            f"Pipeline {pipe_idx} Synthesizer: Merge 3 worker findings into final routing directive.",
            max_tokens=16,
        )
        total_ms = (time.perf_counter() - t_start) * 1000.0
        all_ok = r_plan["status"] == 200 and r_synth["status"] == 200 and all(
            r["status"] == 200 for r in w_res
        )
        return {
            "pipeline_idx": pipe_idx,
            "planner_ms": round(r_plan["latency_ms"], 2),
            "fanout_max_ms": round(fanout_max, 2),
            "synth_ms": round(r_synth["latency_ms"], 2),
            "total_ms": round(total_ms, 2),
            "all_ok": int(all_ok),
            "sla_breach": int((not all_ok) or total_ms > sla_ms),
            "served_pods": [r_plan.get("served_pod", ""), *[r.get("served_pod", "") for r in w_res], r_synth.get("served_pod", "")],
        }

    rows: list[dict[str, Any]] = []
    with concurrent.futures.ThreadPoolExecutor(max_workers=concurrency) as pool:
        futs = [pool.submit(_one_pipeline, i) for i in range(num_pipelines)]
        for fut in concurrent.futures.as_completed(futs):
            rows.append(fut.result())

    pod_hits: dict[str, int] = {p: 0 for p in REPLICAS}
    for row in rows:
        for sp in row.pop("served_pods", []):
            if sp in pod_hits:
                pod_hits[sp] += 1
    totals = [r["total_ms"] for r in rows if r["all_ok"]]
    summary = {
        "mode": mode,
        "ok": sum(r["all_ok"] for r in rows),
        "total": num_pipelines,
        "sla_breaches": sum(r["sla_breach"] for r in rows),
        "p50_ms": round(percentile(totals, 50), 1),
        "p90_ms": round(percentile(totals, 90), 1),
        "p99_ms": round(percentile(totals, 99), 1),
        "mean_ms": round(statistics.mean(totals), 1) if totals else 0.0,
        "pod_hits": pod_hits,
    }
    return rows, summary


def run_deadline_pipelines(
    gateway_url: str,
    mode: str,
    num_pipelines: int,
    concurrency: int,
    max_attempts: int,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Run 3-stage pipelines through the deadline routes with a bounded retry per call.

    Every call may be attempted max_attempts times. A stage whose call still fails after
    the last attempt stalls the pipeline: later stages are not started, as an agent
    framework would do when a tool call exhausts its retries. Returns one row per
    pipeline and one row per HTTP attempt.
    """
    host_header = ROUTE_HOSTS[(mode, True)]
    attempt_rows: list[dict[str, Any]] = []
    lock = threading.Lock()

    def _call(pipe_idx: int, stage: str, prompt: str, max_tokens: int) -> bool:
        for attempt in range(1, max_attempts + 1):
            res = send_completion(gateway_url, host_header, prompt, max_tokens=max_tokens)
            with lock:
                attempt_rows.append(
                    {
                        "mode": mode,
                        "pipeline_idx": pipe_idx,
                        "stage": stage,
                        "attempt": attempt,
                        "served_pod": res["served_pod"],
                        "status": res["status"],
                        "latency_ms": res["latency_ms"],
                        "error": res["error"],
                    }
                )
            if res["status"] == 200:
                return True
        return False

    def _one_pipeline(pipe_idx: int) -> dict[str, Any]:
        t_start = time.perf_counter()
        stalled_stage = ""
        if not _call(
            pipe_idx,
            "planner",
            f"Pipeline {pipe_idx} Planner: Decompose cluster anomaly triage into 3 specialist subtasks.",
            16,
        ):
            stalled_stage = "planner"
        if not stalled_stage:
            with concurrent.futures.ThreadPoolExecutor(max_workers=3) as wpool:
                wfuts = [
                    wpool.submit(
                        _call,
                        pipe_idx,
                        f"worker-{w}",
                        f"Pipeline {pipe_idx} Worker-{w}: Inspect telemetry shard {w} and compute anomaly score.",
                        20,
                    )
                    for w in range(3)
                ]
                if not all(f.result() for f in wfuts):
                    stalled_stage = "fanout"
        if not stalled_stage and not _call(
            pipe_idx,
            "synthesizer",
            f"Pipeline {pipe_idx} Synthesizer: Merge 3 worker findings into final routing directive.",
            16,
        ):
            stalled_stage = "synthesizer"
        return {
            "mode": mode,
            "pipeline_idx": pipe_idx,
            "completed": int(not stalled_stage),
            "stalled_stage": stalled_stage,
            "total_ms": round((time.perf_counter() - t_start) * 1000.0, 2),
        }

    rows: list[dict[str, Any]] = []
    with concurrent.futures.ThreadPoolExecutor(max_workers=concurrency) as pool:
        futs = [pool.submit(_one_pipeline, i) for i in range(num_pipelines)]
        for fut in concurrent.futures.as_completed(futs):
            rows.append(fut.result())
    for row in rows:
        mine = [a for a in attempt_rows if a["pipeline_idx"] == row["pipeline_idx"]]
        row["attempts"] = len(mine)
        row["http_504"] = sum(1 for a in mine if a["status"] == 504)
        row["other_failures"] = sum(1 for a in mine if a["status"] not in (200, 504))
    return rows, attempt_rows


def format_status_counts(rows: list[dict[str, Any]]) -> str:
    counts: dict[str, int] = {}
    for r in rows:
        key = str(r["status"]) if r["status"] else f"client_error:{r['error']}"
        counts[key] = counts.get(key, 0) + 1
    return " ".join(f"{k}={v}" for k, v in sorted(counts.items()))


def collect_container_memory(cluster_name: str) -> list[dict[str, Any]]:
    """Collect real container memory usage (MiB) via crictl stats inside kind nodes."""
    rows: list[dict[str, Any]] = []
    nodes = [f"{cluster_name}-control-plane", f"{cluster_name}-worker"]
    for node in nodes:
        ps_out = subprocess.run(
            ["docker", "exec", node, "crictl", "ps", "-o", "json"],
            capture_output=True,
            text=True,
            check=False,
        )
        st_out = subprocess.run(
            ["docker", "exec", node, "crictl", "stats", "-o", "json"],
            capture_output=True,
            text=True,
            check=False,
        )
        if ps_out.returncode != 0 or st_out.returncode != 0:
            continue
        ps_data = json.loads(ps_out.stdout)
        st_data = json.loads(st_out.stdout)
        meta_by_id: dict[str, dict[str, Any]] = {}
        for c in ps_data.get("containers", []):
            labels = c.get("labels", {})
            meta_by_id[c["id"]] = {
                "namespace": labels.get("io.kubernetes.pod.namespace", ""),
                "pod": labels.get("io.kubernetes.pod.name", ""),
                "container": labels.get("io.kubernetes.container.name", ""),
                "node": node,
            }
        for s in st_data.get("stats", []):
            cid = s.get("attributes", {}).get("id", "")
            info = meta_by_id.get(cid)
            if not info:
                continue
            ns = info["namespace"]
            if ns not in ("agent-swarm", "sidecar-compare", "kube-system", "istio-system"):
                continue
            mem_bytes = int(s.get("memory", {}).get("workingSetBytes", {}).get("value", 0))
            rss_bytes = int(s.get("memory", {}).get("rssBytes", {}).get("value", 0))
            rows.append(
                {
                    "node": info["node"],
                    "namespace": ns,
                    "pod": info["pod"],
                    "container": info["container"],
                    "working_set_mib": round(mem_bytes / (1024 * 1024), 2),
                    "rss_mib": round(rss_bytes / (1024 * 1024), 2),
                }
            )
    return rows


def run_live_demo(args: argparse.Namespace) -> None:
    deadline = args.deadline_routes
    breach_label = "threshold breaches(>1.5s or non-200)" if deadline else "threshold breaches(>1.5s)"
    print("=== Live Demo: Dynamic L7 Steering Under Single-Replica Saturation ===")
    print(f"Swarm client: {'Pod ' + platform.node() + ' (in-cluster)' if args.in_cluster else 'workstation'}")
    print(f"Gateway URL : {args.gateway_url}")
    if deadline:
        print(
            f"Routes      : {ROUTE_HOSTS[('static', True)]} and {ROUTE_HOSTS[('dynamic', True)]} "
            f"(HTTPRoute timeouts.request={args.route_timeout or 'see manifest'})"
        )
    print("Saturating vllm-sim-0 with 8 heavy long-context requests (max-num-seqs=4)...")
    with pod_access(args):
        sat = ReplicaSaturator({"vllm-sim-0": 8}, max_tokens=110)
        sat.start(warmup_sec=3.0)
        try:
            snap = sample_cluster_state()
            print("\nLive replica state BEFORE swarm burst:")
            for pod in REPLICAS:
                s = snap[pod]
                print(
                    f"  {pod}: running={s['running']:.0f}  waiting={s['waiting']:.0f}  "
                    f"kv_cache={s['kv_cache_pct']:.1f}%"
                )

            print(f"\n[1/2] Firing 18-request multi-agent burst -> Default Envoy L7 LEAST_REQUEST ({ROUTE_HOSTS[('static', deadline)]})...")
            _, static_sum = run_burst_window(
                args.gateway_url, "static", 18, 6, 24, 1500.0, sat, "demo-static", deadline
            )
            print(
                f"  Envoy Default: p50={static_sum['p50_ms']} ms | p90={static_sum['p90_ms']} ms | "
                f"p99={static_sum['p99_ms']} ms | {breach_label}={static_sum['sla_breaches']} | "
                f"HTTP status={static_sum['status_counts']} | hits={static_sum['pod_hits']}"
            )

            time.sleep(1.5)
            print(f"\n[2/2] Firing 18-request multi-agent burst -> Dynamic EPP Steering ({ROUTE_HOSTS[('dynamic', deadline)]})...")
            _, dyn_sum = run_burst_window(
                args.gateway_url, "dynamic", 18, 6, 24, 1500.0, sat, "demo-dynamic", deadline
            )
            print(
                f"  Dynamic EPP : p50={dyn_sum['p50_ms']} ms | p90={dyn_sum['p90_ms']} ms | "
                f"p99={dyn_sum['p99_ms']} ms | {breach_label}={dyn_sum['sla_breaches']} | "
                f"HTTP status={dyn_sum['status_counts']} | hits={dyn_sum['pod_hits']}"
            )

            if deadline:
                print(
                    f"\nResult: with the same request timeout on both routes, the Envoy default route "
                    f"returned {static_sum['status_counts']} and the steered route returned "
                    f"{dyn_sum['status_counts']} (latency percentiles cover HTTP 200 responses only)."
                )
            elif static_sum["p99_ms"] > 0:
                speedup = static_sum["p99_ms"] / max(dyn_sum["p99_ms"], 0.1)
                print(
                    f"\nResult: Dynamic EPP reduced p99 latency from {static_sum['p99_ms']} ms "
                    f"to {dyn_sum['p99_ms']} ms ({speedup:.2f}x faster tail) by steering traffic away "
                    f"from saturated vllm-sim-0."
                )
        finally:
            sat.stop_and_drain()


def run_benchmark(args: argparse.Namespace) -> None:
    os.makedirs(args.out_dir, exist_ok=True)
    cluster_name = args.cluster_name or args.context.removeprefix("kind-")

    scenarios = [
        {
            "name": "balanced_fanout",
            "title": "Balanced multi-agent fanout (0 saturated replicas)",
            "hot_pods": {},
            "requests": 24,
            "concurrency": 6,
            "max_tokens": 24,
            "sla_ms": 1500.0,
        },
        {
            "name": "hot_replica_queue",
            "title": "Single-replica queue spike (vllm-sim-0 saturated)",
            "hot_pods": {"vllm-sim-0": 8},
            "requests": 24,
            "concurrency": 6,
            "max_tokens": 24,
            "sla_ms": 1500.0,
        },
        {
            "name": "kv_cache_saturation",
            "title": "Dual-replica KV-cache and queue pressure (vllm-sim-0 and vllm-sim-1 saturated)",
            "hot_pods": {"vllm-sim-0": 8, "vllm-sim-1": 7},
            "requests": 24,
            "concurrency": 6,
            "max_tokens": 24,
            "sla_ms": 1500.0,
        },
    ]

    req_rows: list[dict[str, Any]] = []
    dist_rows: list[dict[str, Any]] = []
    pipe_rows: list[dict[str, Any]] = []
    deadline_req_rows: list[dict[str, Any]] = []
    deadline_pipe_rows: list[dict[str, Any]] = []
    deadline_attempt_rows: list[dict[str, Any]] = []

    with pod_access(args):
        # Quick warm-up to prime Envoy xDS and EPP metrics scrape loop.
        for mode in ("static", "dynamic"):
            run_burst_window(args.gateway_url, mode, 3, 3, 8, 5000.0, None, "warmup")
        time.sleep(1.0)

        for r_idx in range(1, args.rounds + 1):
            # Alternate mode order across rounds to cancel thermal/scheduling drift.
            order = ("static", "dynamic") if (r_idx % 2 == 1) else ("dynamic", "static")
            print(f"\n=== Benchmark Round {r_idx}/{args.rounds} (order: {order[0]} -> {order[1]}) ===")

            for sc in scenarios:
                sat = ReplicaSaturator(sc["hot_pods"], max_tokens=110) if sc["hot_pods"] else None
                if sat:
                    sat.start(warmup_sec=3.0)
                try:
                    for mode in order:
                        results, summary = run_burst_window(
                            args.gateway_url,
                            mode,
                            sc["requests"],
                            sc["concurrency"],
                            sc["max_tokens"],
                            sc["sla_ms"],
                            sat,
                            f"r{r_idx}-{sc['name']}",
                        )
                        print(
                            f"  [{sc['name']:20s}] {mode:7s}: p50={summary['p50_ms']:6.1f}ms "
                            f"p90={summary['p90_ms']:6.1f}ms p99={summary['p99_ms']:6.1f}ms "
                            f"sla_breach={summary['sla_breaches']:2d} hits={summary['pod_hits']}"
                        )
                        for row in results:
                            req_rows.append(
                                {
                                    "round": r_idx,
                                    "scenario": sc["name"],
                                    "mode": mode,
                                    "req_idx": row["req_idx"],
                                    "served_pod": row.get("served_pod", ""),
                                    "status": row["status"],
                                    "latency_ms": row["latency_ms"],
                                    "upstream_ms": row["upstream_ms"],
                                    "sla_breach": row["sla_breach"],
                                    "error": row["error"],
                                }
                            )
                        for pod in REPLICAS:
                            dist_rows.append(
                                {
                                    "round": r_idx,
                                    "scenario": sc["name"],
                                    "mode": mode,
                                    "pod": pod,
                                    "saturated": int(pod in sc["hot_pods"]),
                                    "swarm_hits": summary["pod_hits"][pod],
                                    "avg_waiting": summary["avg_waiting"][pod],
                                    "avg_kv_pct": summary["avg_kv_pct"][pod],
                                }
                            )
                        time.sleep(1.0)
                finally:
                    if sat:
                        sat.stop_and_drain()

            # Scenario 4: 3-stage multi-agent DAG pipelines under single-replica saturation.
            sat_pipe = ReplicaSaturator({"vllm-sim-0": 8}, max_tokens=110)
            sat_pipe.start(warmup_sec=3.0)
            try:
                for mode in order:
                    p_rows, p_sum = run_agent_pipelines(
                        args.gateway_url,
                        mode,
                        num_pipelines=12,
                        concurrency=3,
                        sla_ms=3000.0,
                        saturator=sat_pipe,
                    )
                    print(
                        f"  [{'agent_pipeline_chain':20s}] {mode:7s}: p50={p_sum['p50_ms']:6.1f}ms "
                        f"p90={p_sum['p90_ms']:6.1f}ms p99={p_sum['p99_ms']:6.1f}ms "
                        f"sla_breach={p_sum['sla_breaches']:2d} hits={p_sum['pod_hits']}"
                    )
                    for row in p_rows:
                        pipe_rows.append({"round": r_idx, "mode": mode, **row})
                    for pod in REPLICAS:
                        dist_rows.append(
                            {
                                "round": r_idx,
                                "scenario": "agent_pipeline_chain",
                                "mode": mode,
                                "pod": pod,
                                "saturated": int(pod == "vllm-sim-0"),
                                "swarm_hits": p_sum["pod_hits"][pod],
                                # Queue depth and KV-cache use are not sampled for the pipeline scenario.
                                "avg_waiting": "",
                                "avg_kv_pct": "",
                            }
                        )
                    time.sleep(1.0)
            finally:
                sat_pipe.stop_and_drain()

            if not args.deadline_scenarios:
                continue

            # Scenario 5: the hot-replica burst again, through the deadline routes. Both
            # routes carry the same HTTPRoute timeouts.request, so Envoy answers 504 for
            # any request that is still waiting when the deadline expires.
            sat_dl = ReplicaSaturator({"vllm-sim-0": 8}, max_tokens=110)
            sat_dl.start(warmup_sec=3.0)
            try:
                for mode in order:
                    results, summary = run_burst_window(
                        args.gateway_url,
                        mode,
                        24,
                        6,
                        24,
                        1500.0,
                        sat_dl,
                        f"r{r_idx}-deadline_fanout",
                        True,
                    )
                    print(
                        f"  [{'deadline_fanout':20s}] {mode:7s}: status[{format_status_counts(results)}] "
                        f"p50={summary['p50_ms']:6.1f}ms p99={summary['p99_ms']:6.1f}ms (HTTP 200 only) "
                        f"hits={summary['pod_hits']}"
                    )
                    for row in results:
                        deadline_req_rows.append(
                            {
                                "round": r_idx,
                                "scenario": "deadline_fanout",
                                "mode": mode,
                                "req_idx": row["req_idx"],
                                "served_pod": row.get("served_pod", ""),
                                "status": row["status"],
                                "latency_ms": row["latency_ms"],
                                "upstream_ms": row["upstream_ms"],
                                "sla_breach": row["sla_breach"],
                                "error": row["error"],
                            }
                        )
                    time.sleep(1.0)
            finally:
                sat_dl.stop_and_drain()

            # Scenario 6: 3-stage pipelines through the deadline routes, one retry per call.
            sat_dlp = ReplicaSaturator({"vllm-sim-0": 8}, max_tokens=110)
            sat_dlp.start(warmup_sec=3.0)
            try:
                for mode in order:
                    p_rows, a_rows = run_deadline_pipelines(
                        args.gateway_url,
                        mode,
                        num_pipelines=12,
                        concurrency=3,
                        max_attempts=args.pipeline_attempts,
                    )
                    print(
                        f"  [{'deadline_pipeline':20s}] {mode:7s}: completed={sum(r['completed'] for r in p_rows):2d}/12 "
                        f"stalled={sum(1 - r['completed'] for r in p_rows):2d} attempts={len(a_rows)} "
                        f"status[{format_status_counts(a_rows)}]"
                    )
                    for row in p_rows:
                        deadline_pipe_rows.append({"round": r_idx, **row})
                    for row in a_rows:
                        deadline_attempt_rows.append({"round": r_idx, **row})
                    time.sleep(1.0)
            finally:
                sat_dlp.stop_and_drain()

    mem_rows = [] if args.in_cluster else collect_container_memory(cluster_name)

    def write_csv(filename: str, rows: list[dict[str, Any]]) -> None:
        if not rows:
            return
        path = os.path.join(args.out_dir, filename)
        with open(path, "w", newline="", encoding="utf-8") as fh:
            writer = csv.DictWriter(fh, fieldnames=list(rows[0].keys()))
            writer.writeheader()
            writer.writerows(rows)

    write_csv("requests.csv", req_rows)
    write_csv("distribution.csv", dist_rows)
    write_csv("pipelines.csv", pipe_rows)
    write_csv("memory.csv", mem_rows)
    write_csv("deadline_requests.csv", deadline_req_rows)
    write_csv("deadline_pipelines.csv", deadline_pipe_rows)
    write_csv("deadline_pipeline_attempts.csv", deadline_attempt_rows)

    meta = {
        "generated_utc": datetime.datetime.now(datetime.timezone.utc).strftime(
            "%Y-%m-%dT%H:%M:%SZ"
        ),
        "rounds": args.rounds,
        "cluster_name": cluster_name,
        "kernel_release": sanitize_kernel_release(platform.release()),
        "machine": platform.machine(),
        "cpu_count": os.cpu_count() or 0,
        "model_simulated": MODEL_NAME,
        "replicas": len(REPLICAS),
        "versions": {
            "cilium": os.environ.get("CILIUM_VERSION", "1.20.5"),
            "gateway_api": os.environ.get("GATEWAY_API_VERSION", "v1.7.0"),
            "gaie": os.environ.get("GAIE_VERSION", "v1.6.2"),
            "istio_gateway": os.environ.get("ISTIO_VERSION", "1.30.9"),
            "llmd_router": os.environ.get("LLMD_ROUTER_VERSION", "v1.1.0"),
            "llmd_inference_sim": os.environ.get("LLMD_SIM_VERSION", "v1.1.0"),
        },
        "simulator_config": {
            "max_num_seqs": 4,
            "kv_cache_size_blocks": 256,
            "block_size_tokens": 16,
            "max_model_len": 4096,
            "prefill_overhead_ms": 30,
            "prefill_time_per_token_ms": 0.8,
            "inter_token_latency_ms": 10,
            "time_factor_under_load": 2.5,
        },
        "sla_thresholds_ms": {
            "single_request": 1500.0,
            "three_stage_pipeline": 3000.0,
        },
        "client": {
            "location": "in-cluster Pod" if args.in_cluster else "workstation",
            "pod": platform.node() if args.in_cluster else "",
            "node": os.environ.get("NODE_NAME", "") if args.in_cluster else "",
            "gateway_url": args.gateway_url,
        },
    }
    if args.deadline_scenarios:
        meta["deadline_scenarios"] = {
            "route_timeout": args.route_timeout,
            "hosts": [ROUTE_HOSTS[("static", True)], ROUTE_HOSTS[("dynamic", True)]],
            "pipeline_max_attempts_per_call": args.pipeline_attempts,
        }
    with open(os.path.join(args.out_dir, "meta.json"), "w", encoding="utf-8") as fh:
        json.dump(meta, fh, indent=2)
    print(f"\nSaved benchmark artifacts to {args.out_dir}")


def run_context_window(args: argparse.Namespace) -> None:
    """Context-window scenario: long and short prompts against the heterogeneous ctx-sim pool.

    Half of the requests carry a long prompt that fits the 8192-token replica only; the
    other half carry a short prompt that fits both replicas. The simulator answers HTTP
    400 when a prompt exceeds its --max-model-len. Rounds interleave the two routes.
    """
    os.makedirs(args.out_dir, exist_ok=True)
    long_body = HEAVY_CONTEXT_BODY * 4
    rows: list[dict[str, Any]] = []
    requests_per_window = 24

    for r_idx in range(1, args.rounds + 1):
        order = ("static", "dynamic") if (r_idx % 2 == 1) else ("dynamic", "static")
        print(f"\n=== Context-window Round {r_idx}/{args.rounds} (order: {order[0]} -> {order[1]}) ===")
        for mode in order:

            def _one(req_idx: int, mode: str = mode, r_idx: int = r_idx) -> dict[str, Any]:
                kind = "long" if req_idx % 2 == 0 else "short"
                if kind == "long":
                    prompt = f"[long-context r{r_idx}-{mode}-{req_idx}] {long_body}"
                else:
                    prompt = f"Agent worker-{req_idx % 8} task r{r_idx}-{req_idx}: summarize the queue state in one sentence."
                res = send_completion(args.gateway_url, CONTEXT_HOSTS[mode], prompt, max_tokens=16)
                return {
                    "round": r_idx,
                    "mode": mode,
                    "req_idx": req_idx,
                    "prompt_kind": kind,
                    "served_pod": res["served_pod"],
                    "status": res["status"],
                    "latency_ms": res["latency_ms"],
                    "error": res["error"],
                    "detail": res["detail"],
                }

            with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:
                window = list(pool.map(_one, range(requests_per_window)))
            rows.extend(window)
            for kind in ("long", "short"):
                subset = [w for w in window if w["prompt_kind"] == kind]
                pods: dict[str, int] = {}
                for w in subset:
                    if w["status"] == 200:
                        pods[w["served_pod"]] = pods.get(w["served_pod"], 0) + 1
                print(
                    f"  [{kind:5s} prompts] {mode:7s}: status[{format_status_counts(subset)}] "
                    f"HTTP 200 served by {pods}"
                )
            time.sleep(1.0)

    path = os.path.join(args.out_dir, "context_window_requests.csv")
    with open(path, "w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=list(rows[0].keys()))
        writer.writeheader()
        writer.writerows(rows)
    first_error = next((r["detail"] for r in rows if r["status"] != 200 and r["detail"]), "")
    if first_error:
        print(f"\nFirst non-200 response body: {first_error}")
    print(f"Saved {len(rows)} rows to {path}")


def run_memory(args: argparse.Namespace) -> None:
    """Collect only the container memory snapshot (runs on the workstation)."""
    os.makedirs(args.out_dir, exist_ok=True)
    cluster_name = args.cluster_name or args.context.removeprefix("kind-")
    rows = collect_container_memory(cluster_name)
    if not rows:
        raise SystemExit(f"No container memory statistics returned for cluster {cluster_name}.")
    path = os.path.join(args.out_dir, "memory.csv")
    with open(path, "w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=list(rows[0].keys()))
        writer.writeheader()
        writer.writerows(rows)
    print(f"Saved {len(rows)} container memory rows to {path}")


def main() -> None:
    parser = argparse.ArgumentParser(description="Multi-agent swarm steering benchmark driver.")
    parser.add_argument(
        "--mode",
        choices=["live-demo", "benchmark", "memory", "context-window"],
        default="live-demo",
    )
    parser.add_argument("--rounds", type=int, default=3)
    parser.add_argument("--context", default="kind-agentic-steering")
    parser.add_argument("--cluster-name", default="", help="kind cluster name; default: derived from --context")
    parser.add_argument("--namespace", default="agent-swarm")
    parser.add_argument("--sidecar-namespace", default="sidecar-compare")
    parser.add_argument("--gateway-url", default="http://127.0.0.1:18080")
    parser.add_argument("--out-dir", default="results/baseline")
    parser.add_argument(
        "--in-cluster",
        action="store_true",
        help="driver runs in a Pod: reach replicas by DNS name, no kubectl, no memory snapshot",
    )
    parser.add_argument(
        "--deadline-scenarios",
        action="store_true",
        help="benchmark: also run the scenarios that use the deadline routes",
    )
    parser.add_argument(
        "--deadline-routes",
        action="store_true",
        help="live-demo: send the bursts through the deadline routes and print HTTP status counts",
    )
    parser.add_argument(
        "--route-timeout",
        default="",
        help="timeouts.request of the deadline routes, recorded in meta.json (set by the wrapper)",
    )
    parser.add_argument("--pipeline-attempts", type=int, default=2)
    args = parser.parse_args()

    if args.mode == "live-demo":
        run_live_demo(args)
    elif args.mode == "memory":
        run_memory(args)
    elif args.mode == "context-window":
        run_context_window(args)
    else:
        run_benchmark(args)


if __name__ == "__main__":
    main()
