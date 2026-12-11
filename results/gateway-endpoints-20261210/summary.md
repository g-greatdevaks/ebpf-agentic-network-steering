# Gateway API + Envoy Multi-Endpoint Benchmark Summary

Path: `catalog-bench-client` Pod -> ClusterIP `agent-gateway-istio` (Cilium eBPF `socketLB` + `Host: BPF`) -> shared Envoy Gateway (`HTTPRoute` path routing) -> three distinct backend Pods (`catalog-root`, `catalog-product`, `catalog-menu`).

## 1. Per-Endpoint Matrix (Keep-Alive vs. No Keep-Alive, Concurrency 1 / 8 / 64)

Values are the median across repetitions (max-rate closed loop, `fortio load -qps 0`).

| Endpoint | Concurrency | Keep-Alive req/s | Keep-Alive p50 ms | Keep-Alive p99 ms | No-Keep-Alive req/s | No-Keep-Alive p50 ms | No-Keep-Alive p99 ms | Throughput Gain (KA / No-KA) | HTTP Non-200 |
| :--- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| `/catalog` | 1 | 729 | 1.32 | 2.66 | 426 | 2.30 | 4.19 | 1.71x | 0 |
| `/catalog` | 8 | 3,359 | 2.28 | 5.28 | 1,518 | 4.90 | 17.34 | 2.21x | 0 |
| `/catalog` | 64 | 3,794 | 15.98 | 29.58 | 1,931 | 30.80 | 105.39 | 1.96x | 0 |
| `/catalog/product?productId=42` | 1 | 758 | 1.27 | 2.49 | 435 | 2.27 | 3.95 | 1.74x | 0 |
| `/catalog/product?productId=42` | 8 | 4,318 | 1.78 | 4.24 | 1,550 | 4.79 | 16.53 | 2.78x | 0 |
| `/catalog/product?productId=42` | 64 | 5,297 | 12.67 | 24.74 | 2,655 | 26.22 | 57.26 | 2.00x | 0 |
| `/catalog/menu/items` | 1 | 874 | 1.14 | 2.29 | 489 | 2.06 | 4.17 | 1.79x | 0 |
| `/catalog/menu/items` | 8 | 2,977 | 3.17 | 5.86 | 1,981 | 4.06 | 12.06 | 1.50x | 0 |
| `/catalog/menu/items` | 64 | 4,326 | 15.72 | 24.93 | 2,480 | 26.58 | 60.50 | 1.74x | 0 |

## 2. Simultaneous Mixed Parallel Fanout (All 3 Endpoints at Once, 8 Conns Each = 24 Total)

| Mode | Endpoint | req/s | p50 ms | p99 ms | HTTP 200 | Non-200 |
| :--- | :--- | ---: | ---: | ---: | ---: | ---: |
| Keep-alive | `/catalog` | 1,704 | 4.82 | 9.87 | 8,523 | 0 |
| Keep-alive | `/catalog/product?productId=42` | 1,909 | 3.77 | 9.05 | 9,547 | 0 |
| Keep-alive | `/catalog/menu/items` | 1,893 | 3.77 | 9.42 | 9,468 | 0 |
| **Keep-alive combined** | **All 3 endpoints** | **5,505** | - | - | - | - |
| No keep-alive | `/catalog` | 879 | 8.58 | 26.87 | 4,398 | 0 |
| No keep-alive | `/catalog/product?productId=42` | 886 | 8.50 | 26.95 | 4,432 | 0 |
| No keep-alive | `/catalog/menu/items` | 880 | 8.47 | 27.22 | 4,413 | 0 |
| **No keep-alive combined** | **All 3 endpoints** | **2,645** | - | - | - | - |
