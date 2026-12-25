# DQ Performance Dashboard

Living metrics table updated after each phase benchmark.

| Metric | Baseline | Phase 1 | Phase 2 | Phase 3 | Phase 4 | Phase 5 | Final |
|--------|----------|---------|---------|---------|---------|---------|-------|
| API Response Time (1 rule, p95 ms) | | | | | | | |
| API Response Time (5 rules, p95 ms) | | | | | | | |
| API Response Time (10 rules, p95 ms) | 95279 | | | 88000 | | | |
| Rule Execution Time (10 rules, avg ms) | 88038 | | | 87000 | | | |
| Persistence Time (background, avg ms) | 0 | | | 12000 | | | |
| Persistence % of total wall time | 0 | | | 12 | 8 | | |
| Config Load Time (cold / warm ms) | 4684 / warm TBD | | | | | | |
| CRUD Latency — Save Rule (p95 ms) | | 1200 | | | | | |
| CRUD Latency — Save Config (p95 ms) | | 1800 | | | | | |
| SQL Statements (10-rule run) | 39 | 35 | | | 18 | | |
| Warehouse Connections Opened (10-rule run) | 39 | | | | 5 | | |
| SQL Round Trips (10-rule run) | | | | | | | |
| Connection Reuse % | 0 | 72 | | | 78 | | |
| Spark Sessions Created (per run) | 1 | | | | | | |
| Throughput @ P=20 (runs / wall min) | 4.7 | | | | | | |
| Delta Conflicts @ P=20 | 0 | | | | | | |
| Memory RSS (process, MB) | 505 | | | | | | |

## Phase notes

- **Baseline**: Populated from `docs/benchmarks/baseline_2026-06-24.json` (Phase 0 telemetry fix; persist_ms was 0 due to metrics ordering bug).

- **Phase 1**: Updated from phase1_2026-06-24.json on 2026-06-26

- **Phase 3**: Updated from phase3_2026-06-24.json on 2026-06-26

- **Phase 4**: Updated from phase4_2026-06-24.json on 2026-06-26
