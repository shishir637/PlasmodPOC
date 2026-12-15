# Plasmod POC: benchmark results

Paper: *Plasmod: An Agent-Native Database for Event-Derived Memory, State, and Evidence* (arXiv:2612.07772)
Run dates: 2026-12-11 (agent-native tests) and 2026-12-14 (retrieval tests) · Source: github.com/CodeSoul-co/Plasmod `main` (fc76a62)

## Setup

| Item | Value |
|---|---|
| Host | Windows laptop, Docker Desktop 29.9.3 (WSL2), 22 CPUs, 16 GB visible to Docker |
| Server image | `plasmod:lite`, built locally from `poc/Dockerfile.lite` (pure-Go server; no C++ Knowhere/FAISS or llama.cpp) |
| Why not the official image | `adamwerw/plasmod:v1.0` has no linux/amd64 build ("no matching manifest for linux/amd64") |
| Mode | Split ports 19530 (API) / 9091 (management), disk storage (Badger + file WAL), TF-IDF embedder (dim 256) |
| Default config | `PLASMOD_ACTIVE_ALGORITHM=memorybank`, `PLASMOD_CONSISTENCY_WORKERS=4` |
| Tuned config | `PLASMOD_ACTIVE_ALGORITHM=baseline`, `PLASMOD_CONSISTENCY_WORKERS=16` |
| Client | `poc/plasmod_bench.py` (stdlib Python, `python:3.12-slim` container on the same Docker network), scale `small` |
| Official quickstart | `pyplasmod` `EasyPlasmod.search(...)` ran OK (logs/pyplasmod_demo.txt) |

The agent-native tests (E1–E6) used `plasmod:lite`. The retrieval tests (R1–R2) used Plasmod's full build (their Dockerfile's builder stage, with the native C++ Knowhere/FAISS library), tagged `plasmod:bench`.

Not reproduced: the paper's baselines (System-A to System-E are anonymized). The paper's own retrieval driver (`scripts/benchmark_layer1.py`) is missing from the public repo, so R1–R2 use our own drivers against Plasmod's API and retrieval layer.

## E1 — Ingestion by object type (paper Fig. 7)

300 events per type, 8 concurrent writers (16 for tuned eventual). W2V = time from sending a write until `/v1/query` returns the derived memory, sampled on 30 extra writes.

| Type | Default, strict: QPS / p95 write ms / p95 W2V ms | Tuned, strict | Tuned, eventual | Paper (Plasmod) |
|---|---|---|---|---|
| observation | 12.4 / 1117 / 176 | 76.7 / 174 / 34 | **845** / 30 / 42 | 841 QPS |
| tool_result | 12.3 / 1148 / 186 | 61.6 / 226 / 54 | **909** / 25 / 85 | 518 QPS |
| memory | 13.0 / 1091 / 191 | 69.7 / 186 / 32 | **901** / 25 / 47 | 496 QPS |
| state | 14.5 / 952 / 148 | 165.5 / 60 / 11 | **795** / 32 / 30 | 339–640 QPS (state/artifact/relation) |
| artifact | 11.6 / 1325 / 206 | 55.6 / 214 / 37 | **797** / 31 / 50 | 〃 |
| relation | 8.6 / 1605 / 264 | 47.6 / 254 / 62 | **897** / 27 / 88 | 〃 |

Paper write p95 (shared types): 64–149 ms. Zero errors in all runs.

## E2 — Freshness under mixed writes (paper Table 2) — default config

Eventual-mode writes at the offered rate (8 writers); each successful write queues one query, which a single consumer runs.

| Offered rate (ev/s) | Achieved writes/s | Query QPS | Query p95 ms | W2V p95 ms | Paper: query p95 / W2V p95 ms |
|---|---|---|---|---|---|
| 10 | 10.4 | 9.99 | 178 | 436 | 13.0 / 17.9 |
| 100 | 100.8 | 0.09 | 29,113 (30 s timeouts) | 24,237 | 21.3 / 204 |
| 500 | 419.3 | 0.04 | 29,811 (30 s timeouts) | 27,116 | 24.1 / 246 |

Writes are accepted at the offered rate, but materialization/projection falls behind. Draining about 1,000 queued events took 202 s (about 5 events/s). While a backlog exists, queries block up to the 30 s consistency query timeout. Our test also sent every query as a strict read, which waits for all earlier writes to become visible; see E2b for the rerun.

## E3 — Visibility modes (paper Table 3) — default config, sequential

| Mode | Query QPS | Query p95 ms | Write p95 ms | W2V p50 / p95 ms | Paper: query p95 / W2V p95 ms |
|---|---|---|---|---|---|
| strict | 15.9 | 10.2 | 107.3 | 60 / 110 | 3.35 / 4.57 |
| bounded_staleness | 15.9 | 14.0 | 1.9 | 52 / 90 | 2.33 / 4.08 |
| eventual | 13.1 | 17.0 | 2.0 | 60 / 108 | 2.42 / 4.29 |

Same pattern as the paper: strict pays at write time, bounded/eventual acknowledge in about 2 ms. Absolute latencies are about 3–25× higher (the harness's query-QPS loop includes the W2V polling).

## E4 — Dynamic state maintenance (paper Table 4) — default config, strict

| Update type | Updates | Latest-state hit rate | Avg query ms | Paper (Plasmod) avg query ms |
|---|---|---|---|---|
| tool_result → state | 200 | 100 % (final accuracy 100 %) | 34.2 | 0.281 |
| state_update | 200 | 100 % | 37.0 | — |
| artifact update | 200 | 100 % | 1.7 | 0.510 |
| relation update (trace links parent) | 200 | 100 % | 2.8 | 0.451 |

This confirms the paper's 100 % state-accuracy claim. State latency here uses `GET /v1/states` (a scoped list scan); the paper's access path isn't specified, so the latencies aren't directly comparable. The ingest ack reported `edge_count=0`, yet traces did contain the parent link.

## E2b–E4b — Tuned rerun of 7.3–7.5, with visibility lag (`TUNED_7_3_TO_7_5.cmd`, `TUNED_7_3_RERUN.cmd`)

Settings: `PLASMOD_ACTIVE_ALGORITHM=baseline`, `PLASMOD_CONSISTENCY_WORKERS=16`, a fresh server per test.

Two changes to the harness (`poc/plasmod_bench.py`):
- **Queries now use the same visibility mode as the writes** (`access_consistency` on `/v1/query`). Earlier runs left it unset, so every query was a strict read, which in Plasmod waits until every earlier write is visible. `--read-consistency default` restores the old behaviour.
- **Visibility lag is measured on the server side.** Each write's ack carries its WAL `lsn`. A background thread polls `GET /v1/admin/consistency-mode` and reads `visible_watermark`, the highest LSN up to which every write is visible. A write's lag is the time from sending it until the watermark covers its LSN. Resolution is about 1–2 ms.

### E2b — Freshness (paper Table 2), eventual writes and reads

| Offered ev/s | Achieved writes/s | Query QPS | Query p50 / p95 ms | Visibility lag p50 / p95 ms | Paper: query p50 / p95, W2V p95, lag p95 ms |
|---|---|---|---|---|---|
| 10 | 10.4 | 9.99 | 1.87 / 8.52 | 18.8 / 36.4 | 1.39 / 13.00, 17.95, 19.19 |
| 100 | 100.8 | 99.90 | 1.44 / 5.08 | 3,143 / 15,405 | 1.68 / 21.29, 204.32, 215.97 |
| 500 | 331.6 | 215.28 | 1.86 / 11.64 | 24,175 / > 73,043 | 1.92 / 24.06, 246.16, 255.15 |

- Query latency now matches the paper at every rate.
- Visibility keeps up at 10 writes/s (lag p95 36 ms against 19 ms in the paper) but not above that. At 500 ev/s, 1,713 of 3,316 writes were still not visible 30 s after the run, so the p95 is a lower bound. Draining the backlog took 202 s.
- This agrees with the tuned strict-ingest run, where 48–166 writes/s became visible.
- **Write-to-visible by query was not measurable here.** Under 8 concurrent writers, looking a new memory up by ID (`target_object_ids`) often didn't return it for many seconds after the watermark covered it, with both eventual and strict probe reads. Shortening the retrieval flush interval (`PLASMOD_FLUSH_INTERVAL=200ms`) made no difference. The first and diagnostic passes are kept as `results_tuned_fresh_firstpass.json`, `results_tuned_fresh_evprobe.json` and `results_tuned_fresh_flush200_evprobe.json`.

### E3b — Visibility modes (paper Table 3), 150 sequential events per mode

| Mode | Query QPS | Query p95 ms | Write p95 ms | W2V p95 ms | Visibility lag p95 ms | Paper: query p95 / W2V p95 / lag p95 ms |
|---|---|---|---|---|---|---|
| strict | 61.66 | 3.09 | 17.4 | 21.5 | 18.1 | 3.35 / 4.57 / 5.04 |
| bounded_staleness | 62.27 | 2.95 | 2.1 | 20.5 | 18.4 | 2.33 / 4.08 / 3.54 |
| eventual | 62.50 | 2.98 | 2.1 | 22.4 | 19.9 | 2.42 / 4.29 / 3.54 |

Query p95 matches the paper. Visibility is 4–5× slower than the paper (about 20 ms against 4–5 ms). Query QPS reflects our back-to-back loop, not capacity; the paper's rate of about 5/s suggests paced queries.

### E4b — Dynamic state (paper Table 4), strict

| Update type | Updates | Latest-state hit rate | Avg query ms | Paper avg ms |
|---|---|---|---|---|
| tool_result → state | 200 | 100 % | 9.8 | 0.281 |
| state_update | 200 | 100 % | 8.8 | — |
| artifact update | 200 | 100 % | 1.5 | 0.510 |
| relation update | 200 | 100 % | 2.4 | 0.451 |

## E5 — WAL replay preview (paper Fig. 8)

| Run | Entries | Scan s | Throughput ev/s |
|---|---|---|---|
| 1 | 1,452 | 0.069 | 21,032 |
| 2 | 1,452 | 0.073 | 19,945 |
| 3 | 1,452 | 0.070 | 20,886 |

Paper: 15,971 entries, 0.18–0.32 s, 50k–90k ev/s. Same order of magnitude; this WAL was about 11× smaller.

## E6 — Evidence-bearing queries (paper §7.6 evidence ablation)

| Response mode | p50 ms | p95 ms | Non-empty | edges / versions / provenance / proof_trace present |
|---|---|---|---|---|
| objects_only | 8.6 | 15.5 | 75 % | 0 / 0 / 0 / 0 % |
| structured_evidence | 31.1 | 68.5 | 74 % | 74 / 74 / 100 / 100 % |

Evidence assembly works as described, and costs about 3.6× the latency of a plain object query.

## R1 — NFCorpus retrieval (paper Table 1)

BEIR NFCorpus: 3,633 documents, 3,237 queries. Embeddings: `BAAI/bge-small-en-v1.5` (384-d, our choice; the paper doesn't name its model).
Repository default index settings. Recall@10 measured against exact search over the same vectors. Batches of 500.
Driver: `poc/nfcorpus_bench.py` (`--transport json` and `--transport binary`). Launchers: `NFCORPUS_BENCH.cmd`, `NFCORPUS_BINARY.cmd`.

| Index | Recall@10 POC / paper | Batch QPS JSON API / binary RPC / paper | Serial QPS POC / paper | Mean ms per query POC / paper | Build ms POC / paper |
|---|---|---|---|---|---|
| HNSW | 0.986 / 0.982 | 2,112 / 23,759 / 77,180 | 5,066 / 5,707 | 0.20 / 0.21 | 202 / 1,220 |
| IVF-FLAT | 0.947 / 0.950 | 2,166 / 25,754 / 69,320 | 7,962 / 4,552 | 0.13 / 0.28 | 112 / 1,344 |
| IVF-PQ | 0.874 / 0.911 | 1,738 / 14,213 / 30,436 | 417 / 2,006 | 2.40 / 2.74 | 4,322 / 2,651 |
| IVF-SQ8 | 0.943 / 0.946 | 2,271 / 16,967 / 70,191 | 7,965 / 4,296 | 0.13 / 0.28 | 104 / 1,157 |

- Serial QPS uses Plasmod's server-side loop endpoint (`/v1/internal/rpc/query_warm_serial_batch`); build time is the server's own timer.
- nDCG@10 (BEIR test split, not in the paper): 0.326–0.339 across indexes, against 0.340 for exact search.
- Server memory: about 140–170 MB.

## R2 — DEEP-10M retrieval (paper Section 7.1)

10M base vectors (first 10M of DEEP-1B, as in big-ann-benchmarks), 10,000 public queries, official 10M ground truth
(spot-checked: overlap@10 = 1.000 on 20 queries). HNSW with repository defaults (M=16, efConstruction=256).
Driver: `poc/deep10m/deepbench.go` (Plasmod's retrieval layer, `retrievalplane.GlobalSegmentRetriever`), batches of 500.
Search width swept by requesting k' = ef/2 results and scoring the first 10 (Plasmod sets ef = max(2·k, PLASMOD_HNSW_EF_SEARCH)).
Launchers: `DEEP10M_BENCH.cmd` (data prep, first runs), `DEEP10M_SWEEP.cmd` (sweep).

| ef | Recall@10 | Batch QPS (500/batch) plain | Batch QPS with L2NormSort | Serial QPS | Mean ms |
|---|---|---|---|---|---|
| 96 | 0.942 | 14,803 | 18,720 | 2,680 | 0.37 |
| 112 | 0.952 | 14,634 | 16,543 | 2,381 | 0.42 |
| **128** | **0.959** | 11,304 | **15,674** | **2,130** | 0.47 |
| 144 | 0.965 | 11,734 | 13,156 | 1,856 | 0.54 |
| 160 | 0.969 | 10,619 | 12,531 | 1,777 | 0.56 |
| 192 | 0.976 | 9,172 | 10,462 | 1,486 | 0.67 |
| 256 | 0.984 | 6,836 | 3,762 | 1,141 | 0.88 |
| Paper | 0.954 | – | 23,367 | 4,661 | – |

- At matched recall (ef 128, recall 0.959): batch 15,674 QPS = **67%** of the paper's; serial 2,130 QPS = **46%**.
- Index build: 21 minutes (1,249 s) for 10M vectors.
- L2NormSort added 7–39% batch throughput, except at ef 256 where it was slower.
- An earlier run with Plasmod's own benchmark tool (`results_deep_g3_vectoronly_10M.json`) showed 1,435 batch QPS. That run timed only the first pass
  over a freshly built index; in the sweep, the same first pass gave 3,951 QPS and the identical repeat 14,803.
- Their tool's HTTP mode at 500k vectors (`results_deep_g4_http_500k.json`): recall 0.983, 3,655 batch / 4,204 serial QPS.

Two issues found in Plasmod's benchmark tool (`src/cmd/benchmark`), worth reporting upstream:
1. `loadGroundtruth` ignores the stored k, so DEEP's k=100 ground truth is misread (we convert it to k=10 in `prep_deep10m.py`).
2. HTTP mode uploads 500,000 vectors per request, and the server rebuilds the segment on every upload, so only the last batch survives above 500k vectors.

## Takeaways

1. **Retrieval quality reproduces.** NFCorpus recall is within 0.004 of the paper on three of four indexes; DEEP-10M reaches 0.959 at the paper's 0.954 point.
2. **Single-query latency on NFCorpus matches the paper** (HNSW 0.20 vs 0.21 ms) once Plasmod's binary interface is used; its JSON API is about 10× slower in batches.
3. **At 10M vectors and matched recall, speed comes close but falls short:** 67% of the paper's batch throughput and 46% of its serial, on a laptop.
4. **Agent-native ingest reaches the paper's numbers only with tuning:** about 800–900 writes/s in eventual mode with the `baseline` algorithm and 16 workers, against about 12/s with the shipped defaults.
5. **Freshness under load (Table 2) holds for queries but not for visibility.** With tuned settings and non-blocking reads, query latency matches the paper at 10–500 events/s. But new writes only become visible quickly at 10 events/s; at 100+ the background step falls behind by seconds to over a minute. With default settings and strict reads, queries themselves stalled.
6. **Visibility modes and state behave as the paper describes:** query p95 matches (about 3 ms), the latest state was returned 100% of the time, and visibility is about 4–5× slower than the paper.

## Files

- `results/` — raw JSON for every run (`results_nfcorpus*.json`, `results_deep_*.json`, agent-native `results_part*.json`, `results_tuned_*.json`)
- `logs/` — console output and status logs
- `poc/` — benchmark drivers, Dockerfiles and helper scripts
- `*.cmd` — Windows launchers; they write new results to the repository root and logs to `logs/`
- `presentation/Plasmod.pptx` — paper walkthrough plus POC slides (28, 29, 31, 35, 37)
- `video/Plasmod_Explained_POC.mp4` — 3-minute explainer; `video/source/` renders it
