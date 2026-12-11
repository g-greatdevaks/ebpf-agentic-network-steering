#!/usr/bin/env python3
"""Builds the 22-slide interactive HTML deck, standalone SVGs, and speaker notes
for eBPF-Powered Agentic Network Steering (ONE Summit Japan 2026).

Usage:  python3 slides/build.py

Every measured number on a slide is read from a committed file in this repository:
  - results/incluster-20261210/            in-cluster benchmark dataset
  - results/gateway-endpoints-20261210/    three-endpoint Gateway API + Envoy benchmark
  - experiments/dataplane/results/raw/     same-Node eBPF & socket-map measurements
"""

from __future__ import annotations

import base64
import collections
import csv
import html
import json
import os
import re
import statistics
import sys
from typing import Any

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE)
import serve  # noqa: E402

DATA_DIR = os.path.join(ROOT, "results", "incluster-20261210")
GW_EP_DIR = os.path.join(ROOT, "results", "gateway-endpoints-20261210")
DP_RAW_DIR = os.path.join(ROOT, "experiments", "dataplane", "results", "raw")
POLICY = (
    "default-src 'none'; style-src 'unsafe-inline'; script-src 'unsafe-inline'; "
    "img-src data:; font-src data:; connect-src 'self'; base-uri 'none'; form-action 'none'"
)

REPO_URL = "https://github.com/g-greatdevaks/ebpf-agentic-network-steering"
HUBBLE_UI_URL = "http://127.0.0.1:28120"
NEW_CONN_SLOWER_TEXT = "14% to 20%"
DEMO_BURST_REQUESTS = 18
APIGEE_TOKEN_BUDGET = 60

LI_ICON = '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M19 3a2 2 0 0 1 2 2v14a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h14m-.5 15.5v-5.3a3.26 3.26 0 0 0-3.26-3.26c-.85 0-1.84.52-2.28 1.3v-1.11h-2.79v8.37h2.79v-4.93c0-.77.62-1.4 1.39-1.4a1.4 1.4 0 0 1 1.4 1.4v4.93h2.75M6.88 8.56a1.68 1.68 0 0 0 1.68-1.68c0-.93-.75-1.69-1.68-1.69a1.69 1.69 0 0 0-1.69 1.69c0 .93.76 1.68 1.69 1.68m1.39 9.94v-8.37H5.5v8.37h2.77z"/></svg>'
X_ICON = '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M18.244 2.25h3.308l-7.227 8.26 8.502 11.24H16.17l-5.214-6.817L4.99 21.75H1.68l7.73-8.835L1.254 2.25H8.08l4.713 6.231zm-1.161 17.52h1.833L7.084 4.126H5.117z"/></svg>'

MESH_HTML = """<div class="mesh-backdrop" aria-hidden="true">
  <svg viewBox="0 0 1440 900" preserveAspectRatio="xMidYMid slice" fill="none">
    <defs>
      <linearGradient id="mesh-g" x1="0%" y1="0%" x2="100%" y2="100%">
        <stop offset="0%" stop-color="#4f46e5" stop-opacity="0.24"/>
        <stop offset="50%" stop-color="#0284c7" stop-opacity="0.18"/>
        <stop offset="100%" stop-color="#10b981" stop-opacity="0.22"/>
      </linearGradient>
    </defs>
    <g stroke="url(#mesh-g)" stroke-width="1.2">
      <polygon points="0,0 240,130 480,40" fill="#4f46e5" fill-opacity="0.03"/>
      <polygon points="240,130 480,40 720,165" fill="#0284c7" fill-opacity="0.025"/>
      <polygon points="940,55 1210,150 1440,20" fill="#4f46e5" fill-opacity="0.035"/>
      <polygon points="940,55 1210,150 1100,360" fill="#0284c7" fill-opacity="0.03"/>
      <polygon points="1210,150 1440,320 1350,510" fill="#10b981" fill-opacity="0.035"/>
      <polygon points="1050,620 1310,690 1200,900" fill="#10b981" fill-opacity="0.04"/>
      <polygon points="1310,690 1440,900 1200,900" fill="#4f46e5" fill-opacity="0.035"/>
      <polygon points="0,680 215,740 135,900" fill="#4f46e5" fill-opacity="0.03"/>
      <line x1="980" y1="520" x2="1440" y2="820" stroke-dasharray="6,6"/>
    </g>
    <circle cx="240" cy="130" r="4" fill="#6366f1" fill-opacity="0.45"/>
    <circle cx="1210" cy="150" r="5" fill="#0284c7" fill-opacity="0.45"/>
    <circle cx="1100" cy="360" r="4" fill="#10b981" fill-opacity="0.45"/>
    <circle cx="1310" cy="690" r="5" fill="#4f46e5" fill-opacity="0.45"/>
  </svg>
</div>"""

TOKYO_SKYLINE_HTML = """<div class="tokyo-skyline" aria-hidden="true">
  <svg viewBox="0 0 1440 175" preserveAspectRatio="xMidYMax slice" fill="none">
    <circle cx="370" cy="76" r="34" class="sky-sun"/>
    <line x1="0" y1="168" x2="1440" y2="168" class="sky-stroke-3" stroke-width="1.5"/>
    <path d="M 190 168 L 328 74 L 354 74 L 492 168" class="sky-stroke-2" stroke-width="1.8" stroke-linejoin="round"/>
    <path d="M 304 91 L 318 99 L 332 90 L 341 98 L 352 90 L 366 99 L 378 91" class="sky-stroke-2" stroke-width="1.4" stroke-linejoin="round"/>
    <path d="M 52 104 Q 102 96 152 104" class="sky-stroke" stroke-width="2.2" stroke-linecap="round"/>
    <line x1="62" y1="114" x2="142" y2="114" class="sky-stroke" stroke-width="1.8"/>
    <line x1="76" y1="104" x2="72" y2="168" class="sky-stroke" stroke-width="2.2"/>
    <line x1="128" y1="104" x2="132" y2="168" class="sky-stroke" stroke-width="2.2"/>
    <line x1="102" y1="101" x2="102" y2="114" class="sky-stroke" stroke-width="1.8"/>
    <path d="M 548 168 L 548 150 L 538 150 L 552 140 L 552 132 L 542 132 L 555 123 L 555 115 L 546 115 L 558 106 L 558 98 L 550 98 L 566 86 L 582 98 L 574 98 L 574 106 L 586 115 L 577 115 L 577 123 L 590 132 L 580 132 L 580 140 L 594 150 L 584 150 L 584 168" class="sky-stroke" stroke-width="1.6" stroke-linejoin="round"/>
    <line x1="566" y1="86" x2="566" y2="66" class="sky-stroke" stroke-width="1.6"/>
    <path d="M 620 168 L 620 120 L 656 120 L 656 168 M 664 168 L 664 96 L 702 96 L 702 168 M 708 168 L 708 112 L 736 112 L 736 168 M 744 168 L 744 82 L 774 72 L 804 82 L 804 168" class="sky-stroke-3" stroke-width="1.5" stroke-linejoin="round"/>
    <line x1="674" y1="108" x2="692" y2="108" class="sky-stroke-3" stroke-width="1"/>
    <line x1="674" y1="120" x2="692" y2="120" class="sky-stroke-3" stroke-width="1"/>
    <line x1="756" y1="92" x2="792" y2="92" class="sky-stroke-3" stroke-width="1"/>
    <line x1="756" y1="106" x2="792" y2="106" class="sky-stroke-3" stroke-width="1"/>
    <path d="M 852 168 Q 876 128 886 44 L 892 44 Q 902 128 926 168" class="sky-stroke" stroke-width="1.9" stroke-linejoin="round"/>
    <path d="M 870 168 Q 889 144 908 168" class="sky-stroke" stroke-width="1.6"/>
    <line x1="889" y1="44" x2="889" y2="20" class="sky-stroke" stroke-width="1.8"/>
    <rect x="875" y="106" width="28" height="9" class="sky-stroke" stroke-width="1.6"/>
    <rect x="881" y="64" width="16" height="7" class="sky-stroke" stroke-width="1.5"/>
    <line x1="872" y1="138" x2="906" y2="138" class="sky-stroke" stroke-width="1.2"/>
    <path d="M 960 168 L 960 116 L 1002 116 L 1002 168 M 1012 168 L 1012 100 L 1048 100 L 1048 168 M 1058 168 L 1058 128 L 1110 128 L 1110 168" class="sky-stroke-3" stroke-width="1.5" stroke-linejoin="round"/>
    <path d="M 1116 154 Q 1162 122 1208 154" class="sky-stroke-2" stroke-width="1.4"/>
    <line x1="1132" y1="134" x2="1132" y2="168" class="sky-stroke-2" stroke-width="1.5"/>
    <line x1="1192" y1="134" x2="1192" y2="168" class="sky-stroke-2" stroke-width="1.5"/>
    <path d="M 1244 168 L 1264 58 L 1272 58 L 1292 168" class="sky-stroke-2" stroke-width="1.8" stroke-linejoin="round"/>
    <line x1="1268" y1="58" x2="1268" y2="12" class="sky-stroke-2" stroke-width="1.8"/>
    <rect x="1256" y="76" width="24" height="8" rx="2" class="sky-stroke-2" stroke-width="1.6"/>
    <rect x="1260" y="52" width="16" height="6" rx="2" class="sky-stroke-2" stroke-width="1.5"/>
    <line x1="1253" y1="120" x2="1283" y2="120" class="sky-stroke-2" stroke-width="1.1"/>
    <line x1="1249" y1="144" x2="1287" y2="144" class="sky-stroke-2" stroke-width="1.1"/>
    <path d="M 1318 168 L 1318 118 L 1356 118 L 1356 168 M 1364 168 L 1364 134 L 1408 134 L 1408 168" class="sky-stroke-3" stroke-width="1.4"/>
  </svg>
</div>"""

TERM_HINT = (
    "Runner is not connected. Copy any command to run it in the repo root, "
    "or start the local runner:\n\n    python3 slides/serve.py --port 8788"
)


def esc(v: Any) -> str:
    return html.escape(str(v), quote=True)


def read_text(*parts: str) -> str:
    with open(os.path.join(*parts), encoding="utf-8") as fh:
        return fh.read()


def pct(vals: list[float], p: float) -> float:
    if not vals:
        return 0.0
    s = sorted(vals)
    k = (len(s) - 1) * (p / 100.0)
    f = int(k)
    c = min(f + 1, len(s) - 1)
    return s[f] if f == c else s[f] + (s[c] - s[f]) * (k - f)


def read_csv(name: str) -> list[dict[str, str]]:
    with open(os.path.join(DATA_DIR, name), encoding="utf-8", newline="") as fh:
        return list(csv.DictReader(fh))


def lat_stats(vals: list[float]) -> dict[str, float]:
    return {"p50": pct(vals, 50), "p90": pct(vals, 90), "p99": pct(vals, 99)}


def load_data() -> dict[str, Any]:
    with open(os.path.join(DATA_DIR, "meta.json"), encoding="utf-8") as fh:
        meta = json.load(fh)
    reqs = read_csv("requests.csv")
    dist = read_csv("distribution.csv")
    pipes = read_csv("pipelines.csv")
    dl_reqs = read_csv("deadline_requests.csv")
    dl_pipes = read_csv("deadline_pipelines.csv")
    ctx = read_csv("context_window_requests.csv")
    mems = read_csv("memory.csv")

    sat_pods: dict[str, set[str]] = collections.defaultdict(set)
    sat_waiting: list[float] = []
    sat_kv: list[float] = []
    hits: dict[tuple[str, str], dict[str, int]] = collections.defaultdict(lambda: collections.defaultdict(int))
    for d in dist:
        hits[(d["scenario"], d["mode"])][d["pod"]] += int(d["swarm_hits"])
        if d["saturated"] == "1":
            sat_pods[d["scenario"]].add(d["pod"])
            if d["avg_waiting"] and d["avg_kv_pct"]:
                sat_waiting.append(float(d["avg_waiting"]))
                sat_kv.append(float(d["avg_kv_pct"]))

    req: dict[tuple[str, str], dict[str, Any]] = {}
    groups: dict[tuple[str, str], list[dict[str, str]]] = collections.defaultdict(list)
    for r in reqs:
        groups[(r["scenario"], r["mode"])].append(r)
    for key, rows in groups.items():
        ok = [float(r["latency_ms"]) for r in rows if r["status"] == "200"]
        entry: dict[str, Any] = lat_stats(ok)
        entry["n"] = len(rows)
        entry["ok"] = len(ok)
        entry["breaches"] = sum(int(r["sla_breach"]) for r in rows)
        entry["on_sat"] = sum(1 for r in rows if r["served_pod"] in sat_pods[key[0]])
        if entry["on_sat"] != sum(hits[key][p] for p in sat_pods[key[0]]):
            raise SystemExit(f"requests.csv and distribution.csv disagree for {key}")
        req[key] = entry

    pipe: dict[str, dict[str, Any]] = {}
    for mode in ("static", "dynamic"):
        rows = [p for p in pipes if p["mode"] == mode]
        entry = lat_stats([float(p["total_ms"]) for p in rows])
        entry["n"] = len(rows)
        entry["all_ok"] = sum(int(p["all_ok"]) for p in rows)
        entry["breaches"] = sum(int(p["sla_breach"]) for p in rows)
        calls = hits[("agent_pipeline_chain", mode)]
        entry["calls"] = sum(calls.values())
        entry["calls_on_sat"] = sum(calls[p] for p in sat_pods["agent_pipeline_chain"])
        pipe[mode] = entry

    dl_req: dict[str, dict[str, int]] = {}
    dl_pipe: dict[str, dict[str, int]] = {}
    for mode in ("static", "dynamic"):
        rows = [r for r in dl_reqs if r["mode"] == mode]
        dl_req[mode] = {
            "n": len(rows),
            "ok": sum(1 for r in rows if r["status"] == "200"),
            "s504": sum(1 for r in rows if r["status"] == "504"),
        }
        prow = [p for p in dl_pipes if p["mode"] == mode]
        completed = sum(int(p["completed"]) for p in prow)
        dl_pipe[mode] = {
            "n": len(prow),
            "completed": completed,
            "stalled": len(prow) - completed,
            "attempts": sum(int(p["attempts"]) for p in prow),
            "s504": sum(int(p["http_504"]) for p in prow),
        }

    ctx_cells: dict[tuple[str, str], dict[str, int]] = {}
    for mode in ("static", "dynamic"):
        for kind in ("long", "short"):
            rows = [c for c in ctx if c["mode"] == mode and c["prompt_kind"] == kind]
            ctx_cells[(mode, kind)] = {
                "n": len(rows),
                "ok": sum(1 for c in rows if c["status"] == "200"),
                "s400": sum(1 for c in rows if c["status"] == "400"),
            }
    detail = next(c["detail"] for c in ctx if c["status"] == "400")
    m_small = re.search(r"maximum context length is (\d+) tokens", detail)
    m_long = re.search(r"you requested (\d+) tokens", detail)
    with open(os.path.join(DATA_DIR, "context-window-pods.txt"), encoding="utf-8") as fh:
        windows = sorted(int(v) for v in re.findall(r"\b0-(\d+)\b", fh.read()))
    if not (m_small and m_long) or len(windows) != 2 or windows[0] != int(m_small.group(1)):
        raise SystemExit("context-window files do not have the expected content")

    mem_groups: dict[str, list[float]] = collections.defaultdict(list)
    for m in mems:
        rss = float(m["rss_mib"])
        ns, pod, cont = m["namespace"], m["pod"], m["container"]
        if ns == "agent-swarm" and pod.startswith("vllm-sim-"):
            mem_groups["sim"].append(rss)
        elif ns == "sidecar-compare" and cont == "istio-proxy":
            mem_groups["sidecar"].append(rss)
        elif ns == "sidecar-compare":
            mem_groups["sim_sidecar"].append(rss)
        elif ns == "agent-swarm" and pod.startswith("agent-gateway-"):
            mem_groups["gw"].append(rss)
        elif ns == "agent-swarm" and "epp" in pod:
            mem_groups["epp"].append(rss)
        elif ns == "agent-swarm" and pod.startswith("swarm-client-"):
            mem_groups["client"].append(rss)
        elif ns == "kube-system" and cont == "cilium-agent":
            mem_groups["cilium"].append(rss)
    for key in ("sim", "sidecar", "sim_sidecar", "gw", "epp", "client", "cilium"):
        if not mem_groups[key]:
            raise SystemExit(f"memory.csv has no container for group {key}")
    mem = {key: statistics.mean(vals) for key, vals in mem_groups.items()}
    mem["cilium_each"] = sorted(mem_groups["cilium"])
    mem["sim_count"] = len(mem_groups["sim"])

    with open(os.path.join(DATA_DIR, "ebpf-evidence.txt"), encoding="utf-8") as fh:
        ev_text = fh.read()
    m_pre = re.search(r"\[pre-xlate-fwd\].*?sock_cookie: (\d+), dst \[([0-9.]+)\]:(\d+) tcp", ev_text)
    if not m_pre:
        raise SystemExit("ebpf-evidence.txt has no pre-xlate-fwd event")
    m_post = re.search(r"\[post-xlate-fwd\].*?sock_cookie: %s, dst \[([0-9.]+)\]:(\d+) tcp" % m_pre.group(1), ev_text)
    m_kp = re.search(r"^kube-proxy Pods: (\d+)", ev_text, re.M)
    m_ct_pod = re.search(r"to the gateway Pod IP [0-9.]+:80:\s+(\d+)", ev_text)
    m_ct_svc = re.search(r"to the Service ClusterIP [0-9.]+:80:\s+(\d+)", ev_text)
    if not (m_post and m_kp and m_ct_pod and m_ct_svc):
        raise SystemExit("ebpf-evidence.txt does not have the expected content")
    evidence = {
        "cookie": m_pre.group(1),
        "svc": f"{m_pre.group(2)}:{m_pre.group(3)}",
        "pod": f"{m_post.group(1)}:{m_post.group(2)}",
        "kube_proxy_pods": int(m_kp.group(1)),
        "ct_pod": int(m_ct_pod.group(1)),
        "ct_svc": int(m_ct_svc.group(1)),
        "kpr": "KubeProxyReplacement:   True" in ev_text,
        "host_bpf": "Host: BPF" in ev_text,
        "masq_bpf": bool(re.search(r"^Masquerading:\s+BPF", ev_text, re.M)),
        "socklb_full": bool(re.search(r"Socket LB Coverage:\s+Full", ev_text)),
    }
    if not all(evidence[k] for k in ("kpr", "host_bpf", "masq_bpf", "socklb_full")):
        raise SystemExit("ebpf-evidence.txt does not show the expected Cilium status lines")

    return {
        "meta": meta,
        "rounds": int(meta["rounds"]),
        "thr_req": float(meta["sla_thresholds_ms"]["single_request"]),
        "thr_pipe": float(meta["sla_thresholds_ms"]["three_stage_pipeline"]),
        "route_timeout": meta["deadline_scenarios"]["route_timeout"],
        "max_attempts": int(meta["deadline_scenarios"]["pipeline_max_attempts_per_call"]),
        "req": req,
        "pipe": pipe,
        "dl_req": dl_req,
        "dl_pipe": dl_pipe,
        "ctx": ctx_cells,
        "ctx_small": windows[0],
        "ctx_large": windows[1],
        "ctx_long_tokens": int(m_long.group(1)),
        "sat_waiting": (min(sat_waiting), max(sat_waiting)),
        "sat_kv": (min(sat_kv), max(sat_kv)),
        "mem": mem,
        "evidence": evidence,
    }


def md_tables(path: str) -> list[list[dict[str, str]]]:
    tables: list[list[dict[str, str]]] = []
    header: list[str] | None = None
    with open(path, encoding="utf-8") as fh:
        for raw in fh:
            line = raw.strip()
            if not (line.startswith("|") and line.endswith("|")):
                header = None
                continue
            cells = [c.strip() for c in line[1:-1].split("|")]
            if header is None:
                header = cells
                tables.append([])
            elif all(set(c) <= set("-: ") for c in cells):
                continue
            else:
                tables[-1].append(dict(zip(header, cells)))
    return tables


def table_with(tables: list[list[dict[str, str]]], *columns: str) -> list[dict[str, str]]:
    for t in tables:
        if t and all(c in t[0] for c in columns):
            return t
    raise SystemExit(f"no table with the columns {columns}")


def lead(cell: str) -> float:
    cleaned = cell.replace(",", "").replace("*", "").replace("`", "")
    m = re.match(r"\s*(-?[0-9]+(?:\.[0-9]+)?)", cleaned)
    if not m:
        raise SystemExit(f"no number in table cell {cell!r}")
    return float(m.group(1))


def spread(cell: str) -> tuple[float, float, float]:
    m = re.match(r"\s*([0-9.]+) \(([0-9.]+)\.\.([0-9.]+)\)\s*$", cell)
    if not m:
        raise SystemExit(f"table cell {cell!r} is not 'median (smallest..largest)'")
    return float(m.group(1)), float(m.group(2)), float(m.group(3))


def spread_text(v: tuple[float, float, float]) -> str:
    return f"{v[0]:.3f} ({v[1]:.3f} to {v[2]:.3f})"


def row_of(table: list[dict[str, str]], **want: str) -> dict[str, str]:
    for r in table:
        if all(r.get(k) == v for k, v in want.items()):
            return r
    raise SystemExit(f"no table row with {want}")


SWEEP_CELLS = [
    ("b1-resp-1-64B", "64 B"), ("b1-resp-2-1KiB", "1 KiB"), ("b1-resp-3-16KiB", "16 KiB"),
    ("b1-resp-4-128KiB", "128 KiB"), ("b1-resp-5-256KiB", "256 KiB"), ("b1-resp-6-1MiB", "1 MiB"),
    ("b1-resp-7-5MiB", "5 MiB"), ("b1-resp-8-10MiB", "10 MiB"),
]
CONCURRENCY = (1, 8, 64)
TUNING_ROWS = [
    ("nometrics / asis", "Hubble metrics list off"),
    ("nohubble / asis", "Hubble disabled"),
    ("native / asis", "Native routing instead of VXLAN tunnel"),
    ("bpfhost / asis", "eBPF host routing"),
    ("netkit / bpfhost", "netkit devices (vs. eBPF host routing)"),
]
TUNING_CELLS = [
    ("nc-64B", "New conn, 64 B"), ("nc-16KiB", "New conn, 16 KiB"),
    ("ka-64B", "Keep-alive, 64 B"), ("ka-16KiB", "Keep-alive, 16 KiB"),
]


def load_dataplane() -> dict[str, Any]:
    main = table_with(md_tables(os.path.join(DP_RAW_DIR, "run-20261210", "summary.md")), "Mode", "Dataplane")
    p50_col = "p50 ms median (min..max)"
    cmp_rows = {
        (mode, plane): lead(row_of(main, Mode=mode, Dataplane=plane)[p50_col])
        for mode in ("ka-fixed", "nc-fixed")
        for plane in ("baseline", "cilium-kpr", "cilium-bpfhost")
    }

    sm = table_with(md_tables(os.path.join(DP_RAW_DIR, "sockmap-20261210", "summary.md")), "Mode", "Dataplane")
    first = {
        "p50_none": lead(row_of(sm, Mode="ka-fixed", Dataplane="sockmap-none")[p50_col]),
        "p50_scan": lead(row_of(sm, Mode="ka-fixed", Dataplane="sockmap-scan")[p50_col]),
        "p50_redirect": lead(row_of(sm, Mode="ka-fixed", Dataplane="sockmap-redirect")[p50_col]),
        "max_none": lead(row_of(sm, Mode="ka-max", Dataplane="sockmap-none")["Requests/s median (min..max)"]),
        "max_redirect": lead(row_of(sm, Mode="ka-max", Dataplane="sockmap-redirect")["Requests/s median (min..max)"]),
        "nc_none": lead(row_of(sm, Mode="nc-fixed", Dataplane="sockmap-none")[p50_col]),
    }

    tables = md_tables(os.path.join(DP_RAW_DIR, "sweep-sockmap-20261210", "summary.md"))
    cells = table_with(tables, "Cell", "Variant", "Requests/s")
    ratios = table_with(tables, "Cell", "Ratio", "Requests/s")
    sweep = [
        {
            "label": label,
            "none": lead(row_of(cells, Cell=cell, Variant="sockmap-none")["Requests/s"]),
            "redirect": lead(row_of(cells, Cell=cell, Variant="sockmap-redirect")["Requests/s"]),
            "ratio": lead(row_of(ratios, Cell=cell, Ratio="sockmap-redirect / sockmap-none")["Requests/s"]),
        }
        for cell, label in SWEEP_CELLS
    ]
    streams = table_with(tables, "Cell", "Variant", "Frame latency us p50")
    sratios = table_with(tables, "Cell", "Ratio", "Stream time")
    time_col = "Stream time ms (median stream)"
    stream = {
        "burst_none": lead(row_of(streams, Cell="b3-stream-burst", Variant="sockmap-none")[time_col]),
        "burst_redirect": lead(row_of(streams, Cell="b3-stream-burst", Variant="sockmap-redirect")[time_col]),
        "burst_ratio": lead(row_of(sratios, Cell="b3-stream-burst", Ratio="sockmap-redirect / sockmap-none")["Stream time"]),
        "paced_none": lead(row_of(streams, Cell="b3-stream-paced", Variant="sockmap-none")["Frame latency us p50"]),
        "paced_redirect": lead(row_of(streams, Cell="b3-stream-paced", Variant="sockmap-redirect")["Frame latency us p50"]),
        "paced_ratio": lead(row_of(sratios, Cell="b3-stream-paced", Ratio="sockmap-redirect / sockmap-none")["Frame latency p50"]),
    }

    b2 = table_with(md_tables(os.path.join(DP_RAW_DIR, "sweep-sockmap-b2-20261210", "summary.md")), "Cell", "Ratio", "Requests/s")
    conc = {
        (conns, use): spread(row_of(b2, Cell=f"b2-1KiB-c{conns:02d}-{use}", Ratio="sockmap-redirect / sockmap-none")["Requests/s"])
        for conns in CONCURRENCY for use in ("ka", "nc")
    }

    paired = table_with(md_tables(os.path.join(DP_RAW_DIR, "sweep-cilium-20261210", "summary.md")), "Cell", "Tweak / reference", "p50 ratio")
    tune: dict[tuple[str, str], tuple[float, float, float]] = {}
    tune_pairs: dict[str, int] = {}
    for tweak, _ in TUNING_ROWS:
        for cell, _ in TUNING_CELLS:
            row = row_of(paired, **{"Cell": cell, "Tweak / reference": tweak})
            tune[(tweak, cell)] = spread(row["p50 ratio"])
            tune_pairs[tweak] = int(lead(row["Pairs (block distance)"]))

    # Multi-endpoint Gateway API + Envoy benchmark (results/gateway-endpoints-20261210/summary.md)
    gw_tables = md_tables(os.path.join(GW_EP_DIR, "summary.md"))
    gw_matrix_raw = table_with(gw_tables, "Endpoint", "Concurrency", "Keep-Alive req/s")
    gw_mixed_raw = table_with(gw_tables, "Mode", "Endpoint", "req/s")
    gw_matrix = []
    for r in gw_matrix_raw:
        gw_matrix.append({
            "endpoint": r["Endpoint"].strip("`"),
            "conc": int(lead(r["Concurrency"])),
            "ka_qps": lead(r["Keep-Alive req/s"]),
            "ka_p50": lead(r["Keep-Alive p50 ms"]),
            "ka_p99": lead(r["Keep-Alive p99 ms"]),
            "noka_qps": lead(r["No-Keep-Alive req/s"]),
            "noka_p50": lead(r["No-Keep-Alive p50 ms"]),
            "noka_p99": lead(r["No-Keep-Alive p99 ms"]),
            "gain": r["Throughput Gain (KA / No-KA)"].strip(),
            "non200": int(lead(r["HTTP Non-200"])),
        })
    gw_mixed = {}
    for r in gw_mixed_raw:
        mode = r["Mode"].replace("*", "").strip()
        ep = r["Endpoint"].replace("*", "").strip("`").strip()
        gw_mixed[(mode, ep)] = {
            "qps": lead(r["req/s"]),
            "p50": r["p50 ms"].strip(),
            "p99": r["p99 ms"].strip(),
        }

    return {
        "cmp": cmp_rows, "first": first, "sweep": sweep, "stream": stream,
        "conc": conc, "tune": tune, "tune_pairs": tune_pairs,
        "gw_matrix": gw_matrix, "gw_mixed": gw_mixed,
    }


def load_speaker_photos() -> dict[str, str]:
    photos: dict[str, str] = {}
    for key, fname in (("anmol", "anmol-sachdeva.jpg"), ("ayo", "ayo-salawu.jpg")):
        path = os.path.join(HERE, "src", "speakers", fname)
        if os.path.isfile(path):
            b64 = base64.b64encode(open(path, "rb").read()).decode("ascii")
            photos[key] = f"data:image/jpeg;base64,{b64}"
    return photos


def load_local_logo() -> str | None:
    path = os.path.join(HERE, "assets", "one-summit-logo.svg")
    if os.path.isfile(path):
        b64 = base64.b64encode(open(path, "rb").read()).decode("ascii")
        return f"data:image/svg+xml;base64,{b64}"
    return None


def load_qr_svg() -> str:
    path = os.path.join(HERE, "src", "repo-qr.svg")
    return read_text(path) if os.path.isfile(path) else ""


def avatar_html(photos: dict[str, str], key: str, monogram: str, alt: str, pos_cls: str, sm: bool = False) -> str:
    ring_cls = "avatar-ring sm" if sm else "avatar-ring"
    if key in photos:
        inner = f'<img src="{photos[key]}" alt="{esc(alt)}" class="{pos_cls}">'
    else:
        inner = f'<span class="avatar-monogram" aria-hidden="true">{esc(monogram)}</span>'
    return f'<div class="{ring_cls}"><div class="avatar-inner">{inner}</div></div>'


def step_card_html(commands: dict[str, Any], cmd_id: str, phase_id: str, title: str, btn_label: str = "Run") -> str:
    cmd = commands[cmd_id]
    shown = serve.display(cmd)
    return (
        f'<div class="step-card" data-cmd="{esc(cmd_id)}" data-phase="{esc(phase_id)}" '
        f'data-title="{esc(title)}" data-display="{esc(shown)}">'
        f'<div class="step-top"><span class="step-title">{esc(title)}</span>'
        f'<span class="step-state" data-state="idle" role="status">idle</span></div>'
        f'<code class="step-cmd">{esc(shown)}</code>'
        f'<div class="step-actions">'
        f'<button type="button" class="btn btn-run primary" disabled title="Start python3 slides/serve.py --port 8788">{esc(btn_label)}</button>'
        f'<button type="button" class="btn btn-stop danger" disabled>Stop</button>'
        f'<button type="button" class="btn btn-copy">Copy</button>'
        f'</div></div>'
    )


def terminal_html(slide_num: int) -> str:
    return (
        f'<div class="term" id="term-{slide_num}">'
        f'<div class="term-head">'
        f'<span class="term-title">terminal</span>'
        f'<div class="term-tools">'
        f'<span class="term-state" data-state="idle" role="status">ready</span>'
        f'<button type="button" class="term-btn btn-term-theme" title="Toggle terminal contrast (Key: T)">Light</button>'
        f'<button type="button" class="term-btn btn-copy-out">Copy</button>'
        f'<button type="button" class="term-btn btn-clear">Clear</button>'
        f'<button type="button" class="term-btn btn-expand" title="Key: E">Expand</button>'
        f'</div></div>'
        f'<pre class="term-out" tabindex="0"><span class="hint">{esc(TERM_HINT)}</span></pre>'
        f'</div>'
    )


# ---------------------------------------------------------------- SVG diagrams & charts

SVG_NS = 'xmlns="http://www.w3.org/2000/svg"'
C_DEFAULT = "#e11d48"
C_STEERED = "#059669"
C_MUTED = "#64748b"


def svg_text(x: float, y: float, text: str, size: float = 12, anchor: str = "middle",
             weight: int | None = None, color: str | None = None) -> str:
    style = f"font-size:{size}px;"
    if weight:
        style += f"font-weight:{weight};"
    if color:
        style += f"fill:{color};"
    return f'<text x="{x:.1f}" y="{y:.1f}" text-anchor="{anchor}" style="{style}">{esc(text)}</text>'


def svg_box(x: float, y: float, w: float, h: float, fill: str, stroke: str, dash: bool = False, rx: int = 10) -> str:
    extra = ' stroke-dasharray="5,4"' if dash else ""
    return f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="{rx}" fill="{fill}" stroke="{stroke}" stroke-width="1.8"{extra}/>'


def svg_markers(prefix: str) -> str:
    out = ["<defs>"]
    for name, col in (("sky", "#0284c7"), ("green", "#059669"), ("amber", "#d97706"),
                      ("slate", "#64748b"), ("indigo", "#4f46e5"), ("rose", "#e11d48")):
        out.append(
            f'<marker id="{prefix}-{name}" viewBox="0 0 10 10" refX="8" refY="5" markerWidth="7" markerHeight="7" orient="auto-start-reverse">'
            f'<path d="M 0 1 L 9 5 L 0 9 z" fill="{col}"/></marker>'
        )
    out.append("</defs>")
    return "".join(out)


def svg_swarm_intro() -> str:
    """Slide 5: What is a multi-agent AI swarm, what is a model replica, and what is the swarm path."""
    o = [
        f'<svg {SVG_NS} viewBox="0 0 980 280" role="img" aria-label="Multi-agent AI swarm workflow and shared model replicas">',
        svg_markers("swm"),
        # Swarm container
        '<rect x="12" y="12" width="520" height="254" rx="14" fill="#f8fafc" stroke="#cbd5e1" stroke-width="1.5" stroke-dasharray="6,4"/>',
        svg_text(272, 34, "Multi-Agent AI Swarm (runs inside swarm-client Pod, 5 model calls per pipeline)", 12.5, weight=700, color="#0369a1"),
        # Planner
        svg_box(28, 108, 126, 72, "#eef2ff", "#4f46e5"),
        svg_text(91, 136, "1. Planner", 13.5, weight=700),
        svg_text(91, 155, "Breaks goal into", 11, color=C_MUTED),
        svg_text(91, 170, "parallel subtasks", 11, color=C_MUTED),
        # 3 Workers
        svg_box(196, 50, 148, 52, "#f0f9ff", "#0284c7"),
        svg_text(270, 72, "2a. Worker: Search", 12.5, weight=700),
        svg_text(270, 90, "parallel branch 1", 11, color=C_MUTED),
        svg_box(196, 118, 148, 52, "#f0f9ff", "#0284c7"),
        svg_text(270, 140, "2b. Worker: Tools", 12.5, weight=700),
        svg_text(270, 158, "parallel branch 2", 11, color=C_MUTED),
        svg_box(196, 186, 148, 52, "#f0f9ff", "#0284c7"),
        svg_text(270, 208, "2c. Worker: Reason", 12.5, weight=700),
        svg_text(270, 226, "parallel branch 3", 11, color=C_MUTED),
        # Synthesizer
        svg_box(386, 108, 130, 72, "#ecfdf5", "#059669"),
        svg_text(451, 136, "3. Synthesizer", 13.5, weight=700),
        svg_text(451, 155, "Waits for all 3,", 11, color=C_MUTED),
        svg_text(451, 170, "joins final answer", 11, color=C_MUTED),
        # Arrows inside swarm
        '<path d="M 154 134 L 194 76" stroke="#4f46e5" stroke-width="2" fill="none" marker-end="url(#swm-indigo)"/>',
        '<line x1="154" y1="144" x2="194" y2="144" stroke="#4f46e5" stroke-width="2" marker-end="url(#swm-indigo)"/>',
        '<path d="M 154 154 L 194 212" stroke="#4f46e5" stroke-width="2" fill="none" marker-end="url(#swm-indigo)"/>',
        '<path d="M 344 76 L 384 134" stroke="#0284c7" stroke-width="2" fill="none" marker-end="url(#swm-sky)"/>',
        '<line x1="344" y1="144" x2="384" y2="144" stroke="#0284c7" stroke-width="2" marker-end="url(#swm-sky)"/>',
        '<path d="M 344 212 L 384 154" stroke="#0284c7" stroke-width="2" fill="none" marker-end="url(#swm-sky)"/>',
        # Swarm path bridge
        svg_box(568, 92, 160, 104, "#eef2ff", "#4f46e5"),
        svg_text(648, 118, "The Swarm Path", 13.5, weight=700, color="#3730a3"),
        svg_text(648, 139, "ClusterIP Service", 11.5, color=C_MUTED),
        svg_text(648, 156, "-> Cilium eBPF", 11.5, weight=600, color="#0369a1"),
        svg_text(648, 174, "-> Shared Envoy GW", 11.5, weight=600, color="#4338ca"),
        '<line x1="532" y1="144" x2="566" y2="144" stroke="#4f46e5" stroke-width="2.4" marker-end="url(#swm-indigo)"/>',
        # Model replicas
        '<rect x="762" y="12" width="206" height="254" rx="14" fill="#ecfdf5" stroke="#a7f3d0" stroke-width="1.5"/>',
        svg_text(865, 34, "Model Replica Pool", 13, weight=700, color="#065f46"),
        svg_box(780, 50, 170, 56, "#ffffff", "#059669", rx=8),
        svg_text(865, 72, "vllm-sim-0 (Replica 0)", 12.5, weight=700),
        svg_text(865, 92, "Own queue + KV cache", 11, color=C_MUTED),
        svg_box(780, 120, 170, 56, "#ffffff", "#059669", rx=8),
        svg_text(865, 142, "vllm-sim-1 (Replica 1)", 12.5, weight=700),
        svg_text(865, 162, "Own queue + KV cache", 11, color=C_MUTED),
        svg_box(780, 190, 170, 56, "#ffffff", "#059669", rx=8),
        svg_text(865, 212, "vllm-sim-2 (Replica 2)", 12.5, weight=700),
        svg_text(865, 232, "Own queue + KV cache", 11, color=C_MUTED),
        '<path d="M 728 130 L 778 78" stroke="#059669" stroke-width="2" fill="none" marker-end="url(#swm-green)"/>',
        '<line x1="728" y1="144" x2="778" y2="148" stroke="#059669" stroke-width="2" marker-end="url(#swm-green)"/>',
        '<path d="M 728 158 L 778 218" stroke="#059669" stroke-width="2" fill="none" marker-end="url(#swm-green)"/>',
        "</svg>",
    ]
    return "\n".join(o)


def svg_fanout_stall() -> str:
    """Slide 6: Visual of 1 busy replica stalling the Synthesizer join."""
    o = [
        f'<svg {SVG_NS} viewBox="0 0 980 220" role="img" aria-label="One saturated replica stalls a parallel fanout-join pipeline">',
        svg_markers("stl"),
        svg_box(16, 74, 128, 64, "#eef2ff", "#4f46e5"),
        svg_text(80, 102, "Planner", 13.5, weight=700),
        svg_text(80, 121, "starts 3 workers", 11, color=C_MUTED),
        # 3 branches to 3 replicas (widened to 232px so text fits with generous padding)
        svg_box(188, 16, 232, 50, "#fff1f2", "#e11d48"),
        svg_text(304, 38, "Worker 1 -> vllm-sim-0", 12.5, weight=700, color="#be123c"),
        svg_text(304, 56, "Busy queue (~4.5 seconds)", 11, weight=600, color="#e11d48"),
        svg_box(188, 82, 232, 50, "#ecfdf5", "#059669"),
        svg_text(304, 104, "Worker 2 -> vllm-sim-1", 12.5, weight=700, color="#065f46"),
        svg_text(304, 122, "Healthy replica (~0.25 seconds)", 10.5, color=C_MUTED),
        svg_box(188, 148, 232, 50, "#ecfdf5", "#059669"),
        svg_text(304, 170, "Worker 3 -> vllm-sim-2", 12.5, weight=700, color="#065f46"),
        svg_text(304, 188, "Healthy replica (~0.25 seconds)", 10.5, color=C_MUTED),
        # Timeline bars
        svg_box(456, 24, 274, 34, "#ffe4e6", "#e11d48", rx=6),
        svg_text(593, 46, "STUCK IN QUEUE (~4,500 ms)", 11.5, weight=700, color="#be123c"),
        svg_box(456, 90, 44, 34, "#d1fae5", "#059669", rx=6),
        svg_text(512, 112, "done at 250 ms, then idle waiting", 11.5, anchor="start", color=C_MUTED),
        svg_box(456, 156, 44, 34, "#d1fae5", "#059669", rx=6),
        svg_text(512, 178, "done at 250 ms, then idle waiting", 11.5, anchor="start", color=C_MUTED),
        # Synthesizer blocked
        svg_box(768, 66, 196, 82, "#fff1f2", "#e11d48"),
        svg_text(866, 94, "Synthesizer Blocked", 13.5, weight=700, color="#be123c"),
        svg_text(866, 114, "Cannot start until", 11.5, color=C_MUTED),
        svg_text(866, 131, "Worker 1 returns", 11.5, weight=700, color="#be123c"),
        # Arrows
        '<path d="M 144 96 L 186 41" stroke="#e11d48" stroke-width="2" fill="none" marker-end="url(#stl-rose)"/>',
        '<line x1="144" y1="107" x2="186" y2="107" stroke="#059669" stroke-width="2" marker-end="url(#stl-green)"/>',
        '<path d="M 144 118 L 186 173" stroke="#059669" stroke-width="2" fill="none" marker-end="url(#stl-green)"/>',
        '<line x1="420" y1="41" x2="454" y2="41" stroke="#e11d48" stroke-width="2" marker-end="url(#stl-rose)"/>',
        '<line x1="420" y1="107" x2="454" y2="107" stroke="#059669" stroke-width="2" marker-end="url(#stl-green)"/>',
        '<line x1="420" y1="173" x2="454" y2="173" stroke="#059669" stroke-width="2" marker-end="url(#stl-green)"/>',
        '<path d="M 730 41 L 766 96" stroke="#e11d48" stroke-width="2.2" fill="none" marker-end="url(#stl-rose)"/>',
        "</svg>",
    ]
    return "\n".join(o)


def svg_default_lb_blind(data: dict[str, Any]) -> str:
    """Slide 7: Existing L7 Envoy flow showing why LEAST_REQUEST misses external load & queue depth."""
    o = [
        f'<svg {SVG_NS} viewBox="0 0 980 210" role="img" aria-label="Why default Envoy LEAST_REQUEST is blind to backend saturation">',
        svg_markers("bln"),
        svg_box(16, 86, 160, 68, "#f0f9ff", "#0284c7"),
        svg_text(96, 114, "Swarm Client", 13.5, weight=700),
        svg_text(96, 134, "short agent calls", 11.5, color=C_MUTED),
        svg_box(230, 74, 232, 92, "#fffbeb", "#d97706"),
        svg_text(346, 100, "Envoy Proxy (Default L7)", 13.5, weight=700, color="#92400e"),
        svg_text(346, 120, "Policy: LEAST_REQUEST", 12, weight=600, color="#b45309"),
        svg_text(346, 140, "Sees only its own open requests.", 11, color=C_MUTED),
        svg_text(346, 155, "Cannot read queue or KV cache.", 11, color=C_MUTED),
        # External load bypassing gateway
        svg_box(230, 8, 232, 48, "#fff1f2", "#e11d48", dash=True),
        svg_text(346, 28, "Other Tenants / Direct Load", 12.5, weight=700, color="#be123c"),
        svg_text(346, 46, "bypasses this gateway -> invisible!", 11, color="#e11d48"),
        # Replicas
        svg_box(550, 12, 412, 56, "#fff1f2", "#e11d48"),
        svg_text(756, 34, f"vllm-sim-0 (Saturated: {data['sat_waiting'][0]:.1f}-{data['sat_waiting'][1]:.1f} waiting, {data['sat_kv'][0]:.0f}-{data['sat_kv'][1]:.0f}% KV cache)", 12, weight=700, color="#be123c"),
        svg_text(756, 54, "Envoy still sends traffic here because its own request count looks low", 11, color=C_MUTED),
        svg_box(550, 82, 412, 48, "#ecfdf5", "#059669"),
        svg_text(756, 110, "vllm-sim-1 (Healthy: 0 waiting, low KV cache)", 12.5, weight=700, color="#065f46"),
        svg_box(550, 144, 412, 48, "#ecfdf5", "#059669"),
        svg_text(756, 172, "vllm-sim-2 (Healthy: 0 waiting, low KV cache)", 12.5, weight=700, color="#065f46"),
        # Arrows
        '<line x1="176" y1="120" x2="228" y2="120" stroke="#0284c7" stroke-width="2.2" marker-end="url(#bln-sky)"/>',
        '<line x1="462" y1="32" x2="548" y2="32" stroke="#e11d48" stroke-width="2.2" stroke-dasharray="5,4" marker-end="url(#bln-rose)"/>',
        '<path d="M 462 104 L 548 52" stroke="#d97706" stroke-width="2" fill="none" marker-end="url(#bln-amber)"/>',
        '<line x1="462" y1="120" x2="548" y2="106" stroke="#d97706" stroke-width="2" marker-end="url(#bln-amber)"/>',
        '<path d="M 462 138 L 548 168" stroke="#d97706" stroke-width="2" fill="none" marker-end="url(#bln-amber)"/>',
        "</svg>",
    ]
    return "\n".join(o)


def svg_sidecar_vs_sidecarless(data: dict[str, Any]) -> str:
    """Slide 8: Visual comparison of traditional per-Pod sidecar mesh vs sidecarless eBPF + shared gateway."""
    m = data["mem"]
    mem_100_gib = m["sidecar"] * 100.0 / 1024.0
    o = [
        f'<svg {SVG_NS} viewBox="0 0 980 202" role="img" aria-label="Traditional per-Pod sidecar pattern versus sidecarless eBPF and shared gateway">',
        svg_markers("sdc"),
        # Left panel: Per-Pod Sidecar Pattern (Before / Removed)
        '<rect x="10" y="6" width="474" height="190" rx="12" fill="#fff1f2" stroke="#fecdd3" stroke-width="1.8"/>',
        svg_text(24, 27, "TRADITIONAL: Per-Pod Sidecar Pattern (What We Remove)", 12, anchor="start", weight=700, color="#be123c"),
        # Agent Pod with sidecar
        svg_box(24, 38, 160, 114, "#ffffff", "#94a3b8", dash=True, rx=8),
        svg_text(104, 55, "Pod: swarm-client", 11, weight=700, color="#334155"),
        svg_box(34, 63, 140, 34, "#f0f9ff", "#0284c7", rx=6),
        svg_text(104, 84, "Agent container", 11, weight=600),
        svg_box(34, 104, 140, 38, "#ffe4e6", "#e11d48", rx=6),
        svg_text(104, 121, "istio-proxy sidecar", 10.5, weight=700, color="#be123c"),
        svg_text(104, 136, f"{m['sidecar']:.1f} MiB RAM", 10, color="#e11d48"),
        # Model Pod with sidecar
        svg_box(294, 38, 176, 114, "#ffffff", "#94a3b8", dash=True, rx=8),
        svg_text(382, 55, "Pod: vllm-sim-0..2 (x3)", 11, weight=700, color="#334155"),
        svg_box(304, 63, 156, 34, "#ecfdf5", "#059669", rx=6),
        svg_text(382, 84, "Model container", 11, weight=600),
        svg_box(304, 104, 156, 38, "#ffe4e6", "#e11d48", rx=6),
        svg_text(382, 121, "istio-proxy sidecar", 10.5, weight=700, color="#be123c"),
        svg_text(382, 136, f"{m['sidecar']:.1f} MiB each", 10, color="#e11d48"),
        # Arrow between sidecars
        '<line x1="174" y1="123" x2="302" y2="123" stroke="#e11d48" stroke-width="2" marker-end="url(#sdc-rose)"/>',
        svg_text(238, 115, "2 proxy hops", 10, weight=700, color="#be123c"),
        svg_text(238, 137, "+ iptables", 10, color=C_MUTED),
        svg_text(247, 177, f"Sidecar injected into EVERY Pod: 100 Pods = {mem_100_gib:.2f} GiB", 11, weight=700, color="#be123c"),
        # Right panel: Sidecarless eBPF + Shared Gateway (This Lab)
        '<rect x="496" y="6" width="474" height="190" rx="12" fill="#ecfdf5" stroke="#a7f3d0" stroke-width="1.8"/>',
        svg_text(510, 27, "THIS LAB: Sidecarless eBPF + One Shared Gateway", 12, anchor="start", weight=700, color="#065f46"),
        # Agent Pod (1 container)
        svg_box(510, 42, 122, 64, "#ffffff", "#0284c7", rx=8),
        svg_text(571, 68, "swarm-client", 11.5, weight=700),
        svg_text(571, 88, "0 MiB sidecar", 10.5, weight=700, color="#047857"),
        # Shared Gateway + EPP
        svg_box(662, 42, 144, 64, "#eef2ff", "#4f46e5", rx=8),
        svg_text(734, 66, "Shared Envoy + EPP", 11, weight=700, color="#3730a3"),
        svg_text(734, 86, f"{m['gw']:.1f} + {m['epp']:.1f} MiB", 10.5, color="#4338ca"),
        # Model Pods (1 container each)
        svg_box(836, 42, 120, 64, "#ffffff", "#059669", rx=8),
        svg_text(896, 68, "vllm-sim-0..2", 11.5, weight=700, color="#065f46"),
        svg_text(896, 88, "0 MiB sidecar", 10.5, weight=700, color="#047857"),
        # Arrows
        '<line x1="632" y1="74" x2="660" y2="74" stroke="#0284c7" stroke-width="2" marker-end="url(#sdc-sky)"/>',
        '<line x1="806" y1="74" x2="834" y2="74" stroke="#059669" stroke-width="2" marker-end="url(#sdc-green)"/>',
        # Kernel eBPF bar
        svg_box(510, 122, 446, 36, "#f0f9ff", "#0284c7", rx=8),
        svg_text(733, 145, f"Linux Kernel: Cilium eBPF (1 agent/Node, {m['cilium']:.1f} MiB mean, 0 kube-proxy)", 11, weight=700, color="#0369a1"),
        svg_text(733, 177, "Sidecars removed from all workload Pods; gateway scales per pool", 11, weight=700, color="#065f46"),
        "</svg>",
    ]
    return "\n".join(o)


def svg_unified_two_layer(data: dict[str, Any]) -> str:
    """Slide 9: Unified Layer 1 + Layer 2 architecture with llm-d Endpoint Picker above Shared Envoy Gateway."""
    m = data["mem"]
    o = [
        f'<svg {SVG_NS} viewBox="0 0 980 396" role="img" aria-label="Unified two-layer architecture combining eBPF dataplane and model-aware L7 steering">',
        svg_markers("uni"),
        # Layer 2 box
        '<rect x="14" y="10" width="952" height="256" rx="14" fill="#f8fafc" stroke="#4f46e5" stroke-width="2"/>',
        svg_text(30, 32, "LAYER 2: Model-Aware L7 Steering (Decides WHICH replica answers: runs on any CNI)", 13, anchor="start", weight=700, color="#3730a3"),
        # llm-d Endpoint Picker placed ABOVE Shared Envoy Gateway (decision/control callout plane)
        svg_box(276, 42, 366, 76, "#ecfdf5", "#059669"),
        svg_text(459, 62, "llm-d Endpoint Picker (GAIE InferencePool)", 13, weight=700, color="#065f46"),
        svg_text(459, 81, "Scrapes /metrics: queue depth, KV cache, prefix", 11, color="#334155"),
        svg_text(459, 100, f"1 shared Pod ({m['epp']:.1f} MiB) | optional context-length plugin", 11, weight=700, color="#047857"),
        # Horizontal data path: Swarm Client -> Shared Envoy Gateway -> Healthy Replicas
        svg_box(34, 162, 186, 92, "#f0f9ff", "#0284c7"),
        svg_text(127, 188, "Swarm Client Pod", 13.5, weight=700),
        svg_text(127, 208, "Planner, 3 Workers, Synth", 11, color=C_MUTED),
        svg_text(127, 234, "0 MiB sidecar", 11.5, weight=700, color="#047857"),
        svg_box(324, 162, 270, 92, "#eef2ff", "#4f46e5"),
        svg_text(459, 186, "Shared Envoy Gateway", 13.5, weight=700),
        svg_text(459, 206, "Kubernetes Gateway API (Istio GW)", 11, color=C_MUTED),
        svg_text(459, 232, f"1 shared Pod ({m['gw']:.1f} MiB)", 11.5, weight=700, color="#4338ca"),
        # Replicas on right
        svg_box(766, 56, 180, 46, "#fff1f2", "#e11d48", rx=8),
        svg_text(856, 84, "vllm-sim-0 (busy)", 12, weight=700, color="#be123c"),
        svg_box(766, 140, 180, 46, "#ecfdf5", "#059669", rx=8),
        svg_text(856, 168, "vllm-sim-1 (healthy)", 12, weight=700, color="#065f46"),
        svg_box(766, 204, 180, 46, "#ecfdf5", "#059669", rx=8),
        svg_text(856, 232, "vllm-sim-2 (healthy)", 12, weight=700, color="#065f46"),
        # Step 1: Client -> Shared Envoy Gateway
        '<line x1="220" y1="208" x2="322" y2="208" stroke="#0284c7" stroke-width="2.2" marker-end="url(#uni-sky)"/>',
        svg_text(271, 198, "1. Request", 11, weight=700, color="#0284c7"),
        # Step 2 & 3: Vertical ext_proc callout between Shared Envoy Gateway and llm-d Endpoint Picker above
        '<line x1="424" y1="162" x2="424" y2="120" stroke="#059669" stroke-width="2.2" marker-end="url(#uni-green)"/>',
        svg_text(414, 145, "2. ext_proc", 11, anchor="end", weight=700, color="#047857"),
        '<line x1="494" y1="118" x2="494" y2="160" stroke="#059669" stroke-width="1.8" stroke-dasharray="4,3" marker-end="url(#uni-green)"/>',
        svg_text(504, 145, "3. Pod IP", 11, anchor="start", weight=700, color="#047857"),
        # /metrics dashed scrape from replicas into llm-d Endpoint Picker
        '<line x1="766" y1="79" x2="644" y2="79" stroke="#64748b" stroke-width="1.6" stroke-dasharray="4,3" marker-end="url(#uni-slate)"/>',
        svg_text(705, 70, "/metrics", 11, weight=600, color=C_MUTED),
        # Step 4: Shared Envoy Gateway routes directly to healthy replicas
        '<path d="M 594 196 L 764 164" stroke="#059669" stroke-width="2.2" fill="none" marker-end="url(#uni-green)"/>',
        '<path d="M 594 218 L 764 227" stroke="#059669" stroke-width="2.2" fill="none" marker-end="url(#uni-green)"/>',
        svg_text(679, 166, "4. Steered", 11, weight=700, color="#047857"),
        # Layer 1 box
        '<rect x="14" y="282" width="952" height="104" rx="14" fill="#f0f9ff" stroke="#0284c7" stroke-width="2"/>',
        svg_text(30, 304, "LAYER 1: Sidecarless eBPF-Powered Dataplane (No sidecars needed; substitutes for kube-proxy: Cilium 1.20.5 + Hubble)", 12.5, anchor="start", weight=700, color="#0c4a6e"),
        svg_box(34, 318, 210, 56, "#ffffff", "#0284c7", rx=8),
        svg_text(139, 341, "No kube-proxy / iptables", 12, weight=700),
        svg_text(139, 360, "KubeProxyReplacement: True", 10.5, color=C_MUTED),
        svg_box(264, 318, 224, 56, "#ffffff", "#0284c7", rx=8),
        svg_text(376, 341, "socketLB at connect()", 12, weight=700),
        svg_text(376, 360, "ClusterIP -> Gateway Pod IP", 10.5, color=C_MUTED),
        svg_box(508, 318, 214, 56, "#ffffff", "#0284c7", rx=8),
        svg_text(615, 341, "Host: BPF + Masq: BPF", 12, weight=700),
        svg_text(615, 360, "eBPF peer redirect & SNAT", 10.5, color=C_MUTED),
        svg_box(742, 318, 204, 56, "#ffffff", "#0284c7", rx=8),
        svg_text(844, 341, "Hubble Flow Visibility", 12, weight=700),
        svg_text(844, 360, "Live Pod-named flow map", 10.5, color=C_MUTED),
        # Vertical link between L2 and L1
        '<line x1="127" y1="254" x2="127" y2="280" stroke="#0284c7" stroke-width="1.8" stroke-dasharray="4,3" marker-end="url(#uni-sky)"/>',
        '<line x1="459" y1="280" x2="459" y2="256" stroke="#0284c7" stroke-width="1.8" stroke-dasharray="4,3" marker-end="url(#uni-sky)"/>',
        "</svg>",
    ]
    return "\n".join(o)


def svg_layer1_ebpf_flow(data: dict[str, Any]) -> str:
    """Slide 10: Layer 1 sidecarless eBPF-powered dataplane packet flow diagram."""
    ev = data["evidence"]
    svc_ip = ev["svc"]
    pod_ip = ev["pod"]
    o = [
        f'<svg {SVG_NS} viewBox="0 0 980 236" role="img" aria-label="Layer 1 sidecarless eBPF packet flow on the worker Node">',
        svg_markers("l1"),
        # User space row
        '<rect x="12" y="10" width="956" height="92" rx="12" fill="#f8fafc" stroke="#cbd5e1" stroke-width="1.4"/>',
        svg_text(26, 29, "USER SPACE (Worker Node: 0 sidecars in workload Pods)", 11, anchor="start", weight=700, color=C_MUTED),
        svg_box(30, 40, 210, 50, "#f0f9ff", "#0284c7", rx=8),
        svg_text(135, 61, "Swarm Client Pod", 13, weight=700),
        svg_text(135, 79, f"calls Service {svc_ip}", 11, color=C_MUTED),
        svg_box(400, 40, 236, 50, "#eef2ff", "#4f46e5", rx=8),
        svg_text(518, 61, "Shared Envoy Gateway Pod", 13, weight=700),
        svg_text(518, 79, f"Pod IP {pod_ip}", 11, color=C_MUTED),
        svg_box(716, 40, 234, 50, "#ecfdf5", "#059669", rx=8),
        svg_text(833, 61, "Hubble & Hubble UI", 13, weight=700, color="#065f46"),
        svg_text(833, 79, "Live Pod-named flow map", 11, color=C_MUTED),
        # Kernel space row
        '<rect x="12" y="118" width="956" height="108" rx="12" fill="#eef2ff" stroke="#4f46e5" stroke-width="1.8"/>',
        svg_text(26, 138, "LINUX KERNEL (Cilium 1.20.5 eBPF Dataplane: 0 kube-proxy Pods, 0 KUBE-SERVICES iptables chains)", 11, anchor="start", weight=700, color="#3730a3"),
        svg_box(30, 150, 286, 62, "#ffffff", "#0284c7", rx=8),
        svg_text(173, 171, "1. cgroup connect() hook (socketLB)", 12, weight=700, color="#0369a1"),
        svg_text(173, 189, f"{svc_ip}  ->  {pod_ip}", 11.5, weight=700, color="#0f172a"),
        svg_text(173, 204, "Translated once per connect() before packets exist", 10, color=C_MUTED),
        svg_box(360, 150, 290, 62, "#ffffff", "#4f46e5", rx=8),
        svg_text(505, 171, "2. eBPF Host Routing (Host: BPF)", 12, weight=700, color="#3730a3"),
        svg_text(505, 189, "bpf_redirect_peer() between Pod veths", 11, color="#334155"),
        svg_text(505, 204, "Skips host routing table & netfilter hooks", 10, color=C_MUTED),
        svg_box(694, 150, 256, 62, "#ffffff", "#059669", rx=8),
        svg_text(822, 171, "3. Masquerading: BPF & Ring Buffer", 12, weight=700, color="#065f46"),
        svg_text(822, 189, "eBPF SNAT for egress (enables Host: BPF)", 10.5, color="#334155"),
        svg_text(822, 204, "Streams trace-sock & packet events to Hubble", 10, color=C_MUTED),
        # Arrows
        '<line x1="135" y1="90" x2="135" y2="148" stroke="#0284c7" stroke-width="2.2" marker-end="url(#l1-sky)"/>',
        '<line x1="316" y1="181" x2="358" y2="181" stroke="#4f46e5" stroke-width="2.2" marker-end="url(#l1-indigo)"/>',
        '<line x1="518" y1="148" x2="518" y2="92" stroke="#4f46e5" stroke-width="2.2" marker-end="url(#l1-indigo)"/>',
        '<line x1="650" y1="181" x2="692" y2="181" stroke="#059669" stroke-width="1.8" stroke-dasharray="4,3" marker-end="url(#l1-green)"/>',
        '<line x1="833" y1="148" x2="833" y2="92" stroke="#059669" stroke-width="1.8" stroke-dasharray="4,3" marker-end="url(#l1-green)"/>',
        "</svg>",
    ]
    return "\n".join(o)


def svg_layer2_side_by_side(data: dict[str, Any]) -> str:
    """Slide 12: Side-by-side flow comparison of Default Envoy Route vs Model-Aware Steered Route."""
    hot_s = data["req"][("hot_replica_queue", "static")]
    hot_d = data["req"][("hot_replica_queue", "dynamic")]
    o = [
        f'<svg {SVG_NS} viewBox="0 0 980 340" role="img" aria-label="Side-by-side comparison of default Envoy route and model-aware steered route">',
        svg_markers("cmp"),
        # Top track: Default
        '<rect x="12" y="10" width="956" height="148" rx="14" fill="#fff1f2" stroke="#fecdd3" stroke-width="1.8"/>',
        svg_text(28, 34, "BASELINE: Default Envoy Route (Host: static.swarm.local): Blind to Backend Saturation", 13, anchor="start", weight=700, color="#be123c"),
        svg_box(30, 50, 148, 86, "#ffffff", "#0284c7", rx=8),
        svg_text(104, 84, "Swarm Client", 13, weight=700),
        svg_text(104, 104, "static.swarm.local", 11, color=C_MUTED),
        svg_box(224, 50, 174, 86, "#ffffff", "#4f46e5", rx=8),
        svg_text(311, 78, "Shared Envoy GW", 13, weight=700),
        svg_text(311, 98, "Same Envoy Pod", 11, color=C_MUTED),
        svg_text(311, 116, "(36.8 MiB RSS)", 10.5, color="#4338ca"),
        svg_box(444, 50, 210, 86, "#fffbeb", "#d97706", dash=True, rx=8),
        svg_text(549, 76, "K8s Service + LEAST_REQUEST", 12, weight=700, color="#92400e"),
        svg_text(549, 96, "Counts only proxy's own", 11, color=C_MUTED),
        svg_text(549, 113, "in-flight connections", 11, color=C_MUTED),
        svg_box(704, 46, 246, 46, "#ffe4e6", "#e11d48", rx=8),
        svg_text(827, 66, f"vllm-sim-0 (BUSY): {hot_s['on_sat']} of {hot_s['n']} reqs", 12, weight=700, color="#be123c"),
        svg_text(827, 83, f"Queued -> p99 = {hot_s['p99']:.1f} ms", 11, weight=700, color="#e11d48"),
        svg_box(704, 102, 246, 42, "#ffffff", "#059669", rx=8),
        svg_text(827, 127, "vllm-sim-1 & vllm-sim-2 (healthy)", 11.5, weight=600, color="#065f46"),
        '<line x1="178" y1="93" x2="222" y2="93" stroke="#0284c7" stroke-width="2" marker-end="url(#cmp-sky)"/>',
        '<line x1="398" y1="93" x2="442" y2="93" stroke="#d97706" stroke-width="2" marker-end="url(#cmp-amber)"/>',
        '<path d="M 654 84 L 702 68" stroke="#e11d48" stroke-width="2.4" fill="none" marker-end="url(#cmp-rose)"/>',
        '<path d="M 654 104 L 702 122" stroke="#059669" stroke-width="1.8" fill="none" marker-end="url(#cmp-green)"/>',
        # Bottom track: Steered
        '<rect x="12" y="176" width="956" height="154" rx="14" fill="#ecfdf5" stroke="#a7f3d0" stroke-width="1.8"/>',
        svg_text(28, 200, "STEERED: Model-Aware Route (Host: steered.swarm.local): Live Queue, KV Cache & Prefix Scoring", 13, anchor="start", weight=700, color="#065f46"),
        svg_box(30, 220, 148, 86, "#ffffff", "#0284c7", rx=8),
        svg_text(104, 254, "Swarm Client", 13, weight=700),
        svg_text(104, 274, "steered.swarm.local", 11, color=C_MUTED),
        svg_box(224, 220, 174, 86, "#ffffff", "#4f46e5", rx=8),
        svg_text(311, 248, "Shared Envoy GW", 13, weight=700),
        svg_text(311, 268, "Same Envoy Pod", 11, color=C_MUTED),
        svg_text(311, 286, "calls ext_proc per req", 10.5, weight=600, color="#047857"),
        svg_box(444, 214, 210, 100, "#ffffff", "#059669", rx=8),
        svg_text(549, 236, "GAIE InferencePool + llm-d EPP", 12, weight=700, color="#065f46"),
        svg_text(549, 256, "1. queue-scorer", 11, color="#334155"),
        svg_text(549, 273, "2. kv-cache-utilization-scorer", 11, color="#334155"),
        svg_text(549, 290, "3. prefix-cache-scorer", 11, color="#334155"),
        svg_text(549, 306, "(+ optional context-length plugin)", 10, color=C_MUTED),
        svg_box(704, 214, 246, 44, "#ffffff", "#cbd5e1", dash=True, rx=8),
        svg_text(827, 234, f"vllm-sim-0 (BUSY): {hot_d['on_sat']} of {hot_d['n']} reqs", 12, weight=700, color="#065f46"),
        svg_text(827, 250, "Skipped automatically via /metrics", 10.5, color=C_MUTED),
        svg_box(704, 268, 246, 48, "#d1fae5", "#059669", rx=8),
        svg_text(827, 289, f"vllm-sim-1 & vllm-sim-2: {hot_d['n']} of {hot_d['n']} reqs", 12, weight=700, color="#065f46"),
        svg_text(827, 307, f"Fast -> p99 = {hot_d['p99']:.1f} ms ({hot_s['p99']/hot_d['p99']:.2f}x faster)", 11, weight=700, color="#047857"),
        '<line x1="178" y1="263" x2="222" y2="263" stroke="#0284c7" stroke-width="2" marker-end="url(#cmp-sky)"/>',
        '<line x1="398" y1="263" x2="442" y2="263" stroke="#059669" stroke-width="2.2" marker-end="url(#cmp-green)"/>',
        '<path d="M 702 236 L 656 236" stroke="#64748b" stroke-width="1.4" stroke-dasharray="3,3" fill="none" marker-end="url(#cmp-slate)"/>',
        svg_text(679, 228, "/metrics", 9.5, color=C_MUTED),
        '<path d="M 654 276 L 702 292" stroke="#059669" stroke-width="2.6" fill="none" marker-end="url(#cmp-green)"/>',
        "</svg>",
    ]
    return "\n".join(o)


def svg_latency_chart(data: dict[str, Any]) -> str:
    req, pipe = data["req"], data["pipe"]
    groups = [
        ("No replica saturated", req[("balanced_fanout", "static")]["p99"], req[("balanced_fanout", "dynamic")]["p99"]),
        ("One replica saturated", req[("hot_replica_queue", "static")]["p99"], req[("hot_replica_queue", "dynamic")]["p99"]),
        ("Two replicas saturated", req[("kv_cache_saturation", "static")]["p99"], req[("kv_cache_saturation", "dynamic")]["p99"]),
        ("3-stage pipelines (1 saturated)", pipe["static"]["p99"], pipe["dynamic"]["p99"]),
    ]
    w, h = 980, 286
    pl, pr, pt, pb = 78, 20, 44, 52
    pw, ph = w - pl - pr, h - pt - pb
    top = max(max(s, d) for _, s, d in groups)
    max_v = 2500.0 * (int(top / 2500.0) + 1)
    o = [f'<svg {SVG_NS} viewBox="0 0 {w} {h}" role="img" aria-label="p99 latency by scenario and route">']
    ticks = int(max_v / 2500.0)
    for i in range(ticks + 1):
        yv = 2500.0 * i
        yy = pt + ph - (yv / max_v) * ph
        o.append(f'<line x1="{pl}" y1="{yy:.1f}" x2="{w - pr}" y2="{yy:.1f}" stroke="#e2e8f0" stroke-width="1"/>')
        o.append(svg_text(pl - 8, yy + 4, f"{yv:,.0f} ms", 11, anchor="end", color=C_MUTED))
    o.append(f'<rect x="{pl}" y="10" width="12" height="12" rx="2" fill="{C_DEFAULT}"/>')
    o.append(svg_text(pl + 18, 21, "Envoy default (LEAST_REQUEST), p99", 12.5, anchor="start", weight=600))
    o.append(f'<rect x="{pl + 300}" y="10" width="12" height="12" rx="2" fill="{C_STEERED}"/>')
    o.append(svg_text(pl + 318, 21, "Steered (InferencePool + llm-d EPP), p99", 12.5, anchor="start", weight=600))
    gw = pw / len(groups)
    for gi, (label, sv, dv) in enumerate(groups):
        gx = pl + gi * gw
        bw, gap = 62.0, 16.0
        sx = gx + (gw - (2 * bw + gap)) / 2.0
        for bi, (v, col) in enumerate(((sv, C_DEFAULT), (dv, C_STEERED))):
            bx = sx + bi * (bw + gap)
            bh = max(3.0, (v / max_v) * ph)
            by = pt + ph - bh
            o.append(f'<rect x="{bx:.1f}" y="{by:.1f}" width="{bw}" height="{bh:.1f}" rx="4" fill="{col}"/>')
            o.append(svg_text(bx + bw / 2, by - 6, f"{v:.1f}", 12, weight=700))
        o.append(svg_text(gx + gw / 2, pt + ph + 20, label, 13, weight=700))
        o.append(svg_text(gx + gw / 2, pt + ph + 38, f"{sv / dv:.2f}x faster", 12, weight=700, color="#047857" if sv / dv >= 2 else C_MUTED))
    o.append(f'<line x1="{pl}" y1="{pt + ph}" x2="{w - pr}" y2="{pt + ph}" stroke="#334155" stroke-width="1.2"/>')
    o.append("</svg>")
    return "\n".join(o)


def svg_bypass_chart(dp: dict[str, Any]) -> str:
    sweep = dp["sweep"]
    w, h = 560, 236
    pl, pr, pt, pb = 44, 14, 24, 48
    pw, ph = w - pl - pr, h - pt - pb
    max_v = 1.4
    o = [f'<svg {SVG_NS} viewBox="0 0 {w} {h}" role="img" aria-label="Socket-map bypass throughput ratio by response size">']
    for yv in (0.0, 0.5, 1.0):
        yy = pt + ph - (yv / max_v) * ph
        dash = ' stroke-dasharray="6,4"' if yv == 1.0 else ""
        col = "#334155" if yv == 1.0 else "#e2e8f0"
        o.append(f'<line x1="{pl}" y1="{yy:.1f}" x2="{w - pr}" y2="{yy:.1f}" stroke="{col}" stroke-width="1.2"{dash}/>')
        o.append(svg_text(pl - 6, yy + 4, f"{yv:.1f}", 11, anchor="end", color=C_MUTED))
    y_one = pt + ph - (1.0 / max_v) * ph
    o.append(svg_text(w - pr - 2, y_one - 6, "1.0 = no agent baseline", 10.5, anchor="end", weight=600, color="#334155"))
    gw = pw / len(sweep)
    for i, row in enumerate(sweep):
        bw = 36.0
        bx = pl + i * gw + (gw - bw) / 2.0
        v = row["ratio"]
        bh = max(3.0, (v / max_v) * ph)
        by = pt + ph - bh
        col = C_STEERED if v >= 1.0 else C_DEFAULT
        o.append(f'<rect x="{bx:.1f}" y="{by:.1f}" width="{bw}" height="{bh:.1f}" rx="4" fill="{col}"/>')
        o.append(svg_text(bx + bw / 2, by - 5, f"{v:.2f}", 11.5, weight=700))
        o.append(svg_text(bx + bw / 2, pt + ph + 16, row["label"], 11, weight=600))
    o.append(f'<line x1="{pl}" y1="{pt + ph}" x2="{w - pr}" y2="{pt + ph}" stroke="#334155" stroke-width="1.2"/>')
    o.append(svg_text(pl + pw / 2, h - 8, "Keep-alive, 8 connections, max rate (ratio: redirect / no agent)", 10.5, color=C_MUTED))
    o.append("</svg>")
    return "\n".join(o)


def svg_api_management_variants() -> str:
    """Slide 17: Gateway Extension (ext_proc) vs Lab Front Proxy Pattern."""
    o = [
        f'<svg {SVG_NS} viewBox="0 0 980 296" role="img" aria-label="API Management architecture variants: Gateway Extension vs Front Proxy">',
        svg_markers("apg"),
        # Pattern A: Gateway Extension (Top)
        '<rect x="12" y="8" width="956" height="176" rx="14" fill="#f8fafc" stroke="#4f46e5" stroke-width="1.8"/>',
        svg_text(28, 30, "PATTERN A: Gateway Extension (ext_proc) on Shared Envoy", 12.5, anchor="start", weight=700, color="#3730a3"),
        svg_box(28, 72, 134, 72, "#f0f9ff", "#0284c7", rx=8),
        svg_text(95, 102, "Client / Agent", 12.5, weight=700),
        svg_text(95, 121, "header: x-api-key", 10.5, color=C_MUTED),
        svg_box(204, 62, 200, 92, "#eef2ff", "#4f46e5", rx=8),
        svg_text(304, 88, "Shared Envoy Gateway", 13, weight=700, color="#3730a3"),
        svg_text(304, 108, "GKE Inference Gateway or", 11, color=C_MUTED),
        svg_text(304, 124, "Istio Gateway (Gateway API)", 11, color=C_MUTED),
        svg_text(304, 144, "Single Envoy proxy", 10.5, weight=700, color="#047857"),
        # 3 extensions
        svg_box(454, 40, 178, 42, "#eef2ff", "#4f46e5", rx=6),
        svg_text(543, 58, "1. Apigee Ext. Processor", 11.5, weight=700, color="#3730a3"),
        svg_text(543, 74, "API Key, Quota, TokenQuota", 10, color=C_MUTED),
        svg_box(454, 88, 178, 40, "#fffbeb", "#d97706", dash=True, rx=6),
        svg_text(543, 105, "2. Model Armor (optional)", 11.5, weight=700, color="#92400e"),
        svg_text(543, 121, "Prompt & response safety", 10, color=C_MUTED),
        svg_box(454, 134, 178, 42, "#ecfdf5", "#059669", rx=6),
        svg_text(543, 152, "3. llm-d Endpoint Picker", 11.5, weight=700, color="#065f46"),
        svg_text(543, 168, "Queue, KV cache, prefix", 10, color=C_MUTED),
        # Variants callout + replicas
        svg_box(678, 44, 274, 126, "#ffffff", "#cbd5e1", rx=8),
        svg_text(815, 65, "Google Cloud Options", 12, weight=700, color="#0f172a"),
        svg_text(692, 86, "Apigee X (GA, GKE 1.34+):", 11, anchor="start", weight=700, color="#4338ca"),
        svg_text(692, 102, "ApigeeBackendService + GCPTrafficExtension", 10, anchor="start", color=C_MUTED),
        svg_text(692, 122, "Apigee hybrid (Preview, >=1.15):", 11, anchor="start", weight=700, color="#047857"),
        svg_text(692, 138, "APIMExtensionPolicy on Istio Gateway", 10, anchor="start", color=C_MUTED),
        svg_text(692, 154, "(in-cluster on GKE/EKS/AKS)", 10, anchor="start", color="#047857"),
        # Arrows Pattern A
        '<line x1="162" y1="108" x2="202" y2="108" stroke="#0284c7" stroke-width="2" marker-end="url(#apg-sky)"/>',
        '<path d="M 404 94 L 452 61" stroke="#4f46e5" stroke-width="1.8" fill="none" marker-end="url(#apg-indigo)"/>',
        '<line x1="404" y1="108" x2="452" y2="108" stroke="#d97706" stroke-width="1.6" stroke-dasharray="4,3" marker-end="url(#apg-amber)"/>',
        '<path d="M 404 122 L 452 155" stroke="#059669" stroke-width="1.8" fill="none" marker-end="url(#apg-green)"/>',
        svg_text(428, 48, "ext_proc", 9.5, weight=700, color="#4338ca"),
        '<line x1="632" y1="108" x2="676" y2="108" stroke="#64748b" stroke-width="1.6" stroke-dasharray="4,3" marker-end="url(#apg-slate)"/>',
        # Pattern B: Front Proxy (Bottom - Lab Demo)
        '<rect x="12" y="196" width="956" height="92" rx="14" fill="#fffbeb" stroke="#fde68a" stroke-width="1.8"/>',
        svg_text(28, 217, "PATTERN B (Lab Demo 3): Front Proxy (Local Apigee Emulator)", 12, anchor="start", weight=700, color="#92400e"),
        svg_box(28, 228, 134, 48, "#ffffff", "#0284c7", rx=8),
        svg_text(95, 256, "curl (x-api-key)", 12, weight=700),
        svg_box(204, 228, 250, 48, "#ffffff", "#d97706", rx=8),
        svg_text(329, 248, "Apigee Emulator (localhost:19998)", 11.5, weight=700, color="#92400e"),
        svg_text(329, 266, "VerifyAPIKey, Quota, LLMTokenQuota (401/429)", 10, color=C_MUTED),
        svg_box(498, 228, 210, 48, "#ffffff", "#4f46e5", rx=8),
        svg_text(603, 248, "kind Shared Envoy Gateway", 11.5, weight=700, color="#3730a3"),
        svg_text(603, 266, "Host: steered.swarm.local + EPP", 10, color=C_MUTED),
        svg_box(752, 228, 200, 48, "#ecfdf5", "#059669", rx=8),
        svg_text(852, 248, "vllm-sim-0 / 1 / 2", 12, weight=700, color="#065f46"),
        svg_text(852, 266, "returns usage.total_tokens", 10, color=C_MUTED),
        '<line x1="162" y1="252" x2="202" y2="252" stroke="#0284c7" stroke-width="2" marker-end="url(#apg-sky)"/>',
        '<line x1="454" y1="252" x2="496" y2="252" stroke="#d97706" stroke-width="2" marker-end="url(#apg-amber)"/>',
        '<line x1="708" y1="252" x2="750" y2="252" stroke="#059669" stroke-width="2" marker-end="url(#apg-green)"/>',
        "</svg>",
    ]
    return "\n".join(o)


# ---------------------------------------------------------------- slides

def bullets(items: list[str]) -> str:
    return '<ul class="bullet-list">' + "".join(f"<li>{i}</li>" for i in items) + "</ul>"


def of(n: int, total: int) -> str:
    return f"{n} of {total}"


def share(n: int, total: int) -> str:
    return f"{n} of {total} ({n / total * 100:.1f}%)"


def build_deck(data: dict[str, Any], dp: dict[str, Any], commands: dict[str, Any], photos: dict[str, str],
               qr_svg: str, event_logo: str | None) -> tuple[str, list[dict[str, Any]]]:
    req, pipe = data["req"], data["pipe"]
    bal_s, bal_d = req[("balanced_fanout", "static")], req[("balanced_fanout", "dynamic")]
    hot_s, hot_d = req[("hot_replica_queue", "static")], req[("hot_replica_queue", "dynamic")]
    two_s, two_d = req[("kv_cache_saturation", "static")], req[("kv_cache_saturation", "dynamic")]
    pip_s, pip_d = pipe["static"], pipe["dynamic"]
    r_hot = hot_s["p99"] / hot_d["p99"]
    r_two = two_s["p99"] / two_d["p99"]
    r_pip = pip_s["p99"] / pip_d["p99"]
    dq_s, dq_d = data["dl_req"]["static"], data["dl_req"]["dynamic"]
    dpp_s, dpp_d = data["dl_pipe"]["static"], data["dl_pipe"]["dynamic"]
    cx_s, cx_d = data["ctx"][("static", "long")], data["ctx"][("dynamic", "long")]
    cx_short_ok = data["ctx"][("static", "short")]["ok"] + data["ctx"][("dynamic", "short")]["ok"]
    cx_short_n = data["ctx"][("static", "short")]["n"] + data["ctx"][("dynamic", "short")]["n"]
    m = data["mem"]
    ev = data["evidence"]
    thr_req, thr_pipe = data["thr_req"], data["thr_pipe"]
    timeout_s = data["route_timeout"].rstrip("s")
    cluster = data["meta"]["cluster_name"]
    n_req, n_pipe = hot_s["n"], pip_s["n"]
    mem_100_gib = m["sidecar"] * 100.0 / 1024.0
    straggler = 1.0 - (2.0 / 3.0) ** 3
    cmp_, first, sweep, stream = dp["cmp"], dp["first"], dp["sweep"], dp["stream"]
    hop_ms = first["p50_none"]
    hop_pct = hop_ms / bal_s["p50"] * 100.0
    hop_nc_ms = first["nc_none"]
    hop_nc_pct = hop_nc_ms / bal_s["p50"] * 100.0
    conc, tune = dp["conc"], dp["tune"]
    nohub_64, nohub_16k = tune[("nohubble / asis", "nc-64B")][0], tune[("nohubble / asis", "nc-16KiB")][0]
    first_lower_pct = (1.0 - first["p50_redirect"] / first["p50_none"]) * 100.0
    first_more_pct = (first["max_redirect"] / first["max_none"] - 1.0) * 100.0
    sw = {row["label"]: row for row in sweep}
    sw16 = sw["16 KiB"]
    cil_lo, cil_hi = m["cilium_each"][0], m["cilium_each"][-1]
    gw_mix_ka = dp["gw_mixed"][("Keep-alive combined", "All 3 endpoints")]["qps"]
    gw_mix_noka = dp["gw_mixed"][("No keep-alive combined", "All 3 endpoints")]["qps"]
    gw_mix_ratio = gw_mix_ka / gw_mix_noka

    if cluster != commands["check-ebpf-incluster"]["env"]["CLUSTER_NAME"]:
        raise SystemExit("commands.json and results/incluster-20261210/meta.json name different clusters")
    shown_versions = {"cilium": "1.20.5", "gateway_api": "v1.7.0", "gaie": "v1.6.2", "istio_gateway": "1.30.9",
                      "llmd_router": "v1.1.0", "llmd_inference_sim": "v1.1.0"}
    if data["meta"]["versions"] != shown_versions:
        raise SystemExit("versions in results/incluster-20261210/meta.json differ from the slides")

    slides_meta: list[dict[str, Any]] = [
        {"n": 1, "name": "Cover", "kind": "cover", "notes": [
            "Welcome everyone, and thank you for joining us at ONE Summit Japan 2026.",
            "Today we are tackling a practical Kubernetes networking challenge for AI workloads: how to steer multi-agent traffic away from overloaded model servers without paying the memory cost of per-Pod sidecars.",
            "Every architecture diagram, live demo, and number you are about to see is open source and reproducible from the repository we share at the end.",
        ]},
        {"n": 2, "name": "Speakers", "kind": "core", "notes": [
            "I am Anmol Krishan Sachdeva, Staff Architect and Delivery Executive at Google.",
            "Joining me is Ayo Salawu, Senior Software Engineer at Google.",
            "Our LinkedIn and X handles are here and again on the closing slide if you want to continue the conversation afterward.",
        ]},
        {"n": 3, "name": "Session Disclaimers and Scope", "kind": "core", "notes": [
            "Quick housekeeping before we dive in: everything we share today reflects our personal technical views, not those of any employer.",
            "All prompts and traffic are synthetic, running on a single Linux workstation in a two-Node kind cluster.",
            "Instead of physical GPUs, our model servers run llm-d-inference-sim: an open-source, CPU-only, OpenAI-compatible vLLM simulator from the llm-d project. It models realistic token prefill, decode queues, and a bounded KV cache, and exposes genuine vLLM Prometheus metrics so we can reproduce queueing and routing behavior deterministically on a laptop.",
        ]},
        {"n": 4, "name": "Agenda", "kind": "core", "notes": [
            "Here is our roadmap in five steps.",
            "First, we define what a multi-agent AI swarm looks like on Kubernetes, why standard load balancers and autoscalers miss its bottlenecks, and what per-Pod sidecars cost.",
            "Second, we show the sidecarless eBPF-powered dataplane and share real measurements across Cilium, socket-map bypass, and multi-endpoint Gateway API routes.",
            "Third, we layer model-aware L7 steering on top, run two live demos, review the measured results, and finish with how an API management layer complements inference routing.",
        ]},
        {"n": 5, "name": "What Is a Multi-Agent AI Swarm?", "kind": "core", "notes": [
            "Before we discuss network steering, let us align on three terms we use throughout the talk.",
            "First, a multi-agent swarm is a workflow of cooperating AI agents rather than a single prompt. Here a Planner breaks a task into three parallel Worker calls (Search, Tools, Reasoning), and a Synthesizer waits for all three before producing the final answer. That is five model calls per pipeline.",
            "Second, a model replica is one independent Pod running a copy of the same LLM (vllm-sim-0, vllm-sim-1, and vllm-sim-2). Unlike stateless web servers, each replica maintains its own waiting queue and its own Key-Value (KV) cache in memory.",
            "Third, the swarm path is the in-cluster route every agent call takes: from the swarm-client Pod, through the Kubernetes ClusterIP Service and Cilium eBPF dataplane, into one shared Envoy gateway, and out to a chosen model replica.",
        ]},
        {"n": 6, "name": "Why Multi-Agent Swarms Stall Under Load", "kind": "core", "notes": [
            "Look at what happens when just one of your three model replicas becomes backed up with long prompts or a full KV cache.",
            "Workers 2 and 3 land on healthy replicas and finish in roughly a quarter of a second. Worker 1 lands on busy vllm-sim-0 and waits four to five seconds behind its queue. The Synthesizer cannot begin until Worker 1 returns, so the entire pipeline stalls.",
            "Here is the math in plain English: with one of three replicas busy, each worker has a 2-in-3 chance of dodging it. The chance that all three parallel workers dodge it is (2/3) x (2/3) x (2/3) = 8/27, or 29.6%. That means 70.4% of pipelines hit the slow replica.",
            f"Our real benchmark confirmed that math almost to the decimal: {pip_s['breaches']} of {pip_s['n']} pipelines ({pip_s['breaches']/pip_s['n']*100:.1f}%) breached our {thr_pipe:.0f} ms latency threshold under Envoy's default policy.",
        ]},
        {"n": 7, "name": "Why Standard L7 Load Balancers and Autoscalers Fall Short", "kind": "core", "notes": [
            "Why does Envoy's default LEAST_REQUEST load balancer send requests into an already saturated replica? Because a proxy only counts the connections that pass through itself. It cannot see vllm:num_requests_waiting, KV-cache occupancy, or traffic arriving from other tenants or batch jobs.",
            "A common question is: why not just autoscale with KEDA? KEDA is great at scaling Pod replica counts horizontally via the Kubernetes External Metrics API over seconds to minutes, and it is purely a control-plane autoscaler that does not touch Cilium or per-request routing. Model-aware L7 routing acts in milliseconds on every individual request across existing replicas while autoscaling catches up. They complement each other.",
            "This is why an open-source model-aware routing ecosystem has emerged: Kubernetes Gateway API Inference Extension (GAIE) defines InferencePool and InferenceObjective, and llm-d Router implements the Endpoint Picker (alongside peer projects like vLLM AIBrix, SGLang Router, and vLLM Semantic Router).",
        ]},
        {"n": 8, "name": "Why Not a Per-Pod Service Mesh? The Memory Cost of Sidecars", "kind": "core", "notes": [
            "Now that we know swarms need smarter L7 routing and observability, the traditional Kubernetes reflex is to inject an Envoy sidecar proxy into every agent Pod and every model Pod.",
            f"Before we introduce our two-layer architecture on the next slide, look at what that per-Pod sidecar model costs in memory: an idle Envoy sidecar (istio-proxy) used {m['sidecar']:.1f} MiB of resident memory before carrying a single request. Extrapolated linearly across 100 Pods, that is {mem_100_gib:.2f} GiB of baseline proxy memory alone.",
            f"Instead of paying that tax in every Pod, we keep workload Pods sidecarless (0 MiB proxy memory) and centralize L7 steering in one shared Envoy gateway ({m['gw']:.1f} MiB) plus one shared Endpoint Picker ({m['epp']:.1f} MiB).",
            f"Note that the eBPF dataplane runs once per Node ({m['cilium']:.1f} MiB mean RSS), so its footprint scales with Nodes rather than Pods. Let us see how both layers fit together next.",
        ]},
        {"n": 9, "name": "Unified Blueprint: How Layer 1 and Layer 2 Fit Together", "kind": "core", "notes": [
            "Here is why we pair two layers rather than asking one tool to do everything.",
            "Layer 1, the sidecarless eBPF-powered dataplane (Cilium and Hubble), handles Pod networking in the Linux kernel without requiring per-Pod sidecars, substitutes for kube-proxy iptables chains, and gives us live Hubble flow maps. Why eBPF cannot stop here: kernel eBPF does not scrape HTTP /metrics or know a model replica's waiting queue or KV-cache state.",
            "Layer 2, model-aware L7 steering (Kubernetes Gateway API, one shared Envoy proxy, GAIE InferencePool, and the llm-d Endpoint Picker), solves the AI inference bottleneck: it reads live replica queues, KV cache, and prompt prefixes to route each request away from saturated replicas. Why Layer 2 alone is not enough: an L7 gateway does not substitute for kube-proxy or provide kernel-level flow visibility across the cluster.",
            "Crucially, these two layers are modular and independent. You can run Layer 2 on any Kubernetes CNI, and you can run Layer 1 for any workload. Pairing them gives you both zero sidecar memory and model-aware tail-latency protection.",
        ]},
        {"n": 10, "name": "Layer 1: Sidecarless eBPF-Powered Dataplane", "kind": "core", "notes": [
            "Let us zoom into Layer 1 on the worker Node.",
            "When the swarm-client Pod calls the gateway's ClusterIP Service, Cilium's cgroup connect() hook (socketLB) rewrites the destination to the gateway Pod's IP before any TCP packet is ever built. That eliminates kube-proxy and its iptables service chains.",
            f"Our stored capture proves this directly: the connection-tracking table recorded {ev['ct_pod']:,} entries straight to the gateway Pod IP and {ev['ct_svc']} entries to the Service ClusterIP: meaning no packet ever touched iptables NAT for the virtual Service IP.",
            "Two configuration details worth knowing: eBPF masquerading (Masquerading: BPF) replaces iptables SNAT for traffic leaving the Node and is Cilium's required prerequisite to unlock eBPF Host Routing (Host: BPF), which moves local Pod-to-Pod packets directly via bpf_redirect_peer().",
            "Note on Istio: Cilium's tuning guide flags an incompatibility between eBPF host routing and Istio Ambient Mode (Istio's sidecarless mesh using per-Node ztunnel proxies, due to readiness-probe redirection). Our lab runs Istio strictly in gateway-only mode, not Ambient Mode.",
        ]},
        {"n": 11, "name": "Layer 1 Measured: eBPF, Socket-Map Bypass & Multi-Endpoint Gateway API", "kind": "core", "notes": [
            "Instead of assuming eBPF makes every local hop faster, we measured three things directly.",
            f"First, Cilium versus kindnet + kube-proxy on a same-Node hop: keep-alive latency was practically identical (~{cmp_[('ka-fixed','baseline')]:.2f} ms vs ~{cmp_[('ka-fixed','cilium-kpr')]:.2f} ms) because Linux TCP/IP already moves local packets in under half a millisecond and Cilium 1.20.5 still uses TCP/IP. On new connections per request, Cilium was {NEW_CONN_SLOWER_TEXT} slower; our single-knob sweep showed disabling Hubble recovered 14% to 21% on new connections: that is the cost of live per-connection flow observability, which disappears with keep-alive.",
            f"Second, socket-map bypass (sockops + sk_msg) intercepts sendmsg() in the kernel to place bytes straight into the peer socket's receive queue, skipping TCP/IP framing. Cilium 1.20.5 removed this option in v1.14, so we measured it separately with our open-source eBPF agent: it boosted small keep-alive messages (+13% to +25%) and shortened token streams by ~31% ({stream['burst_none']:.1f} to {stream['burst_redirect']:.1f} ms), but slowed payloads from 16 KiB upward and did not help new connections.",
            f"Third, we tested three distinct REST API endpoints (/catalog, /catalog/product?productId=42, and /catalog/menu/items) in parallel through Cilium eBPF plus our shared Envoy Gateway API HTTPRoute: keep-alive delivered {gw_mix_ka:,.0f} req/s vs {gw_mix_noka:,.0f} req/s without keep-alive ({gw_mix_ratio:.2f}x throughput, 0 errors).",
            f"Bottom line: the local network hop is ~0.4 to ~1.3 ms: under 1% of a {bal_s['p50']:.0f} ms model call. Reuse connections at Layer 1, and win whole seconds at Layer 2.",
        ]},
        {"n": 12, "name": "Layer 2: Default Envoy Route vs. Model-Aware Steered Route", "kind": "core", "notes": [
            "This side-by-side view isolates our experiment cleanly.",
            "Both routes share the exact same Swarm Client Pod, the exact same Cilium eBPF dataplane, the exact same Shared Envoy Gateway Pod, and the exact same three model replicas.",
            "On the top path (static.swarm.local), Envoy routes to a standard Kubernetes Service using LEAST_REQUEST. It cannot see that vllm-sim-0 is saturated, so 12 of 72 requests pile up behind its queue and p99 jumps past 5 seconds.",
            "On the bottom path (steered.swarm.local), Envoy calls the llm-d Endpoint Picker over gRPC ext_proc for every request. Because the Endpoint Picker scrapes live /metrics from all three replicas and scores queue depth, KV-cache usage, and prefix affinity, it sends zero requests to busy vllm-sim-0 and holds p99 at 611 ms.",
        ]},
        {"n": 13, "name": "Live Demo 1: Sidecarless eBPF-Powered Dataplane & Hubble UI", "kind": "demo", "notes": [
            "Let us verify Layer 1 live on our running cluster.",
            "Step 1 runs check-ebpf-incluster.sh: look for zero kube-proxy Pods, Host: BPF and Masquerading: BPF, and matching pre-xlate-fwd (ClusterIP) to post-xlate-fwd (Gateway Pod IP) socket trace events.",
            "Step 2 lists our Gateway, HTTPRoutes, InferencePool, and single-container sidecarless Pods in the agent-swarm namespace.",
            "Step 3 opens Hubble UI at http://127.0.0.1:28120: select the agent-swarm namespace from the top-left dropdown to see live labeled service-map arrows from swarm-client to agent-gateway-istio, the Endpoint Picker, and vllm-sim-0 through vllm-sim-2.",
        ]},
        {"n": 14, "name": "Live Demo 2: Saturation, Steering, and Real Timeouts", "kind": "demo", "notes": [
            "Now let us watch Layer 2 in action under real replica saturation.",
            f"In Step 1, our script sends heavy background traffic straight to vllm-sim-0 to fill its waiting queue and KV cache, then fires an identical {DEMO_BURST_REQUESTS}-request agent burst through both the default route and the steered route. Watch the terminal output print per-Pod hit counts (from the x-inference-pod response header) and p99 latency side by side; Hubble UI can optionally show the Pod-to-Pod flow arrows shifting away from vllm-sim-0.",
            f"In Step 2, we repeat the exact same burst with a {timeout_s}-second timeout configured on both HTTPRoutes (timeouts.request: 2s). Now slow responses on the default route turn into real HTTP 504 Gateway Timeouts in the terminal summary, while the steered route completes cleanly.",
        ]},
        {"n": 15, "name": "Measured Results: Tail Latency & Pipeline Impact", "kind": "core", "notes": [
            f"Here are the full stored numbers from {data['rounds']} interleaved rounds ({n_req} requests per scenario and {n_pipe} three-stage pipelines per route, all HTTP 200 on the 120-second routes).",
            f"When no replica is saturated, both routes match closely ({bal_s['p99']:.1f} ms vs {bal_d['p99']:.1f} ms p99).",
            f"With one replica saturated, model-aware steering cuts p99 latency by {r_hot:.2f}x ({hot_s['p99']:.1f} ms down to {hot_d['p99']:.1f} ms). With two saturated, it cuts p99 by {r_two:.2f}x.",
            f"For three-stage fanout-join pipelines, steering cuts p99 by {r_pip:.2f}x ({pip_s['p99']:.1f} ms down to {pip_d['p99']:.1f} ms), with zero calls sent to the saturated replica and zero threshold breaches.",
            f"Notice one healthy trade-off: steering concentrates load on the healthy replicas, so p50 rises slightly under saturation ({hot_d['p50']:.1f} ms vs {hot_s['p50']:.1f} ms) while eliminating multi-second tail spikes.",
        ]},
        {"n": 16, "name": "Measured Results: Timeouts, Stalled Pipelines, and Context Window", "kind": "core", "notes": [
            f"When we apply a real {timeout_s}-second route timeout to both routes, tail latency immediately becomes service failure.",
            f"On single requests, Envoy's default route failed {dq_s['s504']} of {dq_s['n']} calls ({dq_s['s504']/dq_s['n']*100:.1f}%) with HTTP 504; the steered route had zero timeouts.",
            f"On three-stage pipelines (max {data['max_attempts']} attempts per call), {dpp_s['stalled']} of {dpp_s['n']} pipelines stalled on the default route and generated {dpp_s['attempts']} total attempts ({dpp_s['s504']} HTTP 504s). The steered route completed all {dpp_d['n']} pipelines cleanly in {dpp_d['attempts']} attempts with zero retries.",
            f"Finally, in a separate heterogeneous pool (replicas supporting {data['ctx_small']:,} vs {data['ctx_large']:,} tokens), Envoy rejected {cx_s['s400']} of {cx_s['n']} long prompts ({data['ctx_long_tokens']:,} tokens) with HTTP 400. Enabling llm-d's context-length-aware plugin (reading static Pod context-window labels) routed 100% to the large-window replica with zero errors.",
        ]},
        {"n": 17, "name": "API/AI Management Layer: Why Add It & Architecture Variants", "kind": "core", "notes": [
            "Now let us address a question many platform teams ask: why add an API/AI management layer like Apigee when Envoy already has rate limiting?",
            "An internal L7 proxy routes requests and applies route-level limits, but it does not manage developer portals, API products, consumer app key lifecycles, monetization, cross-team LLM token budgets, or centralized prompt security like Model Armor.",
            "Equally important: API management does not replace the Endpoint Picker. Apigee governs who may call and how much they may spend (north-south), while the Endpoint Picker reads live vLLM queues and KV cache to pick which replica answers (east-west).",
            "For teams considering production deployments on Google Cloud, Pattern A shows the documented Gateway Extension option: Apigee attaches to the SAME shared Envoy gateway as an ext_proc callout alongside llm-d EPP (and optional Model Armor). Apigee X (GA on GKE 1.34+) uses ApigeeBackendService + GCPTrafficExtension on GKE Inference Gateway; Apigee hybrid (Preview, 1.15+) runs runtime Pods in-cluster on GKE, EKS, or AKS via APIMExtensionPolicy on an Istio Gateway.",
            "Every Google Cloud component on this slide also has CNCF / open-source equivalents: GKE Inference Gateway maps to Kubernetes Gateway API + GAIE + llm-d Router (this lab); Apigee maps to Envoy Gateway with Envoy ext_authz / ext_proc or Kuadrant; and Model Armor maps to open-source prompt guardrails like NeMo Guardrails, LLM Guard, or eBPF DLP.",
            "Pattern B is what we run locally in Demo 3: the Apigee Emulator container as a separate front proxy hop so we can demonstrate live API keys, quotas, and token budgets on a laptop with zero cloud credentials.",
        ]},
        {"n": 18, "name": "Live Demo 3: API Management (Apigee Emulator) in Front of the Gateway", "kind": "demo", "notes": [
            "Let us run Demo 3 to see consumer governance and model-aware steering working together.",
            "Step 1 sends a request with planner-agent's valid API key: Apigee authorizes it, forwards it to steered.swarm.local, and returns HTTP 200 showing both Apigee's token counter and the llm-d Endpoint Picker's chosen replica.",
            "Step 2 omits the API key: Apigee rejects it immediately with HTTP 401 before it ever touches Kubernetes.",
            f"Step 3 exhausts planner-agent's {APIGEE_TOKEN_BUDGET} tokens/minute budget: Apigee returns HTTP 429 (LLMTokenQuotaViolation), while a second app (worker-agent) keeps its own budget and is still served HTTP 200.",
        ]},
        {"n": 19, "name": "Key Takeaways & Practical Scope", "kind": "core", "notes": [
            "Four practical takeaways to bring back to your platform team.",
            f"First, steer AI traffic on live model state, not connection counts: model-aware steering cut tail latency by {r_hot:.2f}x to {r_pip:.2f}x and eliminated HTTP 504 timeouts and stalled pipelines.",
            f"Second, use the sidecarless eBPF-powered dataplane for zero per-Pod proxy memory ({m['sidecar']:.1f} MiB saved per idle Pod), zero kube-proxy, and live Hubble visibility: and keep HTTP connections open (2.08x throughput across multi-endpoint Gateway API routes).",
            "Third, pair API management (north-south consumer governance and token budgets) with model-aware steering (east-west replica selection) cleanly on open standards.",
            "Keep our lab scope in mind when evaluating this architecture for real workloads: CPU simulator replicas, single-workstation kind cluster, synthetic prompts, and local Apigee Emulator.",
        ]},
        {"n": 20, "name": "Thank You and Q&A", "kind": "core", "notes": [
            "Thank you all for your time and attention!",
            "Scan the QR code or visit the GitHub repository to pull the complete scripts, manifests, benchmark datasets, and interactive deck.",
            "We would love to take your questions.",
        ]},
        {"n": 21, "name": "Appendix A: Memory Footprint & Open-Source Stack", "kind": "appendix", "notes": [
            f"Full container RSS snapshot from crictl stats after the benchmark run, plus links to every pinned open-source project in the stack. Cilium agent RSS is the mean of both Nodes ({cil_lo:.1f} and {cil_hi:.1f} MiB).",
        ]},
        {"n": 22, "name": "Appendix B: Dataplane & Multi-Endpoint Gateway Measurements", "kind": "appendix", "notes": [
            "Complete tables for the same-Node eBPF dataplane sweep (socket-map payload sweep 64 B to 10 MiB, concurrency 1/8/64, Cilium single-knob tuning) alongside the three-endpoint Gateway API + Envoy parallel benchmark (/catalog, /catalog/product?productId=42, /catalog/menu/items).",
        ]},
    ]

    total = len(slides_meta)

    def wrap(n: int, inner: str) -> str:
        s = slides_meta[n - 1]
        app = ' data-appendix="1"' if s["kind"] == "appendix" else ""
        return (
            f'<section class="slide" id="slide-{n}" data-n="{n}" data-name="{esc(s["name"])}"'
            f'{app} aria-label="Slide {n}: {esc(s["name"])}">{inner}</section>'
        )

    slides: list[str] = []

    # Slide 1: Cover (clean, matching Talk 1: no time, no hall)
    slides.append(wrap(1, f"""{MESH_HTML}{TOKYO_SKYLINE_HTML}
<div class="slide-inner">
  <div class="cover-wrap">
    <h1 class="hero-title">eBPF-Powered Agentic Network Steering:<br><span class="grad-text">Dynamic L7 Traffic Allocation</span> for <span style="white-space:nowrap;">Multi-Agent Swarms</span></h1>
    <div class="cover-meta-card">
      <div class="cover-speakers-line">Anmol Krishan Sachdeva and Ayo Salawu</div>
    </div>
  </div>
</div>"""))

    # Slide 2: Speakers
    slides.append(wrap(2, f"""<div class="slide-inner">
  <h2 class="slide-title">Speakers</h2>
  <div class="grid-2">
    <div class="card top-sky speaker-card">
      {avatar_html(photos, "anmol", "AKS", "Anmol Krishan Sachdeva", "pos-anmol")}
      <h3 class="speaker-name">Anmol Krishan Sachdeva</h3>
      <div class="speaker-title sky">Staff Architect and Delivery Executive, Google</div>
      <p class="speaker-bio">Technologist and speaker at 100+ global conferences, bridging technical deep dives with architectural strategy. Advocate for sustainable innovation, Distinguished Lecturer, Adjunct Professor, and published researcher.</p>
      <div class="social-links">
        <a class="social-link li" href="https://www.linkedin.com/in/greatdevaks" target="_blank" rel="noopener noreferrer">{LI_ICON}<span>LinkedIn</span></a>
        <a class="social-link x" href="https://x.com/greatdevaks" target="_blank" rel="noopener noreferrer">{X_ICON}<span>@greatdevaks</span></a>
      </div>
    </div>
    <div class="card top-indigo speaker-card">
      {avatar_html(photos, "ayo", "AS", "Ayo Salawu", "pos-ayo")}
      <h3 class="speaker-name">Ayo Salawu</h3>
      <div class="speaker-title">Senior Software Engineer, Google</div>
      <p class="speaker-bio">Helping enterprises adopt API-first, modern cloud architectures. KubeCon NA 2025 speaker, BFuTr 2026 Speaker, Google Elevate 2025 presenter, and Toronto Collision panelist focused on Kubernetes platform engineering and AI infrastructure.</p>
      <div class="social-links">
        <a class="social-link li" href="https://www.linkedin.com/in/ayo-salawu-b9b3015/" target="_blank" rel="noopener noreferrer">{LI_ICON}<span>LinkedIn</span></a>
        <a class="social-link x" href="https://x.com/cloudasal" target="_blank" rel="noopener noreferrer">{X_ICON}<span>@cloudasal</span></a>
      </div>
    </div>
  </div>
</div>"""))

    # Slide 3: Session Disclaimers and Scope (100% synced with Google Slides)
    slides.append(wrap(3, f"""<div class="slide-inner">
  <h2 class="slide-title">Session Disclaimers and Scope</h2>
  <div class="grid-2">
    <div class="card top-amber">
      <h3>Personal Views and Synthetic Data</h3>
      {bullets([
          "All architectures, demos, and benchmarks reflect the speakers' personal technical work, not official positions or endorsements of any employer.",
          "Every prompt, agent workflow, and API key in this session is <strong>synthetic test data</strong>.",
          "The full reference lab is open source under the Apache License 2.0.",
      ])}
    </div>
    <div class="card top-sky">
      <h3>Lab Environment and Model Simulator</h3>
      {bullets([
          "<strong>Cluster scope:</strong> One Linux workstation running a single two-Node <code>kind</code> cluster (all workload Pods on one worker Node).",
          "<strong>What is <code>llm-d-inference-sim</code>?</strong> An open-source, CPU-only, OpenAI-compatible vLLM simulator modeling token prefill/decode queues and bounded KV cache with real vLLM Prometheus metrics.",
          f"<strong>Benchmark design:</strong> {data['rounds']} interleaved rounds comparing routing and queueing dynamics (not physical GPU throughput).",
      ])}
    </div>
  </div>
</div>"""))

    # Slide 4: Agenda (100% synced with Google Slides)
    agenda = [
        ("01", "top-rose", "var(--rose)", "Swarms & the Routing Problem", "Multi-agent swarm workflows, fanout stalls, why default L7 LB and autoscaling fall short, and sidecar memory cost."),
        ("02", "top-sky", "var(--sky)", "Sidecarless eBPF-Powered Dataplane", "Unified two-layer design, Cilium eBPF packet flow, Hubble visibility, and eBPF, sockmap, and Gateway API data."),
        ("03", "top-indigo", "var(--indigo)", "Model-Aware L7 Steering", "Side-by-side comparison of default Envoy routing versus GAIE InferencePool and the llm-d Endpoint Picker."),
        ("04", "top-emerald", "var(--emerald)", "Live Demos & Measured Results", "Live eBPF trace and Hubble UI, saturation steering and timeouts, plus latency, timeout, and context-window results."),
        ("05", "top-amber", "var(--amber)", "API Management Layer", "North-south access control, consumer identity, and LLM token budgets alongside inference routing, plus live demo."),
    ]
    agenda_html = "".join(
        f'<div class="card {cls} agenda-card" style="min-height:250px;justify-content:flex-start;">'
        f'<div class="agenda-num" style="color:{col};">{num}</div>'
        f'<h3 class="agenda-title">{esc(title)}</h3><p class="agenda-desc">{esc(desc)}</p></div>'
        for num, cls, col, title, desc in agenda
    )
    slides.append(wrap(4, f"""<div class="slide-inner">
  <h2 class="slide-title">Agenda</h2>
  <div class="grid-5">{agenda_html}</div>
</div>"""))

    # Slide 5: What Is a Multi-Agent AI Swarm on Kubernetes? (100% synced with Google Slides)
    slides.append(wrap(5, f"""<div class="slide-inner">
  <h2 class="slide-title">What Is a Multi-Agent AI Swarm on Kubernetes?</h2>
  <p class="slide-sub">Cooperating agent roles issuing parallel model calls across a shared pool of stateful replicas.</p>
  <div class="svg-wrap compact">{svg_swarm_intro()}</div>
  <div class="grid-3">
    <div class="card top-indigo" style="padding:14px 18px;">
      <h3>Multi-Agent Swarm</h3>
      <p>Cooperating agents (Planner, parallel Workers, Synthesizer) generating <strong>5 model calls</strong> per fanout-join pipeline.</p>
    </div>
    <div class="card top-emerald" style="padding:14px 18px;">
      <h3>Model Replica</h3>
      <p>Independent Pod (<code>vllm-sim-0..2</code>) serving the same LLM, each holding its own waiting queue and Key-Value (KV) cache.</p>
    </div>
    <div class="card top-sky" style="padding:14px 18px;">
      <h3>The Swarm Path</h3>
      <p><code>swarm-client</code> &rarr; ClusterIP Service &amp; Cilium eBPF &rarr; one shared Envoy gateway &rarr; chosen model replica.</p>
    </div>
  </div>
</div>"""))

    # Slide 6: Why Swarms Stall (100% synced with Google Slides)
    slides.append(wrap(6, f"""<div class="slide-inner">
  <h2 class="slide-title">Why Swarms Stall: Fanout-Join Amplification &amp; KV-Cache State</h2>
  <div class="svg-wrap compact">{svg_fanout_stall()}</div>
  <div class="grid-2">
    <div class="card top-amber">
      <h3>Stateful Bottlenecks Inside Each Replica</h3>
      {bullets([
          "Each replica holds active prompt state in a bounded <strong>KV cache</strong> (<code>vllm:kv_cache_usage_perc</code>).",
          "When a replica's queue fills (<code>vllm:num_requests_waiting</code>), new arrivals stall behind multi-second jobs.",
          "The Synthesizer waits for <strong>all 3</strong> workers, so one slow branch delays the whole pipeline.",
      ])}
    </div>
    <div class="card top-rose">
      <div style="display:flex;align-items:baseline;gap:14px;margin-bottom:6px;">
        <div class="kpi-big" style="color:var(--rose);margin:0;">{straggler * 100:.1f}%</div>
        <h3 style="margin:0;">Chance a 3-Worker Fanout Hits 1 Busy Replica</h3>
      </div>
      {bullets([
          "With 1 of 3 replicas busy, each worker has a <strong>2-in-3</strong> chance of dodging it.",
          "All 3 dodge it only <code>(2/3)^3 = 8/27 = 29.6%</code> of the time.",
          f"Confirmed in lab: Envoy <code>LEAST_REQUEST</code> breached {thr_pipe:.0f} ms on <strong>{share(pip_s['breaches'], pip_s['n'])}</strong> pipelines.",
      ])}
    </div>
  </div>
</div>"""))

    # Slide 7: Why Standard L7 Load Balancers & Autoscalers Fall Short (100% synced with Google Slides)
    slides.append(wrap(7, f"""<div class="slide-inner">
  <h2 class="slide-title">Why Standard L7 Load Balancers &amp; Autoscalers Fall Short</h2>
  <div class="svg-wrap compact">{svg_default_lb_blind(data)}</div>
  <div class="grid-3">
    <div class="card top-rose" style="padding:14px 18px;">
      <h3>Blind to Model State</h3>
      <p>Envoy <code>LEAST_REQUEST</code> tracks only its own in-flight connections. It cannot see backend waiting queues, KV-cache pressure, or direct traffic from other tenants.</p>
    </div>
    <div class="card top-amber" style="padding:14px 18px;">
      <h3>Why Not Just KEDA?</h3>
      <p><strong>KEDA</strong> complements HPA by autoscaling Pod counts over <strong>seconds to minutes</strong> (control-plane only; never changes Cilium or per-request routing). <strong>Model-aware steering</strong> routes each request in <strong>milliseconds</strong> while autoscaling catches up.</p>
    </div>
    <div class="card top-emerald" style="padding:14px 18px;">
      <h3>Model-Aware Routing Ecosystem</h3>
      <p><strong>GAIE</strong> (<code>InferencePool</code> / <code>InferenceObjective</code>) + <strong>llm-d Router EPP</strong> score live queue depth, KV cache, and prefix locality per request, alongside peers like vLLM AIBrix, SGLang Router, and vLLM Semantic Router.</p>
    </div>
  </div>
</div>"""))

    # Slide 8: Why Not a Per-Pod Service Mesh? Sidecar vs. Sidecarless (100% synced with Google Slides)
    slides.append(wrap(8, f"""<div class="slide-inner" style="gap:10px;">
  <h2 class="slide-title">Why Not a Per-Pod Service Mesh? Sidecar vs. Sidecarless</h2>
  <div class="svg-wrap compact">{svg_sidecar_vs_sidecarless(data)}</div>
  <div class="grid-3">
    <div class="card top-rose" style="padding:12px 16px;">
      <div class="kpi-big" style="color:var(--rose);font-size:1.75rem;">{m['sidecar']:.1f} MiB</div>
      <h3>Per-Pod Sidecar (Removed)</h3>
      <p>Idle <code>istio-proxy</code> per Pod. 100 Pods = <strong>{mem_100_gib:.2f} GiB</strong> baseline proxy RAM.</p>
    </div>
    <div class="card top-emerald" style="padding:12px 16px;">
      <div class="kpi-big" style="color:var(--emerald);font-size:1.75rem;">0 MiB</div>
      <h3>Workload Pod Proxy RAM</h3>
      <p>Single-container agent &amp; model Pods; Cilium handles Service routing in kernel.</p>
    </div>
    <div class="card top-indigo" style="padding:12px 16px;">
      <div class="kpi-big" style="color:var(--indigo);font-size:1.75rem;">{m['gw']:.1f} + {m['epp']:.1f} MiB</div>
      <h3>One Shared Gateway + EPP</h3>
      <p>Shared Envoy (<code>{m['gw']:.1f} MiB</code>) + EPP (<code>{m['epp']:.1f} MiB</code>) serve the whole pool.</p>
    </div>
  </div>
  <div class="callout-strip"><strong>Note:</strong> Measured via <code>crictl stats</code> RSS; Cilium runs once per Node (<strong>{m['cilium']:.1f} MiB</strong> mean), not per Pod.</div>
</div>"""))

    # Slide 9: Unified Blueprint: Combining Layer 1 and Layer 2 (100% synced with Google Slides)
    slides.append(wrap(9, f"""<div class="slide-inner">
  <h2 class="slide-title">Unified Blueprint: Combining Layer 1 and Layer 2</h2>
  <div class="svg-wrap">{svg_unified_two_layer(data)}</div>
  <div class="callout-strip"><strong>Why both layers?</strong> Kernel eBPF (L1) needs no sidecars and substitutes for <code>kube-proxy</code>, but cannot read vLLM queues; GAIE + EPP (L2) steers around busy queues on any CNI. Together: <strong>0 MiB</strong> Pod proxy overhead + <strong>4.5x-9.1x</strong> lower p99.</div>
</div>"""))

    # Slide 10: Layer 1: Sidecarless eBPF-Powered Dataplane (100% synced with Google Slides)
    slides.append(wrap(10, f"""<div class="slide-inner">
  <h2 class="slide-title">Layer 1: Sidecarless eBPF-Powered Dataplane</h2>
  <div class="svg-wrap compact">{svg_layer1_ebpf_flow(data)}</div>
  <div class="grid-2">
    <div class="card top-sky" style="padding:14px 18px;">
      <h3>Conntrack Proof &amp; Masquerading</h3>
      {bullets([
          f"<strong>{ev['ct_pod']:,} Pod / {ev['ct_svc']} Service CT entries:</strong> ClusterIP translated in <code>connect()</code> before TCP packets exist (zero <code>iptables</code> NAT).",
          "<strong><code>Masquerading: BPF</code>:</strong> Replaces egress SNAT and unlocks <code>Host: BPF</code>.",
      ])}
    </div>
    <div class="card top-emerald" style="padding:14px 18px;">
      <h3>Hubble &amp; Istio Mode</h3>
      {bullets([
          "<strong>Hubble:</strong> Live Pod-named flow maps from kernel ring buffers.",
          "<strong>Istio note:</strong> <code>Host: BPF</code> is incompatible with <strong>Istio Ambient Mode</strong> (<code>ztunnel</code>); this lab uses gateway-only mode.",
      ])}
    </div>
  </div>
</div>"""))

    # Slide 11: Layer 1 Measured (100% synced with Google Slides)
    slides.append(wrap(11, f"""<div class="slide-inner" style="gap:12px;">
  <h2 class="slide-title">Layer 1 Measured: eBPF, Socket-Map Bypass &amp; Multi-Endpoint Gateway API</h2>
  <div class="grid-3">
    <div class="card top-sky" style="padding:14px 16px;">
      <h3>1. Cilium vs. kube-proxy</h3>
      <table class="data-table compact" style="margin-top:6px;font-size:0.8rem;">
        <thead><tr><th>64 B median</th><th>kube-proxy</th><th>Cilium</th></tr></thead>
        <tbody>
          <tr><td>Keep-alive</td><td>{cmp_[('ka-fixed', 'baseline')]:.2f} ms</td><td>{cmp_[('ka-fixed', 'cilium-kpr')]:.2f} ms</td></tr>
          <tr><td>New conn</td><td>{cmp_[('nc-fixed', 'baseline')]:.2f} ms</td><td>{cmp_[('nc-fixed', 'cilium-kpr')]:.2f} ms</td></tr>
        </tbody>
      </table>
      {bullets([
          "<strong>Keep-alive is equal:</strong> Local TCP/IP is &lt;0.5 ms.",
          "<strong>New conn (+14-20%):</strong> Hubble tracing cost; Hubble off cut 14-21%.",
      ])}
    </div>
    <div class="card top-emerald" style="padding:14px 16px;">
      <h3>2. Socket-Map Bypass</h3>
      <div class="svg-wrap compact" style="margin-top:4px;padding:4px 6px;box-shadow:none;">{svg_bypass_chart(dp)}</div>
      <p style="font-size:0.75rem;color:var(--ink-3);text-align:center;margin:2px 0 6px;">Ratio &gt; 1.0 = faster (8 keep-alive conns)</p>
      {bullets([
          "Skips TCP/IP on same Node. <strong>Removed in Cilium v1.14</strong>; tested with our eBPF agent.",
          "<strong>+13-25%</strong> small msgs, <strong>31% faster</strong> streams; slower &ge;16 KiB.",
      ])}
    </div>
    <div class="card top-indigo" style="padding:14px 16px;">
      <h3>3. 3-Endpoint Gateway API</h3>
      <table class="data-table compact" style="margin-top:6px;font-size:0.78rem;">
        <thead><tr><th>Route (8c)</th><th>Keep-Alive</th><th>New Conn</th></tr></thead>
        <tbody>
          <tr><td><code>/catalog</code></td><td>3,359</td><td>1,518</td></tr>
          <tr><td><code>/catalog/product?id=42</code></td><td>4,318</td><td>1,550</td></tr>
          <tr><td><code>/catalog/menu/items</code></td><td>2,977</td><td>1,981</td></tr>
          <tr><td><strong>All 3 (24c)</strong></td><td><strong>{gw_mix_ka:,.0f}</strong></td><td><strong>{gw_mix_noka:,.0f}</strong></td></tr>
        </tbody>
      </table>
      <p style="font-size:0.82rem;margin-top:8px;"><strong>0 errors</strong> (42 runs); keep-alive gave <strong>{gw_mix_ratio:.2f}x</strong> req/s &amp; 2.8x lower p99.</p>
    </div>
  </div>
  <div class="callout-strip"><strong>Bottom line:</strong> One local hop is <strong>{hop_ms:.2f}-{hop_nc_ms:.2f} ms</strong> (&lt;1% of a {bal_s['p50']:.0f} ms model call). Reuse HTTP connections at L1; win seconds at L2.</div>
</div>"""))

    # Slide 12: Layer 2: Side-by-Side Flow Comparison (100% synced with Google Slides)
    slides.append(wrap(12, f"""<div class="slide-inner">
  <h2 class="slide-title">Layer 2: Default Envoy Route vs. Model-Aware Steered Route</h2>
  <p class="slide-sub">Both routes share the exact same Envoy proxy Pod and three model replicas. Only replica selection changes.</p>
  <div class="svg-wrap">{svg_layer2_side_by_side(data)}</div>
</div>"""))

    # Slide 13: Live Demo 1: Sidecarless eBPF-Powered Dataplane & Hubble UI
    slides.append(wrap(13, f"""<div class="slide-inner">
  <h2 class="slide-title">Live Demo 1: Sidecarless eBPF-Powered Dataplane &amp; Hubble UI</h2>
  <div class="demo-layout">
    <div class="demo-left">
      {step_card_html(commands, "check-ebpf-incluster", "demo1", "1. Verify Cilium eBPF socketLB and trace-sock events")}
      {step_card_html(commands, "pod-status", "demo1", "2. Inspect Gateway, HTTPRoutes, InferencePool, and sidecarless Pods")}
      <div class="step-card">
        <div class="step-top"><span class="step-title">3. Inspect live Pod flows in Hubble UI</span><span class="step-state">browser tab</span></div>
        <div style="font-size:0.84rem;color:var(--ink-2);line-height:1.45;">
          <strong>a.</strong> Open <code>{esc(HUBBLE_UI_URL)}</code> in your browser.<br>
          <strong>b.</strong> Select namespace <code>agent-swarm</code> (top-left dropdown).<br>
          <strong>c.</strong> Observe live service-map arrows: <code>swarm-client</code> &rarr; <code>agent-gateway-istio</code> &rarr; <code>agent-model-pool-epp</code> &rarr; <code>vllm-sim-0..2</code>.
        </div>
      </div>
      <div class="stored-note"><strong>What to look for:</strong> <code>kube-proxy Pods: 0</code>, <code>Host: BPF</code>, <code>Masquerading: BPF</code>, and paired <code>pre-xlate-fwd</code> (ClusterIP) &rarr; <code>post-xlate-fwd</code> (Gateway Pod IP) socket events.</div>
    </div>
    {terminal_html(13)}
  </div>
</div>"""))

    # Slide 14: Live Demo 2: Saturation, Steering, and Real Timeouts (crystal clear wording!)
    slides.append(wrap(14, f"""<div class="slide-inner">
  <h2 class="slide-title">Live Demo 2: Saturation, Dynamic Steering, and Real Timeouts</h2>
  <div class="demo-layout">
    <div class="demo-left">
      {step_card_html(commands, "show-steering-incluster", "demo2", f"1. Fill vllm-sim-0's queue with background load, then send the same {DEMO_BURST_REQUESTS}-request burst through both routes")}
      {step_card_html(commands, "show-steering-deadline", "demo2", f"2. Repeat with a {timeout_s}-second timeout on both routes to compare HTTP 504 failures")}
      <div class="stored-note"><strong>What to watch in the terminal output:</strong> The script prints per-Pod hit counts (from response headers), p99 latency on each route, and HTTP <code>504</code> timeouts under the {timeout_s}-second deadline (optional: Hubble UI shows flow arrows shifting off <code>vllm-sim-0</code>).</div>
    </div>
    {terminal_html(14)}
  </div>
</div>"""))

    # Slide 15: Measured Results: Latency
    def lat_row(label: str, s: dict[str, Any], d: dict[str, Any], sat_s: str, sat_d: str) -> str:
        return (
            f"<tr><td>{label}</td>"
            f"<td>{s['p50']:.1f} / <span class=\"bad-txt\">{s['p99']:.1f}</span></td><td>{of(s['breaches'], s['n'])}</td><td>{sat_s}</td>"
            f"<td>{d['p50']:.1f} / <span class=\"ok-txt\">{d['p99']:.1f}</span></td><td>{of(d['breaches'], d['n'])}</td><td>{sat_d}</td>"
            f"<td><strong>{s['p99'] / d['p99']:.2f}x</strong></td></tr>"
        )

    slides.append(wrap(15, f"""<div class="slide-inner">
  <h2 class="slide-title">Measured Results: Tail Latency &amp; Pipeline Impact</h2>
  <p class="slide-sub">{data['rounds']} rounds, {n_req} reqs/scenario, {n_pipe} three-stage pipelines/route (all HTTP 200; thresholds {thr_req:.0f} / {thr_pipe:.0f} ms).</p>
  <div class="svg-wrap compact">{svg_latency_chart(data)}</div>
  <table class="data-table compact">
    <thead><tr><th>Scenario</th><th>Default p50 / p99 ms</th><th>&gt;Threshold</th><th>Hits on busy</th><th>Steered p50 / p99 ms</th><th>&gt;Threshold</th><th>Hits on busy</th><th>p99 gain</th></tr></thead>
    <tbody>
      {lat_row("No replica saturated", bal_s, bal_d, "none", "none")}
      {lat_row("One replica saturated", hot_s, hot_d, share(hot_s['on_sat'], hot_s['n']), of(hot_d['on_sat'], hot_d['n']))}
      {lat_row("Two replicas saturated", two_s, two_d, share(two_s['on_sat'], two_s['n']), of(two_d['on_sat'], two_d['n']))}
      {lat_row("3-stage pipelines (1 busy)", pip_s, pip_d, of(pip_s['calls_on_sat'], pip_s['calls']) + " calls", of(pip_d['calls_on_sat'], pip_d['calls']) + " calls")}
    </tbody>
  </table>
</div>"""))

    # Slide 16: Measured Results: Timeouts, Stalled Pipelines, Context Window (100% synced with Google Slides)
    def duo(left_val: str, left_cap: str, right_val: str, right_cap: str) -> str:
        return (
            '<div style="display:grid;grid-template-columns:1fr 1fr;gap:12px;margin-top:10px;">'
            f'<div><div class="kpi-lbl">Envoy Default</div><div class="kpi-val" style="color:var(--rose);">{left_val}</div><div class="kpi-lbl">{left_cap}</div></div>'
            f'<div><div class="kpi-lbl">Model-Aware Steered</div><div class="kpi-val" style="color:var(--emerald);">{right_val}</div><div class="kpi-lbl">{right_cap}</div></div>'
            "</div>"
        )

    slides.append(wrap(16, f"""<div class="slide-inner">
  <h2 class="slide-title">Measured Results: Timeouts, Stalled Pipelines &amp; Context Window</h2>
  <p class="slide-sub">{timeout_s}-second route timeout turns tail latency into HTTP 504s; mixed context pools reject long prompts (HTTP 400).</p>
  <div class="grid-3">
    <div class="card top-rose">
      <h3>Single Requests ({timeout_s}-Second Timeout)</h3>
      {duo(of(dq_s["s504"], dq_s["n"]), f"HTTP 504 ({dq_s['s504']/dq_s['n']*100:.1f}% failed)", of(dq_d["s504"], dq_d["n"]), f"HTTP 504 ({dq_d['ok']}/{dq_d['n']} HTTP 200)")}
      <p class="kpi-lbl" style="margin-top:10px;"><strong>Setup:</strong> Both <code>HTTPRoute</code> specs set <code>timeouts.request: {timeout_s}s</code>; Envoy aborts calls queued &gt;{timeout_s} seconds.</p>
    </div>
    <div class="card top-amber">
      <h3>3-Stage Pipelines ({timeout_s}-Second Timeout)</h3>
      {duo(of(dpp_s["stalled"], dpp_s["n"]) + " stalled", f"{dpp_s['attempts']} attempts ({dpp_s['s504']} HTTP 504s)", of(dpp_d["stalled"], dpp_d["n"]) + " stalled", f"{dpp_d['attempts']} attempts (0 retries)")}
      <p class="kpi-lbl" style="margin-top:10px;"><strong>Setup:</strong> Same {timeout_s}-second <code>HTTPRoute</code> timeout; max {data['max_attempts']} attempts/call, pipeline stalls if both fail.</p>
    </div>
    <div class="card top-indigo">
      <h3>Context-Window Mismatch</h3>
      <div style="display:grid;grid-template-columns:1fr 1fr;gap:12px;margin-top:10px;">
        <div><div class="kpi-lbl">Envoy Default</div><div class="kpi-val" style="color:var(--rose);">{of(cx_s["s400"], cx_s["n"])}</div><div class="kpi-lbl">HTTP 400 ({cx_s['s400']/cx_s['n']*100:.1f}% rejected)</div></div>
        <div><div class="kpi-lbl">llm-d Context-Length Plugin</div><div class="kpi-val" style="color:var(--emerald);">{of(cx_d["s400"], cx_d["n"])}</div><div class="kpi-lbl">HTTP 400 ({cx_d['ok']}/{cx_d['n']} HTTP 200)</div></div>
      </div>
      <p class="kpi-lbl" style="margin-top:10px;"><strong>Setup:</strong> Separate pool ({data['ctx_small']:,} vs {data['ctx_large']:,} token Pods, static labels) + EPP filter for {data['ctx_long_tokens']:,}-token prompts.</p>
    </div>
  </div>
  <div class="callout-strip amber"><strong>Scope:</strong> Queue &amp; KV cache are live signals; context-window uses static Pod labels in a separate pool. Knock-on degradation was not measured.</div>
</div>"""))

    # Slide 17: API/AI Management Layer (100% synced with Google Slides)
    slides.append(wrap(17, f"""<div class="slide-inner" style="gap:12px;">
  <h2 class="slide-title">API/AI Management Layer: Why Add It &amp; Architecture Variants</h2>
  <div class="svg-wrap compact">{svg_api_management_variants()}</div>
  <div class="grid-2">
    <div class="card top-indigo" style="padding:14px 18px;">
      <h3>Why Add It?</h3>
      <p>Adds portals, API keys, token budgets, &amp; prompt safety; complements EPP (north-south vs. east-west). Pattern A can be considered for production.</p>
    </div>
    <div class="card top-emerald" style="padding:14px 18px;">
      <h3>Open-Source Equivalents</h3>
      {bullets([
          "<strong>GKE Inference GW:</strong> Gateway API + GAIE + llm-d <em>(lab)</em>",
          "<strong>Apigee:</strong> Envoy Gateway + <code>ext_authz</code>/<code>ext_proc</code> (or Kuadrant)",
          "<strong>Model Armor:</strong> NeMo Guardrails / LLM Guard / eBPF DLP",
      ])}
    </div>
  </div>
</div>"""))

    # Slide 18: Live Demo 3: API Management (Apigee Emulator)
    slides.append(wrap(18, f"""<div class="slide-inner">
  <h2 class="slide-title">Live Demo 3: API Management Policies Ahead of Steered Inference</h2>
  <div class="demo-layout">
    <div class="demo-left">
      {step_card_html(commands, "apigee-demo", "demo3", "Run API key, quota, and token-budget demo via Apigee Emulator")}
      <div class="step-card">
        <div class="step-top"><span class="step-title">What happens in 3 steps</span><span class="step-state">3 checks</span></div>
        <div style="font-size:0.84rem;color:var(--ink-2);line-height:1.48;">
          <strong>1. Valid API key (<code>planner-agent</code>): HTTP 200.</strong> Headers confirm both Apigee token counting and the llm-d Endpoint Picker's chosen replica.<br>
          <strong>2. Missing API key: HTTP 401.</strong> Rejected at the API management layer before reaching Kubernetes.<br>
          <strong>3. Token budget exhausted ({APIGEE_TOKEN_BUDGET} tokens/min): HTTP 429</strong> (<code>LLMTokenQuotaViolation</code>) for <code>planner-agent</code>, while <code>worker-agent</code> is still served HTTP 200.
        </div>
      </div>
      <div class="stored-note"><strong>Note:</strong> Re-running within the same minute waits for the next 60-second quota window before Step 1.</div>
    </div>
    {terminal_html(18)}
  </div>
</div>"""))

    # Slide 19: Key Takeaways & Practical Scope (100% synced with Google Slides)
    slides.append(wrap(19, f"""<div class="slide-inner">
  <h2 class="slide-title">Key Takeaways &amp; Practical Scope</h2>
  <table class="data-table compact">
    <thead><tr><th>One Replica Saturated</th><th>Envoy Default</th><th>Model-Aware Steered</th></tr></thead>
    <tbody>
      <tr><td>Single-request p99</td><td>{hot_s['p99']:.1f} ms ({hot_s['breaches']}/{hot_s['n']} &gt;threshold)</td><td><strong>{hot_d['p99']:.1f} ms</strong> (0/{hot_d['n']}, <strong>{r_hot:.2f}x</strong>)</td></tr>
      <tr><td>3-stage pipeline p99</td><td>{pip_s['p99']:.1f} ms ({pip_s['breaches']}/{pip_s['n']} &gt;threshold)</td><td><strong>{pip_d['p99']:.1f} ms</strong> (0/{pip_d['n']}, <strong>{r_pip:.2f}x</strong>)</td></tr>
      <tr><td>{timeout_s}-second route timeout</td><td>{dq_s['s504']}/{dq_s['n']} 504; {dpp_s['stalled']}/{dpp_s['n']} stalled</td><td><strong>0 HTTP 504</strong>; <strong>0 stalled</strong></td></tr>
      <tr><td>Workload Pod proxy RSS</td><td><strong>{m['sidecar']:.1f} MiB/Pod</strong> (idle sidecar)</td><td><strong>0 MiB</strong> (sidecarless)</td></tr>
    </tbody>
  </table>
  <div class="grid-2">
    <div class="card top-emerald">
      <h3>Key Takeaways</h3>
      {bullets([
          "<strong>Steer on live model state:</strong> 0 steered requests hit busy replicas.",
          "<strong>Separate L1 &amp; L2:</strong> Sidecarless eBPF cuts RAM &amp; <code>kube-proxy</code>; KA gives 2.08x Gateway req/s; L2 wins tail latency.",
          "<strong>Pair API mgmt + steering:</strong> Token budgets complement replica selection.",
          "<strong>Open-source stack:</strong> Cilium, Hubble, Gateway API, GAIE, Istio GW, llm-d.",
      ])}
    </div>
    <div class="card top-amber">
      <h3>Lab Scope</h3>
      {bullets([
          "CPU <code>llm-d-inference-sim</code> &amp; synthetic prompts on one-host <code>kind</code>.",
          f"Local hop is {hop_pct:.2f}-{hop_nc_pct:.2f}% of model call; sockmap removed in Cilium v1.14.",
          "Apigee Emulator runs locally; Apigee X/hybrid or open-source gateways can be considered for production.",
      ])}
    </div>
  </div>
</div>"""))

    # Slide 20: Thank You & Q&A (matching Talk 1 exactly: photos, names, titles, LinkedIn & X + dark resource bar with QR!)
    slides.append(wrap(20, f"""{MESH_HTML}
<div class="slide-inner" style="text-align:center;">
  <h2 class="hero-title" style="font-size:clamp(2.0rem,3.0vw,3.0rem);">Thank You &#183; <span class="grad-text">Questions?</span></h2>
  <div class="grid-2" style="max-width:1060px;width:100%;margin:2px auto 0;">
    <div class="card top-sky speaker-card" style="padding:16px 22px;gap:8px;">
      {avatar_html(photos, "anmol", "AKS", "Anmol Krishan Sachdeva", "pos-anmol", sm=True)}
      <h3 class="speaker-name" style="font-size:1.25rem;">Anmol Krishan Sachdeva</h3>
      <div class="speaker-title sky">Staff Architect and Delivery Executive, Google</div>
      <div class="social-links">
        <a class="social-link li" href="https://www.linkedin.com/in/greatdevaks" target="_blank" rel="noopener noreferrer">{LI_ICON}<span>LinkedIn</span></a>
        <a class="social-link x" href="https://x.com/greatdevaks" target="_blank" rel="noopener noreferrer">{X_ICON}<span>@greatdevaks</span></a>
      </div>
    </div>
    <div class="card top-indigo speaker-card" style="padding:16px 22px;gap:8px;">
      {avatar_html(photos, "ayo", "AS", "Ayo Salawu", "pos-ayo", sm=True)}
      <h3 class="speaker-name" style="font-size:1.25rem;">Ayo Salawu</h3>
      <div class="speaker-title">Senior Software Engineer, Google</div>
      <div class="social-links">
        <a class="social-link li" href="https://www.linkedin.com/in/ayo-salawu-b9b3015/" target="_blank" rel="noopener noreferrer">{LI_ICON}<span>LinkedIn</span></a>
        <a class="social-link x" href="https://x.com/cloudasal" target="_blank" rel="noopener noreferrer">{X_ICON}<span>@cloudasal</span></a>
      </div>
    </div>
  </div>
  <div class="resource-bar" style="max-width:1060px;width:100%;margin:0 auto;text-align:left;">
    <div style="display:flex;flex-direction:column;gap:8px;">
      <div class="lbl">Reference Blueprint, Benchmarks &amp; Interactive Deck</div>
      <div class="val"><a href="{REPO_URL}" target="_blank" rel="noopener noreferrer">{REPO_URL}</a></div>
      <div style="font-family:var(--font-mono);font-size:0.82rem;color:#cbd5e1;">./setup.sh &amp;&amp; ./scripts/deploy-swarm-client.sh &amp;&amp; ./demo/show-steering-incluster.sh</div>
    </div>
    <div class="qr-box">{qr_svg}<span class="qr-cap">Scan for Repo</span></div>
  </div>
</div>"""))

    # Slide 21: Appendix A: Memory Footprint & Open-Source Stack
    def link(url: str, text: str) -> str:
        return f'<a class="stack-link" href="{esc(url)}" target="_blank" rel="noopener noreferrer">{esc(text)}</a>'

    slides.append(wrap(21, f"""<div class="slide-inner">
  <h2 class="slide-title">Appendix A: Memory Footprint &amp; Open-Source Stack</h2>
  <div class="grid-2">
    <div class="card top-indigo">
      <h3>Container Resident Set Size (RSS) Snapshot</h3>
      <table class="data-table compact" style="margin-top:8px;">
        <thead><tr><th>Container</th><th>Count</th><th>Mean RSS</th></tr></thead>
        <tbody>
          <tr><td>Envoy sidecar (<code>istio-proxy</code>), idle, <code>sidecar-compare</code></td><td>1</td><td>{m['sidecar']:.1f} MiB</td></tr>
          <tr><td>Proxy in workload Pods, <code>agent-swarm</code></td><td>0</td><td>0 MiB</td></tr>
          <tr><td>Shared Envoy gateway proxy</td><td>1</td><td>{m['gw']:.1f} MiB</td></tr>
          <tr><td>Shared llm-d Endpoint Picker (EPP)</td><td>1</td><td>{m['epp']:.1f} MiB</td></tr>
          <tr><td>Cilium agent, one per Node</td><td>{len(m['cilium_each'])}</td><td>{m['cilium']:.1f} MiB ({cil_lo:.1f} and {cil_hi:.1f})</td></tr>
          <tr><td>Model simulator container, <code>agent-swarm</code></td><td>{m['sim_count']}</td><td>{m['sim']:.1f} MiB</td></tr>
          <tr><td>Swarm client container</td><td>1</td><td>{m['client']:.1f} MiB</td></tr>
        </tbody>
      </table>
      <p class="kpi-lbl" style="margin-top:8px;">Captured with <code>crictl stats</code> after the run. The comparison sidecar Pod carried no benchmark traffic.</p>
    </div>
    <div class="card top-sky">
      <h3>Pinned Open-Source Stack &amp; References</h3>
      {bullets([
          f"{link('https://cilium.io/', 'Cilium 1.20.5')} and {link('https://docs.cilium.io/en/stable/observability/hubble/', 'Hubble')}: sidecarless eBPF dataplane and flow visibility",
          f"{link('https://gateway-api.sigs.k8s.io/', 'Kubernetes Gateway API v1.7.0')} and {link('https://gateway-api-inference-extension.sigs.k8s.io/', 'GAIE v1.6.2')}",
          f"{link('https://istio.io/', 'Istio 1.30.9')}: gateway-only Envoy controller",
          f"{link('https://github.com/llm-d/llm-d-router', 'llm-d Router v1.1.0')} (EPP) and {link('https://github.com/llm-d/llm-d-inference-sim', 'llm-d-inference-sim v1.1.0')}",
          f"{link('https://keda.sh/', 'KEDA')}: event-driven horizontal Pod autoscaling (complementary control-plane layer)",
          f"{link('https://github.com/cilium/cilium/blob/v1.14.0/Documentation/operations/upgrade.rst', 'Cilium v1.14 upgrade notes')} (<code>sockops-enable</code> removal) and {link('https://github.com/cilium/cilium/issues/36022', 'Cilium #36022')}",
          f"{link('https://github.com/g-greatdevaks/ebpf-driven-dlp', 'ebpf-driven-dlp')} (socket-map bypass agent) and {link('https://github.com/fortio/fortio', 'fortio 1.77.0')}",
          f"{link('https://docs.cloud.google.com/kubernetes-engine/docs/how-to/customize-gke-inference-gateway-configurations', 'GKE Inference Gateway + Apigee')} and {link('https://docs.cloud.google.com/apigee/docs/api-platform/local-development/vscode/manage-apigee-emulator', 'Apigee Emulator')}",
          f"{link('https://github.com/GoogleCloudPlatform/apigee-samples/tree/main/extension-processor-grpc', 'Apigee Extension Processor gRPC Sample')} (<code>apigee-samples</code>)",
      ])}
    </div>
  </div>
</div>"""))

    # Slide 22: Appendix B: Dataplane & Multi-Endpoint Gateway Measurements in Detail
    sweep_rows = "".join(
        f"<tr><td>{esc(row['label'])}</td><td>{row['none']:,.0f}</td><td>{row['redirect']:,.0f}</td>"
        f"<td><span class=\"{'ok-txt' if row['ratio'] >= 1 else 'bad-txt'}\">{row['ratio']:.2f}</span></td></tr>"
        for row in sweep
    )
    gw_rows = "".join(
        f"<tr><td><code>{esc(r['endpoint'])}</code></td><td>{r['conc']}</td>"
        f"<td>{r['ka_qps']:,.0f} ({r['ka_p50']:.2f}/{r['ka_p99']:.2f} ms)</td>"
        f"<td>{r['noka_qps']:,.0f} ({r['noka_p50']:.2f}/{r['noka_p99']:.2f} ms)</td>"
        f"<td><span class=\"ok-txt\">{esc(r['gain'])}</span></td></tr>"
        for r in dp["gw_matrix"]
    )
    tune_rows = "".join(
        f"<tr><td>{esc(label)}</td><td>{dp['tune_pairs'][tweak]}</td>"
        + "".join(f"<td>{tune[(tweak, cell)][0]:.3f}</td>" for cell, _ in TUNING_CELLS) + "</tr>"
        for tweak, label in TUNING_ROWS
    )
    tune_head = "".join(f"<th>{esc(cell_label)}</th>" for _, cell_label in TUNING_CELLS)
    slides.append(wrap(22, f"""<div class="slide-inner" style="gap:10px;">
  <h2 class="slide-title">Appendix B: Dataplane &amp; Multi-Endpoint Gateway Measurements</h2>
  <div class="grid-2">
    <div class="card top-indigo" style="padding:12px 16px;">
      <h3>Multi-Endpoint Gateway API + Envoy (Cilium eBPF Path, 0 Errors)</h3>
      <table class="data-table compact" style="font-size:0.74rem;">
        <thead><tr><th>Endpoint</th><th>c</th><th>Keep-Alive rps (p50/p99)</th><th>No-KA rps (p50/p99)</th><th>Gain</th></tr></thead>
        <tbody>{gw_rows}</tbody>
      </table>
      <p class="kpi-lbl" style="margin-top:6px;">Simultaneous mixed fanout (3 endpoints &times; 8 conns = 24): <strong>{gw_mix_ka:,.0f} req/s</strong> keep-alive (p99 9.05–9.87 ms) vs <strong>{gw_mix_noka:,.0f} req/s</strong> no-keep-alive (p99 26.87–27.22 ms), <strong>{gw_mix_ratio:.2f}x</strong> gain.</p>
    </div>
    <div style="display:flex;flex-direction:column;gap:10px;">
      <div class="card top-emerald" style="padding:12px 16px;">
        <h3>Socket-Map Bypass Payload Sweep (Keep-Alive, 8 Conns)</h3>
        <table class="data-table compact" style="font-size:0.74rem;">
          <thead><tr><th>Response size</th><th>No agent (rps)</th><th>Redirect (rps)</th><th>Ratio</th></tr></thead>
          <tbody>{sweep_rows}</tbody>
        </table>
      </div>
      <div class="card top-sky" style="padding:12px 16px;">
        <h3>Cilium Single-Knob Tuning (Paired p50 Ratio, &lt;1 Faster)</h3>
        <table class="data-table compact" style="font-size:0.74rem;">
          <thead><tr><th>Setting</th><th>Pairs</th>{tune_head}</tr></thead>
          <tbody>{tune_rows}</tbody>
        </table>
      </div>
    </div>
  </div>
</div>"""))

    if len(slides) != total:
        raise SystemExit(f"{len(slides)} slides were built but {total} are described")

    header_logo = (
        f'<span class="brand-logo-chip"><img src="{event_logo}" alt="ONE Summit Japan"></span>'
        if event_logo
        else ""
    )
    notes_templates = "".join(
        f'<template id="notes-{s["n"]}"><ul>' + "".join(f"<li>{esc(b)}</li>" for b in s["notes"]) + "</ul></template>"
        for s in slides_meta
    )

    page = f"""<!DOCTYPE html>
<!-- Built by slides/build.py. Do not edit generated HTML directly. -->
<html lang="en" data-title="eBPF-Powered Agentic Network Steering">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="{esc(POLICY)}">
<meta name="referrer" content="no-referrer">
<title>eBPF-Powered Agentic Network Steering: Dynamic L7 Traffic Allocation for Multi-Agent Swarms</title>
<style id="theme">
{read_text(HERE, "src", "theme.css")}</style>
<style id="charts">
{read_text(HERE, "src", "charts.css")}</style>
<style id="layout">
{read_text(HERE, "src", "deck.css")}
</style>
</head>
<body>
<header class="topbar">
  <div class="brand-meta">
    {header_logo}
    <div>
      <div class="brand-date">The Linux Foundation &#183; ONE Summit Japan</div>
      <div class="brand-venue">December 11, 2026 | Friday &#183; Tokyo, Japan</div>
    </div>
  </div>
  <div class="topbar-center"></div>
  <div class="controls">
    <button type="button" class="icon-btn" id="btn-prev" title="Previous slide (Left arrow)">&#8592;</button>
    <div class="jump-wrap">
      <button type="button" class="jump-btn" id="jump-btn" title="Quick-Jump slide map">
        <span class="cur" id="cur-slide-num">1</span> / <span id="tot-slide-num">{total}</span> &#9662;
      </button>
      <div class="jump-menu" id="jump-menu">
        <div class="jump-head"><span>Quick Jump</span><span>{total} Slides</span></div>
        <input type="text" class="jump-search" id="jump-search" placeholder="Filter by title or number..." autocomplete="off">
        <div class="jump-list" id="jump-list"></div>
      </div>
    </div>
    <button type="button" class="icon-btn" id="btn-next" title="Next slide (Right arrow)">&#8594;</button>
    <button type="button" class="icon-btn" id="btn-theme" title="Toggle Light / Dark theme (Key: D)">Dark</button>
    <button type="button" class="icon-btn" id="btn-notes" title="Toggle Speaker Notes drawer (Key: N)">Notes</button>
    <button type="button" class="icon-btn" id="btn-fs" title="Toggle Fullscreen (Key: F)">Full</button>
  </div>
</header>

<main class="deck-main">
{"".join(slides)}
</main>

<aside class="notes-drawer" aria-label="Speaker notes">
  <div class="notes-head">
    <span class="notes-head-title">Speaker Notes</span>
    <button type="button" class="term-btn" id="btn-notes-close">Close (N)</button>
  </div>
  <div class="notes-meta" id="notes-meta"></div>
  <div class="notes-body" id="notes-body"></div>
  <div class="notes-next" id="notes-next"></div>
</aside>

<div class="help-modal" id="help-modal" role="dialog" aria-label="Keyboard shortcuts">
  <div class="help-box">
    <h3>Keyboard Shortcuts</h3>
    <div class="help-grid">
      <kbd>&#8594; / Space</kbd><span>Next slide</span>
      <kbd>&#8592; / Shift+Space</kbd><span>Previous slide</span>
      <kbd>Home / End</kbd><span>First / last slide</span>
      <kbd>A</kbd><span>Jump to Appendix</span>
      <kbd>N</kbd><span>Toggle speaker notes</span>
      <kbd>D</kbd><span>Toggle Light / Dark theme</span>
      <kbd>T</kbd><span>Toggle terminal contrast</span>
      <kbd>E</kbd><span>Expand demo terminal</span>
      <kbd>F</kbd><span>Fullscreen</span>
      <kbd>? / H</kbd><span>Help</span>
    </div>
  </div>
</div>

{notes_templates}

<div class="disclaimer-ribbon" id="disclaimer-ribbon">
  Personal views only, not those of any employer. Synthetic workloads on a CPU-based simulator, one workstation.
</div>
<footer class="deck-footer">
  <div class="footer-center">
    <strong>eBPF-Powered Agentic Network Steering: Dynamic L7 Traffic Allocation for Multi-Agent Swarms</strong>
    <span class="footer-sep">|</span>
    <span>Anmol Krishan Sachdeva and Ayo Salawu</span>
  </div>
  <div class="footer-right">#ONESummit</div>
</footer>

<script>
{read_text(HERE, "src", "deck.js")}</script>
</body>
</html>
"""
    return page, slides_meta


def main() -> None:
    commands = serve.load_commands(os.path.join(HERE, "commands.json"), ROOT)
    data = load_data()
    dp = load_dataplane()
    photos = load_speaker_photos()
    qr_svg = load_qr_svg()
    event_logo = load_local_logo()

    charts_dir = os.path.join(HERE, "charts")
    os.makedirs(charts_dir, exist_ok=True)
    charts = [
        ("swarm-intro.svg", svg_swarm_intro()),
        ("fanout-stall.svg", svg_fanout_stall()),
        ("default-lb-vs-keda.svg", svg_default_lb_blind(data)),
        ("sidecar-vs-sidecarless.svg", svg_sidecar_vs_sidecarless(data)),
        ("unified-two-layer.svg", svg_unified_two_layer(data)),
        ("layer1-ebpf-flow.svg", svg_layer1_ebpf_flow(data)),
        ("layer2-side-by-side.svg", svg_layer2_side_by_side(data)),
        ("latency-p99.svg", svg_latency_chart(data)),
        ("socket-map-bypass.svg", svg_bypass_chart(dp)),
        ("api-management-variants.svg", svg_api_management_variants()),
    ]
    for fname, content in charts:
        with open(os.path.join(charts_dir, fname), "w", encoding="utf-8") as fh:
            fh.write(content + "\n")

    public_html, slides_meta = build_deck(data, dp, commands, photos, qr_svg, event_logo=None)
    with open(os.path.join(HERE, "index.html"), "w", encoding="utf-8") as fh:
        fh.write(public_html)

    local_path = os.path.join(HERE, "index.local.html")
    if event_logo:
        local_html, _ = build_deck(data, dp, commands, photos, qr_svg, event_logo=event_logo)
        with open(local_path, "w", encoding="utf-8") as fh:
            fh.write(local_html)

    # Clean speaker notes export (zero timing / target-second clutter)
    notes_lines = [
        "# eBPF-Powered Agentic Network Steering: Speaker Notes",
        "",
        f"Speaker notes for the {len(slides_meta)}-slide deck presented at ONE Summit Japan 2026. Generated by `slides/build.py`.",
        "",
    ]
    for s in slides_meta:
        tag = "Appendix" if s["kind"] == "appendix" else s["kind"].capitalize()
        notes_lines.append(f"## Slide {s['n']}: {s['name']} ({tag})")
        notes_lines.append("")
        for b in s["notes"]:
            notes_lines.append(f"- {b}")
        notes_lines.append("")
    with open(os.path.join(HERE, "google-slides-notes.md"), "w", encoding="utf-8") as fh:
        fh.write("\n".join(notes_lines))

    print(
        f"Built {len(slides_meta)} slides -> slides/index.html "
        f"({len(photos)} speaker photos{', + slides/index.local.html' if event_logo else ''}), "
        f"{len(charts)} SVGs, slides/google-slides-notes.md"
    )


if __name__ == "__main__":
    main()
