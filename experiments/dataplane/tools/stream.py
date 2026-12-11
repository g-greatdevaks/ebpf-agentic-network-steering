#!/usr/bin/env python3
"""Streamed-traffic test for the dataplane sweep (token-streaming style).

One established TCP connection. For every "stream" the client sends one request line
("<chunks> <interval_us>\\n") and the server answers with <chunks> small frames, each
written with its own sendall() call (one sendmsg() per frame, TCP_NODELAY on), like a
model server that flushes every token.

Frame: 6 ASCII digits frame length, 19 ASCII digits send time (nanoseconds since the
epoch, taken just before the send call), then padding of 'x'. Frame lengths cycle through
64..256 bytes. Client and server run on the same Node, so they share one clock and the
client can compute how long every frame took from "about to send" to "received".

Usage:
  stream.py server <port>
  stream.py client <host> <port> <streams> <chunks> <interval_us>   (prints JSON)

Python standard library only.
"""
import json
import socket
import sys
import threading
import time

HDR = 25


def frame_size(i):
    return 64 + (i * 37) % 193


def handle(conn):
    conn.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
    reader = conn.makefile("rb")
    pad = b"x" * 256
    try:
        while True:
            line = reader.readline()
            if not line:
                return
            chunks, interval_us = (int(v) for v in line.split())
            interval = interval_us / 1e6
            deadline = time.perf_counter()
            for i in range(chunks):
                n = frame_size(i)
                conn.sendall(b"%06d%019d" % (n, time.time_ns()) + pad[: n - HDR])
                if interval:
                    deadline += interval
                    wait = deadline - time.perf_counter()
                    if wait > 0:
                        time.sleep(wait)
    except (ConnectionError, ValueError):
        pass
    finally:
        conn.close()


def serve(port):
    srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    srv.bind(("0.0.0.0", port))
    srv.listen(64)
    while True:
        conn, _ = srv.accept()
        threading.Thread(target=handle, args=(conn,), daemon=True).start()


def pct(sorted_values, p):
    if not sorted_values:
        return None
    k = min(len(sorted_values) - 1, int(round(p / 100.0 * (len(sorted_values) - 1))))
    return sorted_values[k]


def client(host, port, streams, chunks, interval_us):
    sock = socket.create_connection((host, port))
    sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
    totals_ns, latencies_ns, recv_calls = [], [], []
    total_bytes = 0
    buf = bytearray()
    for _ in range(streams):
        start = time.time_ns()
        sock.sendall(b"%d %d\n" % (chunks, interval_us))
        got, calls, now = 0, 0, start
        while got < chunks:
            data = sock.recv(65536)
            if not data:
                raise SystemExit("connection closed by the server")
            now = time.time_ns()
            calls += 1
            buf += data
            while len(buf) >= HDR:
                n = int(buf[:6])
                if len(buf) < n:
                    break
                latencies_ns.append(now - int(buf[6:HDR]))
                total_bytes += n
                got += 1
                del buf[:n]
        totals_ns.append(now - start)
        recv_calls.append(calls)
    sock.close()
    totals_ns.sort()
    latencies_ns.sort()
    recv_calls.sort()
    median_total_ms = pct(totals_ns, 50) / 1e6
    print(json.dumps({
        "streams": streams,
        "chunks_per_stream": chunks,
        "interval_us": interval_us,
        "frames_total": len(latencies_ns),
        "bytes_total": total_bytes,
        "stream_total_ms_p50": median_total_ms,
        "stream_total_ms_min": totals_ns[0] / 1e6,
        "stream_total_ms_max": totals_ns[-1] / 1e6,
        "chunks_per_second_at_p50": chunks / (median_total_ms / 1e3),
        "recv_calls_per_stream_p50": pct(recv_calls, 50),
        "chunk_latency_us_p50": pct(latencies_ns, 50) / 1e3,
        "chunk_latency_us_p90": pct(latencies_ns, 90) / 1e3,
        "chunk_latency_us_p99": pct(latencies_ns, 99) / 1e3,
        "chunk_latency_us_max": latencies_ns[-1] / 1e3,
    }))


if __name__ == "__main__":
    if len(sys.argv) == 3 and sys.argv[1] == "server":
        serve(int(sys.argv[2]))
    elif len(sys.argv) == 7 and sys.argv[1] == "client":
        client(sys.argv[2], int(sys.argv[3]), int(sys.argv[4]), int(sys.argv[5]), int(sys.argv[6]))
    else:
        sys.exit(__doc__)
