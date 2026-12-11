#!/usr/bin/env python3
"""Render the report for a benchmark run whose swarm client ran inside the cluster.

Reads the CSV files and meta.json written by demo/bench-incluster.sh and writes:
  - a self-contained HTML report (no JavaScript, no external assets);
  - summary.md, the same tables in Markdown;
  - summary.json, the same numbers for scripts.

Every number is computed from the CSV files in the input directory. Latency
percentiles cover HTTP 200 responses only; failed requests are counted separately.
Uses only the Python standard library.
"""

from __future__ import annotations

import argparse
import collections
import csv
import html
import json
import os
from typing import Any

REPLICAS = ["vllm-sim-0", "vllm-sim-1", "vllm-sim-2"]
MODES = [("static", "Envoy default (LEAST_REQUEST)"), ("dynamic", "Steered (InferencePool + EPP)")]
SCENARIOS = [
    ("balanced_fanout", "Balanced fanout", "No replica saturated; 24 requests, concurrency 6, per route and round."),
    ("hot_replica_queue", "One saturated replica", "vllm-sim-0 holds 8 long-context requests (4 running, 4 queued); 24 requests, concurrency 6."),
    ("kv_cache_saturation", "Two saturated replicas", "vllm-sim-0 holds 8 and vllm-sim-1 holds 7 long-context requests; 24 requests, concurrency 6."),
]


def load_csv(path: str) -> list[dict[str, str]]:
    if not os.path.exists(path):
        return []
    with open(path, encoding="utf-8", newline="") as fh:
        return list(csv.DictReader(fh))


def pct(vals: list[float], p: float) -> float:
    """Linear-interpolated percentile (same definition as demo/bench/bench_steering.py)."""
    if not vals:
        return 0.0
    s = sorted(vals)
    k = (len(s) - 1) * (p / 100.0)
    f = int(k)
    c = min(f + 1, len(s) - 1)
    return s[f] if f == c else s[f] + (s[c] - s[f]) * (k - f)


def status_key(row: dict[str, str]) -> str:
    status = int(row["status"])
    return str(status) if status else f"client error ({row.get('error', '')})"


def status_text(counts: dict[str, int]) -> str:
    return ", ".join(f"{k}: {v}" for k, v in sorted(counts.items())) or "-"


def ms(value: float, have: bool = True) -> str:
    return f"{value:.1f}" if have else "-"


def share(part: int, total: int) -> str:
    return f"{part}/{total} ({100.0 * part / total:.1f}%)" if total else "-"


def build(in_dir: str) -> dict[str, Any]:
    with open(os.path.join(in_dir, "meta.json"), encoding="utf-8") as fh:
        meta = json.load(fh)
    req_rows = load_csv(os.path.join(in_dir, "requests.csv"))
    dist_rows = load_csv(os.path.join(in_dir, "distribution.csv"))
    pipe_rows = load_csv(os.path.join(in_dir, "pipelines.csv"))
    mem_rows = load_csv(os.path.join(in_dir, "memory.csv"))
    dl_req_rows = load_csv(os.path.join(in_dir, "deadline_requests.csv"))
    dl_pipe_rows = load_csv(os.path.join(in_dir, "deadline_pipelines.csv"))
    dl_attempt_rows = load_csv(os.path.join(in_dir, "deadline_pipeline_attempts.csv"))
    ctx_rows = load_csv(os.path.join(in_dir, "context_window_requests.csv"))

    # Replica hits and saturation flags per (scenario, mode).
    hits: dict[tuple[str, str, str], int] = collections.defaultdict(int)
    saturated: dict[tuple[str, str], bool] = {}
    for d in dist_rows:
        hits[(d["scenario"], d["mode"], d["pod"])] += int(d["swarm_hits"])
        saturated[(d["scenario"], d["pod"])] = d["saturated"] == "1"

    def hit_summary(scenario: str, mode: str) -> dict[str, Any]:
        per_pod = {p: hits[(scenario, mode, p)] for p in REPLICAS}
        total = sum(per_pod.values())
        on_sat = sum(v for p, v in per_pod.items() if saturated.get((scenario, p)))
        return {"per_pod": per_pod, "total": total, "on_saturated": on_sat}

    def request_summary(rows: list[dict[str, str]]) -> dict[str, Any]:
        ok = [float(r["latency_ms"]) for r in rows if int(r["status"]) == 200]
        counts: dict[str, int] = collections.Counter(status_key(r) for r in rows)
        return {
            "requests": len(rows),
            "status": dict(counts),
            "ok": len(ok),
            "p50": pct(ok, 50),
            "p90": pct(ok, 90),
            "p99": pct(ok, 99),
            "max": max(ok) if ok else 0.0,
            "breaches": sum(int(r["sla_breach"]) for r in rows) if rows and "sla_breach" in rows[0] else 0,
        }

    out: dict[str, Any] = {"meta": meta, "scenarios": [], "per_round": []}

    for key, title, desc in SCENARIOS:
        for mode, mode_label in MODES:
            rows = [r for r in req_rows if r["scenario"] == key and r["mode"] == mode]
            entry = request_summary(rows)
            entry.update({"scenario": key, "title": title, "desc": desc, "mode": mode, "mode_label": mode_label})
            entry["hits"] = hit_summary(key, mode)
            out["scenarios"].append(entry)

    # Per-round view of the one-saturated-replica scenario (run-to-run spread inside this run).
    rounds = sorted({int(r["round"]) for r in req_rows})
    for rnd in rounds:
        for mode, mode_label in MODES:
            rows = [
                r
                for r in req_rows
                if r["scenario"] == "hot_replica_queue" and r["mode"] == mode and int(r["round"]) == rnd
            ]
            entry = request_summary(rows)
            entry.update({"round": rnd, "mode": mode, "mode_label": mode_label})
            on_sat = sum(
                int(d["swarm_hits"])
                for d in dist_rows
                if d["scenario"] == "hot_replica_queue" and d["mode"] == mode and int(d["round"]) == rnd and d["saturated"] == "1"
            )
            entry["on_saturated"] = on_sat
            out["per_round"].append(entry)

    # Three-stage pipelines on the default routes.
    out["pipelines"] = []
    for mode, mode_label in MODES:
        rows = [p for p in pipe_rows if p["mode"] == mode]
        ok = [float(p["total_ms"]) for p in rows if p["all_ok"] == "1"]
        out["pipelines"].append(
            {
                "mode": mode,
                "mode_label": mode_label,
                "pipelines": len(rows),
                "ok": len(ok),
                "p50": pct(ok, 50),
                "p90": pct(ok, 90),
                "p99": pct(ok, 99),
                "breaches": sum(int(p["sla_breach"]) for p in rows),
                "hits": hit_summary("agent_pipeline_chain", mode),
            }
        )

    # Deadline scenarios.
    out["deadline_fanout"] = []
    out["deadline_pipelines"] = []
    for mode, mode_label in MODES:
        rows = [r for r in dl_req_rows if r["mode"] == mode]
        if rows:
            entry = request_summary(rows)
            entry.update({"mode": mode, "mode_label": mode_label})
            served = collections.Counter(r["served_pod"] for r in rows if int(r["status"]) == 200)
            entry["served_200"] = {p: served.get(p, 0) for p in REPLICAS}
            entry["non_200"] = len(rows) - entry["ok"]
            out["deadline_fanout"].append(entry)
        prow = [p for p in dl_pipe_rows if p["mode"] == mode]
        arow = [a for a in dl_attempt_rows if a["mode"] == mode]
        if prow:
            done = [float(p["total_ms"]) for p in prow if p["completed"] == "1"]
            stalled = collections.Counter(p["stalled_stage"] for p in prow if p["completed"] != "1")
            out["deadline_pipelines"].append(
                {
                    "mode": mode,
                    "mode_label": mode_label,
                    "pipelines": len(prow),
                    "completed": len(done),
                    "stalled": len(prow) - len(done),
                    "stalled_by_stage": dict(stalled),
                    "attempts": len(arow),
                    "retries": sum(1 for a in arow if int(a["attempt"]) > 1),
                    "status": dict(collections.Counter(status_key(a) for a in arow)),
                    "p50": pct(done, 50),
                    "p90": pct(done, 90),
                    "p99": pct(done, 99),
                }
            )

    # Context-window scenario (optional): status codes per route and prompt kind.
    out["context_window"] = []
    for mode, mode_label in MODES:
        for kind in ("long", "short"):
            rows = [r for r in ctx_rows if r["mode"] == mode and r["prompt_kind"] == kind]
            if not rows:
                continue
            served = collections.Counter(r["served_pod"] for r in rows if int(r["status"]) == 200)
            failed = [r for r in rows if int(r["status"]) != 200]
            out["context_window"].append(
                {
                    "mode": mode,
                    "mode_label": mode_label,
                    "prompt_kind": kind,
                    "requests": len(rows),
                    "status": dict(collections.Counter(status_key(r) for r in rows)),
                    "failed": len(failed),
                    "served_200": dict(served),
                    "example_error": failed[0].get("detail", "") if failed else "",
                }
            )

    # Memory snapshot (RSS, MiB).
    groups: dict[str, list[float]] = collections.defaultdict(list)
    for m in mem_rows:
        rss = float(m["rss_mib"])
        ns, pod, cont = m["namespace"], m["pod"], m["container"]
        if ns == "sidecar-compare" and cont == "istio-proxy":
            groups["Envoy sidecar container (istio-proxy), per Pod, sidecar-compare"].append(rss)
        elif ns == "sidecar-compare" and cont == "vllm-sim":
            groups["Model container next to the sidecar, sidecar-compare"].append(rss)
        elif ns == "agent-swarm" and pod.startswith("vllm-sim-"):
            groups["Model container, sidecarless, per Pod, agent-swarm"].append(rss)
        elif ns == "agent-swarm" and pod.startswith("swarm-client-"):
            groups["Swarm client container, sidecarless, agent-swarm"].append(rss)
        elif ns == "agent-swarm" and pod.startswith("agent-gateway-"):
            groups["Shared Envoy gateway proxy, one Pod"].append(rss)
        elif ns == "agent-swarm" and "epp" in pod:
            groups["Shared Endpoint Picker (EPP), one Pod"].append(rss)
        elif ns == "kube-system" and cont == "cilium-agent":
            groups["Cilium agent, one per Node"].append(rss)
    out["memory"] = [
        {"label": label, "containers": len(vals), "mean_rss_mib": sum(vals) / len(vals), "values": vals}
        for label, vals in groups.items()
    ]
    out["sidecars_in_swarm_namespace"] = sum(
        1 for m in mem_rows if m["namespace"] == "agent-swarm" and m["container"] == "istio-proxy" and not m["pod"].startswith("agent-gateway-")
    )
    return out


def table(headers: list[str], rows: list[list[str]], md: bool) -> str:
    if md:
        lines = ["| " + " | ".join(headers) + " |", "|" + "|".join("---" for _ in headers) + "|"]
        lines += ["| " + " | ".join(r) + " |" for r in rows]
        return "\n".join(lines)
    head = "".join(f"<th>{html.escape(h)}</th>" for h in headers)
    body = "".join("<tr>" + "".join(f"<td>{html.escape(c)}</td>" for c in r) + "</tr>" for r in rows)
    return f"<table><thead><tr>{head}</tr></thead><tbody>{body}</tbody></table>"


def render_sections(data: dict[str, Any], md: bool) -> list[tuple[str, str, str]]:
    """Return (heading, explanatory text, table) triples."""
    meta = data["meta"]
    thr = meta.get("sla_thresholds_ms", {})
    single = thr.get("single_request", 1500.0)
    pipe_thr = thr.get("three_stage_pipeline", 3000.0)
    sections: list[tuple[str, str, str]] = []

    rows = []
    for e in data["scenarios"]:
        h = e["hits"]
        rows.append(
            [
                e["title"],
                e["mode_label"],
                str(e["requests"]),
                status_text(e["status"]),
                ms(e["p50"], e["ok"] > 0),
                ms(e["p90"], e["ok"] > 0),
                ms(e["p99"], e["ok"] > 0),
                str(e["breaches"]),
                " / ".join(str(h["per_pod"][p]) for p in REPLICAS),
                share(h["on_saturated"], h["total"]) if any(e["scenario"] == s for s in ("hot_replica_queue", "kv_cache_saturation")) else "no replica saturated",
            ]
        )
    sections.append(
        (
            "1. Fanout bursts on the default routes (timeouts.request 120s)",
            f"All rounds pooled. Latency is measured in the swarm client Pod, in milliseconds, over HTTP 200 responses. "
            f"A threshold breach is a response slower than {single:.0f} ms or any non-200 response.",
            table(
                ["Scenario", "Route", "Requests", "HTTP status", "p50 ms", "p90 ms", "p99 ms", "Threshold breaches", "Served by sim-0 / sim-1 / sim-2", "Share on saturated replicas"],
                rows,
                md,
            ),
        )
    )

    rows = [
        [
            str(e["round"]),
            e["mode_label"],
            str(e["requests"]),
            status_text(e["status"]),
            ms(e["p50"], e["ok"] > 0),
            ms(e["p99"], e["ok"] > 0),
            str(e["breaches"]),
            str(e["on_saturated"]),
        ]
        for e in data["per_round"]
    ]
    sections.append(
        (
            "2. One saturated replica, round by round",
            "The same scenario split by round, to show the spread inside this run. Each cell covers 24 requests, so p99 is close to the slowest request of the round.",
            table(["Round", "Route", "Requests", "HTTP status", "p50 ms", "p99 ms", "Threshold breaches", "Requests served by the saturated replica"], rows, md),
        )
    )

    rows = []
    for e in data["pipelines"]:
        h = e["hits"]
        rows.append(
            [
                e["mode_label"],
                f"{e['ok']}/{e['pipelines']}",
                ms(e["p50"], e["ok"] > 0),
                ms(e["p90"], e["ok"] > 0),
                ms(e["p99"], e["ok"] > 0),
                str(e["breaches"]),
                share(h["on_saturated"], h["total"]),
            ]
        )
    sections.append(
        (
            "3. Three-stage agent pipelines on the default routes, one saturated replica",
            f"Planner, then three parallel workers, then a synthesizer (five requests per pipeline). vllm-sim-0 is saturated. "
            f"A threshold breach is a pipeline slower than {pipe_thr:.0f} ms or with any non-200 response.",
            table(["Route", "Pipelines with all calls HTTP 200", "p50 ms", "p90 ms", "p99 ms", "Threshold breaches", "Calls served by the saturated replica"], rows, md),
        )
    )

    dl = meta.get("deadline_scenarios", {})
    if data["deadline_fanout"]:
        rows = []
        for e in data["deadline_fanout"]:
            rows.append(
                [
                    e["mode_label"],
                    str(e["requests"]),
                    status_text(e["status"]),
                    f"{e['non_200']}/{e['requests']} ({100.0 * e['non_200'] / e['requests']:.1f}%)",
                    ms(e["p50"], e["ok"] > 0),
                    ms(e["p90"], e["ok"] > 0),
                    ms(e["p99"], e["ok"] > 0),
                    " / ".join(str(e["served_200"][p]) for p in REPLICAS),
                ]
            )
        sections.append(
            (
                f"4. Fanout bursts on the deadline routes (timeouts.request {dl.get('route_timeout', '?')} on both), one saturated replica",
                "Same burst as the one-saturated-replica scenario, sent to the deadline hostnames. Envoy answers HTTP 504 when the route timeout expires. "
                "A 504 response carries no replica name, so the last column counts HTTP 200 responses only. Latency percentiles also cover HTTP 200 responses only.",
                table(["Route", "Requests", "HTTP status", "Failed requests", "p50 ms", "p90 ms", "p99 ms", "HTTP 200 served by sim-0 / sim-1 / sim-2"], rows, md),
            )
        )
    if data["deadline_pipelines"]:
        rows = []
        for e in data["deadline_pipelines"]:
            stalled = ", ".join(f"{k}: {v}" for k, v in sorted(e["stalled_by_stage"].items())) or "-"
            rows.append(
                [
                    e["mode_label"],
                    str(e["pipelines"]),
                    str(e["completed"]),
                    str(e["stalled"]),
                    stalled,
                    str(e["attempts"]),
                    str(e["retries"]),
                    status_text(e["status"]),
                    ms(e["p50"], e["completed"] > 0),
                    ms(e["p99"], e["completed"] > 0),
                ]
            )
        sections.append(
            (
                f"5. Three-stage agent pipelines on the deadline routes (timeouts.request {dl.get('route_timeout', '?')}), one saturated replica",
                f"Each call is attempted at most {dl.get('pipeline_max_attempts_per_call', '?')} times. A pipeline stalls when a call still fails after its last attempt; later stages are then not started. "
                "A pipeline without failures makes five HTTP attempts. Latency covers completed pipelines.",
                table(
                    ["Route", "Pipelines", "Completed", "Stalled", "Stalled at stage", "HTTP attempts", "Of which retries", "HTTP status of attempts", "p50 ms (completed)", "p99 ms (completed)"],
                    rows,
                    md,
                ),
            )
        )

    if data.get("context_window"):
        rows = []
        example = ""
        for e in data["context_window"]:
            example = example or e["example_error"]
            rows.append(
                [
                    e["mode_label"],
                    e["prompt_kind"],
                    str(e["requests"]),
                    status_text(e["status"]),
                    f"{e['failed']}/{e['requests']} ({100.0 * e['failed'] / e['requests']:.1f}%)",
                    ", ".join(f"{k}: {v}" for k, v in sorted(e["served_200"].items())) or "-",
                ]
            )
        text = (
            "A second pool with two replicas of different context windows (--max-model-len 1024 and 8192). Long prompts fit only the 8192-token replica; "
            "short prompts fit both. The static route balances over a Kubernetes Service; the steered route uses a second Endpoint Picker with the "
            "context-length-aware plugin, which compares the request's estimated token count with the range each Pod declares in a label."
        )
        if example:
            text += f" Example body of a failed request: {example}"
        sections.append(
            (
                "Context-window scenario: prompts longer than one replica's context window",
                text,
                table(["Route", "Prompt", "Requests", "HTTP status", "Failed requests", "HTTP 200 served by"], rows, md),
            )
        )

    rows = [[m["label"], str(m["containers"]), f"{m['mean_rss_mib']:.1f}"] for m in data["memory"]]
    sections.append(
        (
            "6. Container memory (resident set size, MiB), one snapshot after the run",
            f"Read with crictl stats on the kind Nodes. Envoy sidecar containers in agent-swarm outside the gateway Pod: {data['sidecars_in_swarm_namespace']}. "
            "The sidecar Pod in sidecar-compare receives no benchmark traffic, so its figure is an idle value.",
            table(["Container group", "Containers", "Mean RSS MiB"], rows, md),
        )
    )
    # Number the sections in the order they appear (optional sections shift the rest).
    return [
        (f"{i}. {heading.split('. ', 1)[1] if heading[:1].isdigit() else heading}", text, tbl)
        for i, (heading, text, tbl) in enumerate(sections, 1)
    ]


def render_markdown(data: dict[str, Any], evidence: str) -> str:
    meta = data["meta"]
    client = meta.get("client", {})
    lines = [
        "# In-cluster benchmark summary",
        "",
        f"- Generated (UTC): {meta.get('generated_utc', '')}; rounds: {meta.get('rounds', '')}; cluster: `{meta.get('cluster_name', '')}`",
        f"- Swarm client: {client.get('location', '')} `{client.get('pod', '')}` on Node `{client.get('node', '')}`, gateway URL `{client.get('gateway_url', '')}`",
        f"- Versions: {json.dumps(meta.get('versions', {}))}",
        "",
    ]
    sections = render_sections(data, md=True)
    for heading, text, tbl in sections:
        lines += [f"## {heading}", "", text, "", tbl, ""]
    if evidence:
        lines += [f"## {len(sections) + 1}. eBPF path evidence", "", "See `ebpf-evidence.txt` in this directory.", ""]
    return "\n".join(lines)


CSS = """
body{font-family:system-ui,-apple-system,Segoe UI,Roboto,sans-serif;margin:0;background:#f6f7f9;color:#1b1f24;line-height:1.5}
main{max-width:1180px;margin:0 auto;padding:28px 24px 60px}
h1{font-size:1.6rem;margin:0 0 6px}h2{font-size:1.15rem;margin:34px 0 8px;border-bottom:2px solid #d5dae1;padding-bottom:4px}
p{margin:8px 0}.meta{color:#4a5560;font-size:.92rem}
table{border-collapse:collapse;width:100%;background:#fff;font-size:.86rem;margin:10px 0}
th,td{border:1px solid #d5dae1;padding:6px 8px;text-align:left;vertical-align:top}
th{background:#e9edf2}tbody tr:nth-child(even){background:#fafbfc}
code,pre{font-family:ui-monospace,SFMono-Regular,Menlo,monospace;font-size:.8rem}
pre{background:#11161c;color:#d7e0ea;padding:14px;overflow-x:auto;border-radius:6px;white-space:pre}
.note{background:#fff8e1;border-left:4px solid #e0a800;padding:10px 14px;margin:14px 0;font-size:.92rem}
"""


def render_html(data: dict[str, Any], evidence: str, notes: str) -> str:
    meta = data["meta"]
    client = meta.get("client", {})
    sim = meta.get("simulator_config", {})
    parts = [
        "<!DOCTYPE html><html lang=\"en\"><head><meta charset=\"utf-8\">",
        "<meta name=\"viewport\" content=\"width=device-width,initial-scale=1\">",
        "<meta http-equiv=\"Content-Security-Policy\" content=\"default-src 'none'; style-src 'unsafe-inline'\">",
        "<title>In-cluster swarm benchmark</title>",
        f"<style>{CSS}</style></head><body><main>",
        "<h1>Agentic network steering: benchmark with the swarm client inside the cluster</h1>",
        f"<p class=\"meta\">Generated (UTC) {html.escape(str(meta.get('generated_utc', '')))} &middot; {html.escape(str(meta.get('rounds', '')))} interleaved rounds &middot; "
        f"kind cluster <code>{html.escape(str(meta.get('cluster_name', '')))}</code> &middot; Linux {html.escape(str(meta.get('kernel_release', '')))} {html.escape(str(meta.get('machine', '')))}</p>",
        "<h2>What was measured</h2>",
        f"<p>The swarm driver ran in Pod <code>{html.escape(str(client.get('pod', '')))}</code> on Node <code>{html.escape(str(client.get('node', '')))}</code> and sent every request to "
        f"<code>{html.escape(str(client.get('gateway_url', '')))}</code>, the ClusterIP Service of the Envoy gateway proxy. Two routes share that gateway and the same three "
        "<code>llm-d-inference-sim</code> replicas: the Envoy default route (LEAST_REQUEST over a Kubernetes Service) and the steered route (InferencePool with the llm-d Endpoint Picker). "
        "Within each round both routes run back to back under the same background load, and the order alternates between rounds.</p>",
        f"<p class=\"meta\">Versions: {html.escape(json.dumps(meta.get('versions', {})))}<br>Simulator settings: {html.escape(json.dumps(sim))}</p>",
        "<div class=\"note\"><strong>Scope.</strong> This is a simulator on a two-Node kind cluster with synthetic prompts. The figures compare the two routes with each other on this machine; "
        "they are not capacity or production latency figures. No figure here measures the latency contribution of the eBPF layer.</div>",
    ]
    sections = render_sections(data, md=False)
    for heading, text, tbl in sections:
        parts += [f"<h2>{html.escape(heading)}</h2>", f"<p>{html.escape(text)}</p>", tbl]
    next_no = len(sections) + 1
    if evidence:
        parts += [
            f"<h2>{next_no}. eBPF path evidence for the swarm client's connections</h2>",
            "<p>Output of <code>./demo/check-ebpf-incluster.sh</code> on the same cluster, saved as <code>ebpf-evidence.txt</code> next to this report.</p>",
            f"<pre>{html.escape(evidence)}</pre>",
        ]
        next_no += 1
    if notes:
        parts += [f"<h2>{next_no}. Notes and limits</h2>", f"<pre>{html.escape(notes)}</pre>"]
    parts.append("</main></body></html>")
    return "\n".join(parts)


def main() -> None:
    parser = argparse.ArgumentParser(description="Render the in-cluster benchmark report.")
    parser.add_argument("--in", dest="in_dir", required=True)
    parser.add_argument("--out", dest="out_path", required=True)
    args = parser.parse_args()

    data = build(args.in_dir)

    def read_optional(name: str) -> str:
        path = os.path.join(args.in_dir, name)
        if not os.path.exists(path):
            return ""
        with open(path, encoding="utf-8") as fh:
            return fh.read()

    evidence = read_optional("ebpf-evidence.txt")
    notes = read_optional("NOTES.md")
    with open(args.out_path, "w", encoding="utf-8") as fh:
        fh.write(render_html(data, evidence, notes))
    with open(os.path.join(args.in_dir, "summary.md"), "w", encoding="utf-8") as fh:
        fh.write(render_markdown(data, evidence))
    with open(os.path.join(args.in_dir, "summary.json"), "w", encoding="utf-8") as fh:
        json.dump({k: v for k, v in data.items() if k != "meta"}, fh, indent=2)
    print(f"Wrote {args.out_path}, summary.md and summary.json")


if __name__ == "__main__":
    main()
