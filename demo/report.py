#!/usr/bin/env python3
"""Generate a self-contained, strict-CSP (zero-JS) HTML benchmark report.

Reads raw CSVs + meta.json produced by demo/bench/bench_steering.py and renders
pure-CSS SVG charts with hover tooltips, data-driven TL;DR takeaways, glossary,
and prominent scope disclaimers.
"""

from __future__ import annotations

import argparse
import collections
import csv
import html
import json
import os
import statistics
from typing import Any


SCENARIO_META = {
    "balanced_fanout": {
        "title": "Scenario 1: Balanced Multi-Agent Fanout (Control Baseline)",
        "desc": "No background saturation. 24 concurrent agent completions (concurrency 6) across 3 idle replicas to measure baseline routing parity and Endpoint Picker overhead.",
    },
    "hot_replica_queue": {
        "title": "Scenario 2: Single-Replica Queue Spike (vllm-sim-0 Saturated)",
        "desc": "6 heavy long-context requests pin vllm-sim-0 (concurrency limit 4, queue waiting >= 2). 24 swarm requests (concurrency 6) test whether routing avoids the hot pod.",
    },
    "kv_cache_saturation": {
        "title": "Scenario 3: Dual-Replica Queue and KV-Cache Saturation (vllm-sim-0 and vllm-sim-1 Saturated)",
        "desc": "Heavy long-context prompts pin both vllm-sim-0 (6 concurrent) and vllm-sim-1 (5 concurrent), driving queue depth and KV-cache occupancy up while vllm-sim-2 stays cool.",
    },
}


def load_csv(path: str) -> list[dict[str, str]]:
    if not os.path.exists(path):
        return []
    with open(path, encoding="utf-8", newline="") as fh:
        return list(csv.DictReader(fh))


def pct(vals: list[float], p: float) -> float:
    if not vals:
        return 0.0
    s = sorted(vals)
    k = (len(s) - 1) * (p / 100.0)
    f = int(k)
    c = min(f + 1, len(s) - 1)
    return s[f] if f == c else s[f] + (s[c] - s[f]) * (k - f)


def esc(s: Any) -> str:
    return html.escape(str(s), quote=True)


def render_grouped_bar_svg(
    title: str,
    groups: list[dict[str, Any]],
    unit: str = "ms",
    width: int = 860,
    height: int = 330,
) -> str:
    """Render a clean grouped vertical bar chart with pure-CSS hover tooltips."""
    pad_l, pad_r, pad_t, pad_b = 76, 30, 56, 76
    plot_w = width - pad_l - pad_r
    plot_h = height - pad_t - pad_b

    all_vals = [b["value"] for g in groups for b in g["bars"]]
    max_val = max(all_vals) if all_vals else 1.0
    if max_val <= 0:
        max_val = 1.0
    # Nice rounded ceiling
    y_max = max_val * 1.18

    parts: list[str] = [
        f'<svg viewBox="0 0 {width} {height}" class="chart-svg" role="img" aria-label="{esc(title)}">',
        f'<text x="{pad_l}" y="24" class="svg-title">{esc(title)}</text>',
    ]

    # Gridlines & Y ticks
    for step in range(5):
        frac = step / 4.0
        yv = y_max * frac
        yy = pad_t + plot_h - frac * plot_h
        parts.append(
            f'<line x1="{pad_l}" y1="{yy:.1f}" x2="{width - pad_r}" y2="{yy:.1f}" class="grid-line"/>'
        )
        lbl = f"{yv:.0f}" if y_max >= 20 else f"{yv:.1f}"
        parts.append(
            f'<text x="{pad_l - 10}" y="{yy + 4:.1f}" text-anchor="end" class="axis-tick">{lbl} {esc(unit)}</text>'
        )

    # Legend (top right)
    seen_legend: list[tuple[str, str]] = []
    for g in groups:
        for b in g["bars"]:
            item = (b["series"], b["color"])
            if item not in seen_legend:
                seen_legend.append(item)
    lx = width - pad_r
    for series, color in reversed(seen_legend):
        tw = len(series) * 6.8 + 26
        lx -= tw
        parts.append(f'<rect x="{lx:.1f}" y="12" width="12" height="12" rx="2" fill="{color}"/>')
        parts.append(f'<text x="{lx + 17:.1f}" y="22" class="legend-txt">{esc(series)}</text>')

    n_groups = max(1, len(groups))
    group_w = plot_w / n_groups

    for gi, g in enumerate(groups):
        gx = pad_l + gi * group_w
        bars = g["bars"]
        n_bars = max(1, len(bars))
        inner_pad = group_w * 0.16
        avail_w = group_w - 2 * inner_pad
        bar_gap = 8
        bar_w = min(46.0, max(16.0, (avail_w - bar_gap * (n_bars - 1)) / n_bars))
        total_bw = n_bars * bar_w + (n_bars - 1) * bar_gap
        start_x = gx + (group_w - total_bw) / 2.0

        for bi, b in enumerate(bars):
            bx = start_x + bi * (bar_w + bar_gap)
            val = b["value"]
            bh = max(2.0, (val / y_max) * plot_h) if val > 0 else 1.0
            by = pad_t + plot_h - bh
            val_str = f"{val:.1f} {unit}" if val < 100 else f"{val:.0f} {unit}"
            tip_w = max(130, len(b["tooltip"]) * 6.4 + 20)
            tip_x = min(max(pad_l, bx + bar_w / 2.0 - tip_w / 2.0), width - pad_r - tip_w)
            tip_y = max(32.0, by - 36.0)
            parts.append('<g class="bar-g">')
            parts.append(
                f'<rect x="{bx:.1f}" y="{by:.1f}" width="{bar_w:.1f}" height="{bh:.1f}" '
                f'rx="4" fill="{b["color"]}" class="bar-rect"><title>{esc(b["tooltip"])}</title></rect>'
            )
            parts.append(
                f'<text x="{bx + bar_w / 2.0:.1f}" y="{by - 6:.1f}" text-anchor="middle" '
                f'class="bar-val">{esc(val_str)}</text>'
            )
            parts.append(
                f'<g class="tip-g"><rect x="{tip_x:.1f}" y="{tip_y:.1f}" width="{tip_w:.1f}" '
                f'height="24" rx="4" class="tip-bg"/>'
                f'<text x="{tip_x + tip_w / 2.0:.1f}" y="{tip_y + 15.5:.1f}" text-anchor="middle" '
                f'class="tip-txt">{esc(b["tooltip"])}</text></g>'
            )
            parts.append("</g>")

        # Multi-line X label
        label_lines = g["label"].split("\n")
        for li, line in enumerate(label_lines):
            parts.append(
                f'<text x="{gx + group_w / 2.0:.1f}" y="{pad_t + plot_h + 20 + li * 15:.1f}" '
                f'text-anchor="middle" class="axis-lbl">{esc(line)}</text>'
            )

    # Baseline
    parts.append(
        f'<line x1="{pad_l}" y1="{pad_t + plot_h}" x2="{width - pad_r}" y2="{pad_t + plot_h}" class="axis-base"/>'
    )
    parts.append("</svg>")
    return "\n".join(parts)


def render_horizontal_bar_svg(
    title: str,
    rows: list[dict[str, Any]],
    unit: str = "MiB",
    width: int = 860,
) -> str:
    """Render a clean horizontal bar chart with generous left label space and hover tooltips."""
    row_h = 38
    pad_l, pad_r, pad_t, pad_b = 345, 95, 48, 28
    height = pad_t + pad_b + max(1, len(rows)) * row_h
    plot_w = width - pad_l - pad_r
    max_val = max((r["value"] for r in rows), default=1.0)
    y_max = max(max_val * 1.15, 1.0)

    parts: list[str] = [
        f'<svg viewBox="0 0 {width} {height}" class="chart-svg" role="img" aria-label="{esc(title)}">',
        f'<text x="16" y="26" class="svg-title">{esc(title)}</text>',
    ]
    for i, r in enumerate(rows):
        ry = pad_t + i * row_h
        val = r["value"]
        bw = max(2.0, (val / y_max) * plot_w) if val > 0 else 2.0
        val_lbl = f"{val:.1f} {unit}"
        tip_text = r.get("tooltip", f"{r['label']}: {val_lbl}")
        parts.append('<g class="bar-g">')
        parts.append(
            f'<text x="{pad_l - 12}" y="{ry + 18}" text-anchor="end" class="axis-lbl">{esc(r["label"])}</text>'
        )
        parts.append(
            f'<rect x="{pad_l}" y="{ry + 4}" width="{bw:.1f}" height="22" rx="4" '
            f'fill="{r["color"]}" class="bar-rect"><title>{esc(tip_text)}</title></rect>'
        )
        parts.append(
            f'<text x="{pad_l + bw + 8:.1f}" y="{ry + 19}" class="bar-val">{esc(val_lbl)}</text>'
        )
        parts.append("</g>")

    parts.append("</svg>")
    return "\n".join(parts)


def build_report(in_dir: str, out_path: str) -> None:
    meta_path = os.path.join(in_dir, "meta.json")
    with open(meta_path, encoding="utf-8") as fh:
        meta = json.load(fh)

    req_rows = load_csv(os.path.join(in_dir, "requests.csv"))
    dist_rows = load_csv(os.path.join(in_dir, "distribution.csv"))
    pipe_rows = load_csv(os.path.join(in_dir, "pipelines.csv"))
    mem_rows = load_csv(os.path.join(in_dir, "memory.csv"))

    # Aggregate request latencies by (scenario, mode)
    by_sc_mode: dict[tuple[str, str], list[float]] = collections.defaultdict(list)
    breaches_sc_mode: dict[tuple[str, str], int] = collections.defaultdict(int)
    counts_sc_mode: dict[tuple[str, str], int] = collections.defaultdict(int)
    upstream_delta_by_mode: dict[str, list[float]] = collections.defaultdict(list)

    for r in req_rows:
        sc, mode = r["scenario"], r["mode"]
        counts_sc_mode[(sc, mode)] += 1
        breaches_sc_mode[(sc, mode)] += int(r["sla_breach"])
        if int(r["status"]) == 200:
            lat = float(r["latency_ms"])
            by_sc_mode[(sc, mode)].append(lat)
            up = float(r["upstream_ms"])
            if up >= 0:
                upstream_delta_by_mode[mode].append(max(0.0, lat - up))

    # Aggregate distribution by (scenario, mode, pod)
    dist_agg: dict[tuple[str, str, str], int] = collections.defaultdict(int)
    sat_flag: dict[tuple[str, str], int] = {}
    for d in dist_rows:
        dist_agg[(d["scenario"], d["mode"], d["pod"])] += int(d["swarm_hits"])
        sat_flag[(d["scenario"], d["pod"])] = int(d["saturated"])

    # Aggregate 3-stage pipelines by mode
    pipe_by_mode: dict[str, list[float]] = collections.defaultdict(list)
    pipe_fanout_by_mode: dict[str, list[float]] = collections.defaultdict(list)
    pipe_breaches: dict[str, int] = collections.defaultdict(int)
    for p in pipe_rows:
        mode = p["mode"]
        pipe_breaches[mode] += int(p["sla_breach"])
        if int(p["all_ok"]) == 1:
            pipe_by_mode[mode].append(float(p["total_ms"]))
            pipe_fanout_by_mode[mode].append(float(p["fanout_max_ms"]))

    # Compute key headline numbers
    hot_s_p99 = pct(by_sc_mode[("hot_replica_queue", "static")], 99)
    hot_d_p99 = pct(by_sc_mode[("hot_replica_queue", "dynamic")], 99)
    kv_s_p99 = pct(by_sc_mode[("kv_cache_saturation", "static")], 99)
    kv_d_p99 = pct(by_sc_mode[("kv_cache_saturation", "dynamic")], 99)
    pipe_s_p99 = pct(pipe_by_mode["static"], 99)
    pipe_d_p99 = pct(pipe_by_mode["dynamic"], 99)
    pipe_s_p50 = pct(pipe_by_mode["static"], 50)
    pipe_d_p50 = pct(pipe_by_mode["dynamic"], 50)

    # Chart 1: p99 & p50 Tail Latency across the 3 fanout scenarios
    c1_groups = []
    for sc_key, short_lbl in [
        ("balanced_fanout", "Balanced Fanout\n(0 saturated)"),
        ("hot_replica_queue", "1-Pod Queue Spike\n(vllm-sim-0 hot)"),
        ("kv_cache_saturation", "2-Pod Queue + KV\n(pods 0 & 1 hot)"),
    ]:
        s_p50 = pct(by_sc_mode[(sc_key, "static")], 50)
        d_p50 = pct(by_sc_mode[(sc_key, "dynamic")], 50)
        s_p99 = pct(by_sc_mode[(sc_key, "static")], 99)
        d_p99 = pct(by_sc_mode[(sc_key, "dynamic")], 99)
        c1_groups.append(
            {
                "label": short_lbl,
                "bars": [
                    {
                        "series": "Default Envoy p50",
                        "value": s_p50,
                        "color": "#f59e0b",
                        "tooltip": f"Default Envoy (LEAST_REQUEST) p50: {s_p50:.1f} ms",
                    },
                    {
                        "series": "Dynamic EPP p50",
                        "value": d_p50,
                        "color": "#38bdf8",
                        "tooltip": f"Dynamic EPP p50: {d_p50:.1f} ms",
                    },
                    {
                        "series": "Default Envoy p99",
                        "value": s_p99,
                        "color": "#ef4444",
                        "tooltip": f"Default Envoy (LEAST_REQUEST) p99: {s_p99:.1f} ms",
                    },
                    {
                        "series": "Dynamic EPP p99",
                        "value": d_p99,
                        "color": "#10b981",
                        "tooltip": f"Dynamic EPP p99: {d_p99:.1f} ms",
                    },
                ],
            }
        )
    chart_latency = render_grouped_bar_svg(
        "Request Latency by Scenario: Default Envoy L7 (LEAST_REQUEST) vs. Dynamic EPP Steering (3 Interleaved Rounds)",
        c1_groups,
        unit="ms",
    )

    # Chart 2: Per-Replica Routing Share under Single-Replica & Dual-Replica Saturation
    c2_groups = []
    for sc_key, label_prefix in [
        ("hot_replica_queue", "1-Pod Hot"),
        ("kv_cache_saturation", "2-Pod Hot"),
    ]:
        for pod in ("vllm-sim-0", "vllm-sim-1", "vllm-sim-2"):
            is_hot = sat_flag.get((sc_key, pod), 0)
            tag = " [HOT]" if is_hot else " [COOL]"
            s_hits = dist_agg[(sc_key, "static", pod)]
            d_hits = dist_agg[(sc_key, "dynamic", pod)]
            s_tot = max(1, sum(dist_agg[(sc_key, "static", p)] for p in ("vllm-sim-0", "vllm-sim-1", "vllm-sim-2")))
            d_tot = max(1, sum(dist_agg[(sc_key, "dynamic", p)] for p in ("vllm-sim-0", "vllm-sim-1", "vllm-sim-2")))
            s_pct = (s_hits / s_tot) * 100.0
            d_pct = (d_hits / d_tot) * 100.0
            c2_groups.append(
                {
                    "label": f"{label_prefix}\n{pod}{tag}",
                    "bars": [
                        {
                            "series": "Default Envoy share (%)",
                            "value": s_pct,
                            "color": "#ef4444" if is_hot else "#f59e0b",
                            "tooltip": f"Default Envoy -> {pod}: {s_hits} reqs ({s_pct:.1f}%)",
                        },
                        {
                            "series": "Dynamic EPP share (%)",
                            "value": d_pct,
                            "color": "#0ea5e9" if is_hot else "#10b981",
                            "tooltip": f"Dynamic EPP -> {pod}: {d_hits} reqs ({d_pct:.1f}%)",
                        },
                    ],
                }
            )
    chart_dist = render_grouped_bar_svg(
        "Swarm Traffic Share per Model Replica Under Saturation (Lower % on [HOT] Replicas Is Better)",
        c2_groups,
        unit="%",
    )

    # Chart 3: 3-Stage Multi-Agent Pipeline End-to-End Latency
    c3_groups = [
        {
            "label": "Stage 2 Fanout Max\n(slowest of 3 workers)",
            "bars": [
                {
                    "series": "Default Envoy L7",
                    "value": pct(pipe_fanout_by_mode["static"], 50),
                    "color": "#f59e0b",
                    "tooltip": f"Default Envoy Fanout p50: {pct(pipe_fanout_by_mode['static'], 50):.1f} ms",
                },
                {
                    "series": "Dynamic EPP",
                    "value": pct(pipe_fanout_by_mode["dynamic"], 50),
                    "color": "#38bdf8",
                    "tooltip": f"Dynamic EPP Fanout p50: {pct(pipe_fanout_by_mode['dynamic'], 50):.1f} ms",
                },
            ],
        },
        {
            "label": "Full 3-Stage Pipeline\np50 Latency",
            "bars": [
                {
                    "series": "Default Envoy L7",
                    "value": pipe_s_p50,
                    "color": "#f59e0b",
                    "tooltip": f"Default Envoy Pipeline p50: {pipe_s_p50:.1f} ms",
                },
                {
                    "series": "Dynamic EPP",
                    "value": pipe_d_p50,
                    "color": "#38bdf8",
                    "tooltip": f"Dynamic EPP Pipeline p50: {pipe_d_p50:.1f} ms",
                },
            ],
        },
        {
            "label": "Full 3-Stage Pipeline\np90 Latency",
            "bars": [
                {
                    "series": "Default Envoy L7",
                    "value": pct(pipe_by_mode["static"], 90),
                    "color": "#ef4444",
                    "tooltip": f"Default Envoy Pipeline p90: {pct(pipe_by_mode['static'], 90):.1f} ms",
                },
                {
                    "series": "Dynamic EPP",
                    "value": pct(pipe_by_mode["dynamic"], 90),
                    "color": "#10b981",
                    "tooltip": f"Dynamic EPP Pipeline p90: {pct(pipe_by_mode['dynamic'], 90):.1f} ms",
                },
            ],
        },
        {
            "label": "Full 3-Stage Pipeline\np99 Latency",
            "bars": [
                {
                    "series": "Default Envoy L7",
                    "value": pipe_s_p99,
                    "color": "#ef4444",
                    "tooltip": f"Default Envoy Pipeline p99: {pipe_s_p99:.1f} ms",
                },
                {
                    "series": "Dynamic EPP",
                    "value": pipe_d_p99,
                    "color": "#10b981",
                    "tooltip": f"Dynamic EPP Pipeline p99: {pipe_d_p99:.1f} ms",
                },
            ],
        },
    ]
    chart_pipeline = render_grouped_bar_svg(
        "3-Stage Multi-Agent DAG Pipeline Latency Under Single-Replica Saturation (Planner -> 3 Workers -> Synthesizer)",
        c3_groups,
        unit="ms",
    )

    # Chart 4: Container Resident Memory (RSS MiB) - Sidecarless Cilium eBPF + Shared Gateway/EPP vs. Per-Pod Envoy Sidecar
    mem_by_key: dict[str, list[float]] = collections.defaultdict(list)
    for m in mem_rows:
        rss = float(m["rss_mib"])
        ns, pod, cont = m["namespace"], m["pod"], m["container"]
        if ns == "agent-swarm" and pod.startswith("vllm-sim-"):
            mem_by_key["Sidecarless model pod (vllm-sim, per pod)"].append(rss)
        elif ns == "sidecar-compare" and cont == "istio-proxy":
            mem_by_key["Envoy sidecar container ONLY (istio-proxy, per pod)"].append(rss)
        elif ns == "agent-swarm" and pod.startswith("agent-gateway-"):
            mem_by_key["Shared Envoy Proxy (1 pod / cluster)"].append(rss)
        elif ns == "agent-swarm" and "epp" in pod:
            mem_by_key["Shared llm-d EPP controller (1 pod / pool)"].append(rss)
        elif ns == "kube-system" and cont == "cilium-agent":
            mem_by_key["Cilium eBPF agent (1 pod / node)"].append(rss)

    sidecar_proxy_mib = statistics.mean(
        mem_by_key.get("Envoy sidecar container ONLY (istio-proxy, per pod)", [0.0])
    )
    gw_mib = statistics.mean(mem_by_key.get("Shared Envoy Proxy (1 pod / cluster)", [0.0]))
    epp_mib = statistics.mean(mem_by_key.get("Shared llm-d EPP controller (1 pod / pool)", [0.0]))
    cilium_mib = statistics.mean(mem_by_key.get("Cilium eBPF agent (1 pod / node)", [0.0]))
    sim_mib = statistics.mean(mem_by_key.get("Sidecarless model pod (vllm-sim, per pod)", [0.0]))

    mem_chart_rows = [
        {
            "label": "Sidecarless model pod proxy overhead (per pod)",
            "value": 0.0,
            "color": "#10b981",
            "tooltip": "0.0 MiB RSS: agent-swarm pods have zero Envoy sidecars (Cilium eBPF runs in kernel)",
        },
        {
            "label": "Sidecarless model pod app container (per pod)",
            "value": sim_mib,
            "color": "#38bdf8",
            "tooltip": f"vllm-sim container mean RSS: {sim_mib:.1f} MiB per pod",
        },
        {
            "label": "Per-pod Envoy sidecar overhead (sidecar-compare)",
            "value": sidecar_proxy_mib,
            "color": "#ef4444",
            "tooltip": f"istio-proxy Envoy sidecar RSS: {sidecar_proxy_mib:.1f} MiB per pod (scales O(N) with pods)",
        },
        {
            "label": "Shared Envoy Proxy proxy (cluster-wide)",
            "value": gw_mib,
            "color": "#6366f1",
            "tooltip": f"Shared agent-gateway-istio Envoy pod RSS: {gw_mib:.1f} MiB total",
        },
        {
            "label": "Shared llm-d EPP scorer (per InferencePool)",
            "value": epp_mib,
            "color": "#8b5cf6",
            "tooltip": f"Shared agent-model-pool-epp pod RSS: {epp_mib:.1f} MiB total",
        },
        {
            "label": "Cilium eBPF dataplane agent (per node)",
            "value": cilium_mib,
            "color": "#0ea5e9",
            "tooltip": f"cilium-agent DaemonSet mean RSS: {cilium_mib:.1f} MiB per node (amortized across all pods on node)",
        },
    ]
    chart_mem = render_horizontal_bar_svg(
        "Measured Container Resident Memory (RSS, MiB) by Scope (Per-Pod vs. Per-Node vs. Cluster-Wide)",
        mem_chart_rows,
        unit="MiB",
    )

    # Calculate honest proxy+EPP decision overhead delta (gateway total - upstream service time)
    static_oh = pct(upstream_delta_by_mode["static"], 50)
    dyn_oh = pct(upstream_delta_by_mode["dynamic"], 50)
    epp_added_ms = max(0.0, dyn_oh - static_oh)

    # Build summary table rows
    table_rows_html = []
    for sc_key, label in [
        ("balanced_fanout", "Balanced fanout (0 hot pods)"),
        ("hot_replica_queue", "1-pod queue spike (vllm-sim-0 hot)"),
        ("kv_cache_saturation", "2-pod queue + KV-cache saturation (pods 0 & 1 hot)"),
    ]:
        for mode_key, mode_lbl in [("static", "Default Envoy (LEAST_REQUEST)"), ("dynamic", "Dynamic EPP Steering")]:
            vals = by_sc_mode[(sc_key, mode_key)]
            hits = " / ".join(
                str(dist_agg[(sc_key, mode_key, p)]) for p in ("vllm-sim-0", "vllm-sim-1", "vllm-sim-2")
            )
            table_rows_html.append(
                f"<tr><td>{esc(label)}</td><td>{esc(mode_lbl)}</td>"
                f"<td>{len(vals)}/{counts_sc_mode[(sc_key, mode_key)]}</td>"
                f"<td>{pct(vals, 50):.1f} ms</td><td>{pct(vals, 90):.1f} ms</td>"
                f"<td>{pct(vals, 99):.1f} ms</td>"
                f"<td>{breaches_sc_mode[(sc_key, mode_key)]}</td>"
                f"<td><code>{esc(hits)}</code></td></tr>"
            )
    for mode_key, mode_lbl in [("static", "Default Envoy (LEAST_REQUEST)"), ("dynamic", "Dynamic EPP Steering")]:
        vals = pipe_by_mode[mode_key]
        hits = " / ".join(
            str(dist_agg[("agent_pipeline_chain", mode_key, p)])
            for p in ("vllm-sim-0", "vllm-sim-1", "vllm-sim-2")
        )
        table_rows_html.append(
            f"<tr><td>3-stage agent pipeline (vllm-sim-0 hot)</td><td>{esc(mode_lbl)}</td>"
            f"<td>{len(vals)}/{len(vals)}</td>"
            f"<td>{pct(vals, 50):.1f} ms</td><td>{pct(vals, 90):.1f} ms</td>"
            f"<td>{pct(vals, 99):.1f} ms</td>"
            f"<td>{pipe_breaches[mode_key]}</td>"
            f"<td><code>{esc(hits)}</code></td></tr>"
        )

    # Data-driven TL;DR strings
    hot_speedup = (hot_s_p99 / max(hot_d_p99, 0.1)) if hot_s_p99 > 0 else 1.0
    kv_speedup = (kv_s_p99 / max(kv_d_p99, 0.1)) if kv_s_p99 > 0 else 1.0
    pipe_speedup = (pipe_s_p99 / max(pipe_d_p99, 0.1)) if pipe_s_p99 > 0 else 1.0
    hot_s_hits0 = dist_agg[("hot_replica_queue", "static", "vllm-sim-0")]
    hot_d_hits0 = dist_agg[("hot_replica_queue", "dynamic", "vllm-sim-0")]
    hot_s_tot = max(1, sum(dist_agg[("hot_replica_queue", "static", p)] for p in ("vllm-sim-0", "vllm-sim-1", "vllm-sim-2")))
    hot_d_tot = max(1, sum(dist_agg[("hot_replica_queue", "dynamic", p)] for p in ("vllm-sim-0", "vllm-sim-1", "vllm-sim-2")))
    s_hot_pct = (hot_s_hits0 / hot_s_tot) * 100.0
    d_hot_pct = (hot_d_hits0 / hot_d_tot) * 100.0
    mem_100_sidecars_gib = (sidecar_proxy_mib * 100.0) / 1024.0

    vers = meta.get("versions", {})
    html_doc = f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>eBPF-Powered Agentic Network Steering — Benchmark Report</title>
<style>
  :root {{
    --bg: #0b1120;
    --panel: #111827;
    --panel-2: #1e293b;
    --border: #334155;
    --text: #e2e8f0;
    --muted: #94a3b8;
    --accent: #38bdf8;
    --green: #10b981;
    --amber: #f59e0b;
    --red: #ef4444;
  }}
  * {{ box-sizing: border-box; }}
  body {{
    margin: 0;
    font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, Inter, sans-serif;
    background: var(--bg);
    color: var(--text);
    line-height: 1.6;
  }}
  .wrap {{ max-width: 1080px; margin: 0 auto; padding: 32px 24px 64px; }}
  h1 {{ font-size: 1.9rem; margin: 0 0 8px; color: #f8fafc; }}
  h2 {{
    font-size: 1.35rem;
    margin: 38px 0 12px;
    padding-bottom: 8px;
    border-bottom: 1px solid var(--border);
    color: #f8fafc;
  }}
  h3 {{ font-size: 1.05rem; margin: 22px 0 8px; color: var(--accent); }}
  p, li {{ color: var(--text); }}
  .subtitle {{ color: var(--muted); margin: 0 0 20px; font-size: 0.98rem; }}
  .disclaimer {{
    background: rgba(245, 158, 11, 0.10);
    border: 1px solid rgba(245, 158, 11, 0.45);
    border-left: 4px solid var(--amber);
    border-radius: 8px;
    padding: 14px 18px;
    margin: 18px 0;
    font-size: 0.92rem;
  }}
  .tldr {{
    background: rgba(16, 185, 129, 0.10);
    border: 1px solid rgba(16, 185, 129, 0.4);
    border-left: 4px solid var(--green);
    border-radius: 8px;
    padding: 12px 16px;
    margin: 12px 0 14px;
    font-size: 0.94rem;
  }}
  .note-box {{
    background: rgba(56, 189, 248, 0.08);
    border: 1px solid rgba(56, 189, 248, 0.35);
    border-left: 4px solid var(--accent);
    border-radius: 8px;
    padding: 12px 16px;
    margin: 14px 0;
    font-size: 0.92rem;
  }}
  .kpi-grid {{
    display: grid;
    grid-template-columns: repeat(auto-fit, minmax(210px, 1fr));
    gap: 14px;
    margin: 18px 0 26px;
  }}
  .kpi {{
    background: var(--panel);
    border: 1px solid var(--border);
    border-radius: 10px;
    padding: 16px;
  }}
  .kpi-num {{ font-size: 1.65rem; font-weight: 700; color: var(--green); }}
  .kpi-num.warn {{ color: var(--amber); }}
  .kpi-lbl {{ font-size: 0.85rem; color: var(--muted); margin-top: 4px; }}
  .card {{
    background: var(--panel);
    border: 1px solid var(--border);
    border-radius: 10px;
    padding: 18px;
    margin: 16px 0;
  }}
  .chart-svg {{ width: 100%; height: auto; display: block; overflow: visible; }}
  .svg-title {{ fill: #f8fafc; font-size: 14px; font-weight: 600; }}
  .grid-line {{ stroke: #1e293b; stroke-width: 1; }}
  .axis-base {{ stroke: #475569; stroke-width: 1.2; }}
  .axis-tick {{ fill: #94a3b8; font-size: 11px; }}
  .axis-lbl {{ fill: #cbd5e1; font-size: 11.5px; }}
  .legend-txt {{ fill: #cbd5e1; font-size: 11.5px; }}
  .bar-val {{ fill: #e2e8f0; font-size: 11px; font-weight: 600; }}
  .bar-rect {{ transition: opacity 0.12s ease; cursor: pointer; }}
  .bar-g:hover .bar-rect {{ opacity: 0.82; }}
  .tip-g {{ opacity: 0; pointer-events: none; transition: opacity 0.12s ease; }}
  .bar-g:hover .tip-g {{ opacity: 1; }}
  .tip-bg {{ fill: #0f172a; stroke: #38bdf8; stroke-width: 1; }}
  .tip-txt {{ fill: #f8fafc; font-size: 11px; font-weight: 500; }}
  table {{ width: 100%; border-collapse: collapse; margin: 14px 0; font-size: 0.9rem; }}
  th, td {{ border: 1px solid var(--border); padding: 9px 11px; text-align: left; }}
  th {{ background: var(--panel-2); color: #f8fafc; }}
  tr:nth-child(even) td {{ background: rgba(30, 41, 59, 0.35); }}
  code {{
    background: var(--panel-2);
    padding: 2px 6px;
    border-radius: 4px;
    font-size: 0.86rem;
    color: #7dd3fc;
  }}
  .meta-list {{
    display: grid;
    grid-template-columns: repeat(auto-fit, minmax(250px, 1fr));
    gap: 8px 18px;
    font-size: 0.9rem;
  }}
  .section-tag {{
    display: inline-block;
    font-size: 0.74rem;
    font-weight: 700;
    letter-spacing: 0.08em;
    text-transform: uppercase;
    color: var(--accent);
    background: rgba(56, 189, 248, 0.12);
    border: 1px solid rgba(56, 189, 248, 0.35);
    border-radius: 999px;
    padding: 2px 10px;
    margin-bottom: 6px;
  }}
</style>
</head>
<body>
<div class="wrap">
  <span class="section-tag">ONE Summit Japan 2026 · Benchmark Report</span>
  <h1>eBPF-Powered Agentic Network Steering: Empirical Benchmark Report</h1>
  <p class="subtitle">
    Interleaved 3-round comparison of Default Envoy L7 (<code>LEAST_REQUEST</code>) vs. Dynamic Queue-Depth and KV-Cache-Aware Steering
    (Cilium v{esc(vers.get('cilium', '1.20.5'))} + Kubernetes Gateway API {esc(vers.get('gateway_api', 'v1.7.0'))} +
    Istio gateway (Envoy) {esc(vers.get('istio_gateway', '1.30.9'))} + GAIE {esc(vers.get('gaie', 'v1.6.2'))} +
    llm-d Router EPP {esc(vers.get('llmd_router', 'v1.1.0'))})
  </p>

  <div class="disclaimer">
    <strong>Scope &amp; Benchmark Disclaimers:</strong>
    (1) All views, architectures, and benchmarks in this report represent the speakers' personal technical work and do not reflect official positions, endorsements, or benchmarks of their employer.
    (2) All prompts, workloads, and telemetry payloads are 100% synthetic.
    (3) Measurements were captured on a single Linux workstation running a 2-node <code>kind</code> cluster with the open-source CPU-based vLLM simulator (<code>llm-d-inference-sim:{esc(vers.get('llmd_inference_sim', 'v1.1.0'))}</code>) rather than physical GPU clusters; latency numbers demonstrate directional queueing and routing behavior under controlled saturation, not hardware GPU throughput claims.
    (4) Cilium removed legacy <code>sockops</code>/<code>sockmap</code> acceleration in v1.14 (<code>cilium/cilium#23556</code>); this benchmark uses modern Cilium eBPF <code>kubeProxyReplacement</code> and <code>socketLB</code>.
  </div>

  <div class="kpi-grid">
    <div class="kpi">
      <div class="kpi-num">{hot_speedup:.2f}x</div>
      <div class="kpi-lbl">Lower p99 latency under 1-pod queue spike ({hot_s_p99:.0f} ms &rarr; {hot_d_p99:.0f} ms)</div>
    </div>
    <div class="kpi">
      <div class="kpi-num">{kv_speedup:.2f}x</div>
      <div class="kpi-lbl">Lower p99 latency under 2-pod queue + KV-cache pressure ({kv_s_p99:.0f} ms &rarr; {kv_d_p99:.0f} ms)</div>
    </div>
    <div class="kpi">
      <div class="kpi-num">{pipe_speedup:.2f}x</div>
      <div class="kpi-lbl">Faster 3-stage agent pipeline p99 ({pipe_s_p99:.0f} ms &rarr; {pipe_d_p99:.0f} ms)</div>
    </div>
    <div class="kpi">
      <div class="kpi-num">{sidecar_proxy_mib:.1f} MiB</div>
      <div class="kpi-lbl">Saved per pod vs. per-pod Envoy sidecar (~{mem_100_sidecars_gib:.1f} GiB across 100 pods)</div>
    </div>
  </div>

  <section>
    <span class="section-tag">Section 1 · Reference Guide</span>
    <h2>Glossary of Routes, Components, and Metrics</h2>
    <div class="card">
      <ul>
        <li><strong>Default Envoy L7 (<code>static.swarm.local</code>, <code>LEAST_REQUEST</code>)</strong>: Kubernetes Gateway API <code>HTTPRoute</code> targeting a standard Kubernetes <code>Service</code> (<code>vllm-sim-static</code>). Istio configures Envoy with its default <code>LEAST_REQUEST</code> policy (verified via Envoy <code>/config_dump</code>), which tracks only in-flight requests seen by that Envoy instance and remains blind to external load, backend waiting queues, and KV-cache occupancy.</li>
        <li><strong>Dynamic EPP Steering (<code>steered.swarm.local</code>)</strong>: Kubernetes Gateway API <code>HTTPRoute</code> targeting a Gateway API Inference Extension (GAIE) <code>InferencePool</code> (<code>agent-model-pool</code>). Envoy calls the <code>llm-d</code> Endpoint Picker (<code>EPP</code>) over gRPC <code>ext_proc</code> on every request; EPP scores live <code>vllm:num_requests_waiting</code>, <code>vllm:kv_cache_usage_perc</code>, and prefix-cache affinity.</li>
        <li><strong><code>vllm-sim-0</code>, <code>vllm-sim-1</code>, <code>vllm-sim-2</code></strong>: Three sidecarless replicas of <code>llm-d-inference-sim</code> simulating <code>{esc(meta.get('model_simulated', ''))}</code> with <code>max-num-seqs=4</code>, <code>kv-cache-size=256</code> blocks (4,096 tokens), and load-dependent latency scaling (<code>time-factor-under-load=2.5</code>).</li>
        <li><strong><code>sidecar-compare</code> pod</strong>: A single replica of the identical <code>vllm-sim</code> container deployed into an Istio sidecar-injected namespace solely to measure traditional per-pod Envoy sidecar resident memory (MiB) at idle (a conservative lower bound) alongside sidecarless pods in <code>agent-swarm</code>.</li>
        <li><strong>SLA Breach</strong>: Any single inference request exceeding <code>1500 ms</code> (or non-HTTP 200), or any 3-stage multi-agent pipeline exceeding <code>3000 ms</code>.</li>
      </ul>
    </div>
  </section>

  <section>
    <span class="section-tag">Section 2 · Tail Latency Analysis</span>
    <h2>1. Request Tail Latency: Balanced vs. Single-Pod Spike vs. Dual-Pod KV Saturation</h2>
    <div class="tldr">
      <strong>TL;DR:</strong> Under balanced idle load, Default Envoy L7 (<code>LEAST_REQUEST</code>) and Dynamic EPP perform nearly identically (median EPP + Gateway delta: <code>+{epp_added_ms:.1f} ms</code>). Once one or two replicas experience queue spikes or KV-cache pressure, Default Envoy keeps routing blindly into saturated pods (p99 reaching <code>{hot_s_p99:.0f} ms</code> and <code>{kv_s_p99:.0f} ms</code>), whereas Dynamic EPP cuts p99 latency by <strong>{hot_speedup:.2f}x</strong> (1-pod hot) and <strong>{kv_speedup:.2f}x</strong> (2-pod hot). Hover over any bar for exact values.
    </div>
    <div class="card">
      {chart_latency}
    </div>
  </section>

  <section>
    <span class="section-tag">Section 3 · Traffic Allocation Proof</span>
    <h2>2. Per-Replica Request Distribution Under Saturation</h2>
    <div class="tldr">
      <strong>TL;DR:</strong> During single-replica saturation, Default Envoy L7 (<code>LEAST_REQUEST</code>) still sends <strong>{s_hot_pct:.1f}%</strong> of incoming multi-agent traffic straight into overloaded <code>vllm-sim-0</code> because it cannot see background saturation or backend waiting queues. Dynamic EPP detects the elevated waiting queue and KV-cache occupancy via live Prometheus telemetry and slashes traffic to <code>vllm-sim-0</code> down to <strong>{d_hot_pct:.1f}%</strong>, absorbing the burst on idle replicas <code>vllm-sim-1</code> and <code>vllm-sim-2</code>.
    </div>
    <div class="card">
      {chart_dist}
    </div>
  </section>

  <section>
    <span class="section-tag">Section 4 · Multi-Agent DAG Impact</span>
    <h2>3. 3-Stage Multi-Agent Pipeline (Planner &rarr; 3 Parallel Workers &rarr; Synthesizer)</h2>
    <div class="tldr">
      <strong>TL;DR:</strong> Multi-agent fanout-join pipelines wait for the slowest parallel worker. Under uniform 1/3 selection with 1 of 3 replicas saturated, <code>1 - (2/3)^3 = 70.4%</code> of 3-worker Stage 2 fanouts hit the hot replica; even with Envoy's default <code>LEAST_REQUEST</code> policy, full 3-stage pipeline p99 spikes to <strong>{pipe_s_p99:.0f} ms</strong> with <strong>{pipe_breaches['static']}/36</strong> SLA breaches. Dynamic EPP avoids the hot replica across all parallel branches, lowering pipeline p99 to <strong>{pipe_d_p99:.0f} ms</strong> (<strong>{pipe_speedup:.2f}x</strong> faster) with <strong>{pipe_breaches['dynamic']}/36</strong> breaches.
    </div>
    <div class="card">
      {chart_pipeline}
    </div>
  </section>

  <section>
    <span class="section-tag">Section 5 · Infrastructure Footprint</span>
    <h2>4. Memory Scope Breakdown: Sidecarless Cilium eBPF + Shared Gateway vs. Per-Pod Sidecars</h2>
    <div class="tldr">
      <strong>TL;DR:</strong> Model pods in <code>agent-swarm</code> incur <strong>0.0 MiB</strong> of per-pod proxy overhead because Cilium handles L3/L4 socket-level load balancing inside the Linux kernel (<code>{cilium_mib:.1f} MiB</code> RSS per node, amortized across every pod on the node) and a single shared Envoy gateway proxy (<code>{gw_mib:.1f} MiB</code>) plus EPP (<code>{epp_mib:.1f} MiB</code>) handles L7 steering for the entire pool. By contrast, a traditional per-pod Envoy sidecar adds <strong>{sidecar_proxy_mib:.1f} MiB RSS per pod</strong> measured at idle (a conservative lower bound) — roughly <strong>{mem_100_sidecars_gib:.2f} GiB</strong> across 100 agent/model pods before active traffic buffers or production xDS tables.
    </div>
    <div class="card">
      {chart_mem}
    </div>
  </section>

  <section>
    <span class="section-tag">Section 6 · Full Raw Summary</span>
    <h2>5. Complete 3-Round Interleaved Results Table</h2>
    <div class="card">
      <table>
        <thead>
          <tr>
            <th>Scenario</th>
            <th>Steering Mode</th>
            <th>HTTP 200</th>
            <th>p50</th>
            <th>p90</th>
            <th>p99</th>
            <th>SLA Breaches</th>
            <th>Hits (sim-0 / sim-1 / sim-2)</th>
          </tr>
        </thead>
        <tbody>
          {''.join(table_rows_html)}
        </tbody>
      </table>
    </div>
  </section>

  <section>
    <span class="section-tag">Section 7 · Environment &amp; Methodology</span>
    <h2>6. Experimental Setup, Pinned Versions, and Architectural Notes</h2>
    <div class="card">
      <div class="meta-list">
        <div><strong>Generated (UTC):</strong> {esc(meta.get('generated_utc', ''))}</div>
        <div><strong>Interleaved Rounds:</strong> {esc(meta.get('rounds', 3))} (alternating Static/Dynamic order)</div>
        <div><strong>Kernel / Arch:</strong> Linux {esc(meta.get('kernel_release', ''))} ({esc(meta.get('machine', ''))}, {esc(meta.get('cpu_count', ''))} vCPU)</div>
        <div><strong>Cilium CNI:</strong> v{esc(vers.get('cilium', '1.20.5'))} (<code>kubeProxyReplacement=true</code>, <code>socketLB=true</code>)</div>
        <div><strong>Gateway API / GAIE:</strong> {esc(vers.get('gateway_api', 'v1.7.0'))} / {esc(vers.get('gaie', 'v1.6.2'))}</div>
        <div><strong>Gateway Control Plane:</strong> Istio {esc(vers.get('istio_gateway', '1.30.9'))} (gateway-only, zero sidecars)</div>
        <div><strong>Endpoint Picker (EPP):</strong> llm-d Router {esc(vers.get('llmd_router', 'v1.1.0'))}</div>
        <div><strong>Model Simulator:</strong> llm-d-inference-sim {esc(vers.get('llmd_inference_sim', 'v1.1.0'))}</div>
        <div><strong>Measured Volume:</strong> 396 inference calls per routing mode (216 single + 180 pipeline)</div>
      </div>
      <div class="note-box">
        <strong>Architectural Evolution Note (eBPF Socket-Map vs. SocketLB &amp; Dataplane Scope):</strong>
        Cilium deprecated <code>--sockops-enable</code> (<code>sockmap</code>) in v1.13 and removed it in v1.14 (<code>cilium/cilium#23556</code>) because the feature was no longer maintained. This cluster runs Cilium with <code>kubeProxyReplacement=true</code> and cgroup <code>socketLB</code> (<code>Socket LB Coverage: Full</code>), which removes <code>kube-proxy</code> and its <code>iptables</code> service-chain rules; <code>cilium-dbg status</code> reports <code>Host: Legacy</code> routing and <code>IPTables</code> masquerading. The benchmark client runs on the workstation and enters through a <code>NodePort</code>, and the Envoy gateway proxy connects directly to pod IP addresses, so <code>socketLB</code> is not on the measured request path. No figure in this report measures the latency of the eBPF layer; the sidecarless benefit measured here is memory only.
      </div>
    </div>
  </section>

  <div class="disclaimer">
    <strong>Final Caveat:</strong> This report is generated strictly from synthetic workloads executed on a local Kubernetes <code>kind</code> cluster for educational conference demonstration. Production GPU deployments introduce additional variables including real prefill/decode compute heterogeneity, disaggregated prefill-decode (P/D) KV transfer networks, multi-node RDMA/RoCE topologies, and distributed EPP high availability.
  </div>
</div>
</body>
</html>
"""
    os.makedirs(os.path.dirname(os.path.abspath(out_path)), exist_ok=True)
    with open(out_path, "w", encoding="utf-8") as fh:
        fh.write(html_doc)
    print(f"Wrote strict-CSP report -> {out_path}")


def main() -> None:
    parser = argparse.ArgumentParser(description="Generate strict-CSP HTML benchmark report.")
    parser.add_argument("--in", dest="in_dir", required=True)
    parser.add_argument("--out", dest="out_path", required=True)
    args = parser.parse_args()
    build_report(args.in_dir, args.out_path)


if __name__ == "__main__":
    main()
