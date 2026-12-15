# Plasmod POC

We rebuilt **Plasmod**, an agent-native database from a 2026 research paper, and reran the paper's benchmarks on a laptop to see which claims hold.
This repository has everything needed to repeat those tests yourself: benchmark drivers, one-command launchers for Windows, Linux and macOS, our raw results, a slide deck and a 3-minute explainer video.

- Paper: *Plasmod: An Agent-Native Database for Event-Derived Memory, State, and Evidence* (arXiv:2612.07772)
- Plasmod source: [github.com/CodeSoul-co/Plasmod](https://github.com/CodeSoul-co/Plasmod) (MIT licence; not copied here, the Docker builds fetch it)

---

## What is Plasmod?

AI agents that run for a long time (coding agents, research agents, multi-agent systems) build up a lot of working data:
- **memories** of what they learned;
- **agent state**: the current plan, task progress, budgets and beliefs;
- **artifacts**: files and tool outputs;
- the **relationships** between all of these.

Today that data is usually spread across a vector database for search, a relational database for state, and application code that keeps them in sync.
Each store has its own update, visibility and recovery behaviour. The application has to work out which version of a fact is current and where an answer came from.

Plasmod is a database designed for this workload. Its main ideas:

1. **Everything starts as an event.** Each agent action (an observation, a tool call, a tool result, a message) is appended to an ordered, durable event log with links to the events that caused it.
2. **Events become typed objects.** From each event, Plasmod derives *Memory*, *Agent State* and *Artifact* objects. Each has a stable identity, a version history and links back to its source events.
3. **Two planes: truth and search.** The *canonical state plane* (event log, objects, versions, relations) is the source of truth. The *retrieval plane* (vector and keyword indexes) holds rebuildable copies used only to find candidates.
4. **Every read is "retrieve, then hydrate".** A query finds candidates in the indexes, then loads the real, current objects from canonical state, checks access rules, and can return an *evidence package*: the objects plus their sources, versions, relations and a trace of how the answer was built.
5. **Visibility is explicit.** A write can be *accepted* (in the log), *committed* (objects exist) and *visible* (indexes updated) at different moments. Plasmod offers strict, bounded-staleness and eventual modes, and can rebuild state by replaying the log.

Under the hood, Plasmod is a Go server with a C++ retrieval library based on Knowhere/FAISS (HNSW, IVF-FLAT, IVF-PQ, IVF-SQ8). It speaks REST, a Python SDK (`pyplasmod`), gRPC and a binary RPC protocol.

The paper claims that this design gives large speed-ups over existing vector databases: tens of thousands of queries per second, and 7–11× faster ingestion of agent records. It also claims correct, current state on every read.

---

## What we found

| Test | Paper | Our POC |
|---|---|---|
| NFCorpus recall@10 (HNSW / IVF-FLAT / IVF-PQ / IVF-SQ8) | 0.982 / 0.950 / 0.911 / 0.946 | 0.986 / 0.947 / 0.874 / 0.943 |
| NFCorpus HNSW latency per query | 0.21 ms | 0.20 ms |
| NFCorpus HNSW batch queries per second | 77,180 | 23,759 (binary RPC) · 2,112 (JSON API) |
| DEEP-10M at matched recall | 23,367 batch / 4,661 serial QPS at recall 0.954 | 15,674 batch / 2,130 serial QPS at recall 0.959 |
| Agent-native ingest (observations) | 841 writes/s | 845 writes/s tuned · about 12 writes/s with shipped defaults |
| Freshness at 10 / 500 writes/s: query p95 · visibility lag p95 | 13 / 24 ms · 19 / 255 ms | 8.5 / 11.6 ms · 36 ms / over 73 s (tuned) |
| Visibility modes: query p95 · visibility lag p95 | 2.3–3.4 ms · 3.5–5.0 ms | 3.0–3.1 ms · 18–20 ms (tuned) |
| Latest state returned after updates | 100% | 100% |

In short:
- **Retrieval quality reproduces** on both benchmarks.
- **Single-query latency on NFCorpus matches the paper** once Plasmod's binary interface is used.
- **At 10 million vectors and matched recall, speed reached 67% of the paper's batch throughput and 46% of its single-query throughput**, on a laptop.
- **Queries stay fast under load, but new writes don't become visible fast enough.** With tuned settings, query latency matches the paper at 10–500 writes/s. But visibility only keeps up at 10 writes/s; at 100+ the backlog grows to seconds or more than a minute.

Full tables, settings and caveats are in [RESULTS.md](RESULTS.md).
Tested on Windows 11 with Docker Desktop 29.9.3 (WSL2 backend, 22 CPUs, 16 GB of memory for Docker), against Plasmod commit `fc76a62`.

---

## Test it yourself

### 1. What you need

- **Docker**: Docker Desktop on Windows or macOS, or Docker Engine on Linux. Nothing else is installed locally: Python, Go and the C++ build all run inside containers.
- **A 64-bit Intel/AMD (x86-64) machine.** Our runs used x86-64. Plasmod's Dockerfile also supports ARM64, but we haven't tested that.
- **Memory:** 4 GB of free memory is enough for the quick start and the agent-native and NFCorpus tests. Allow 10–12 GB for the 10M-vector DEEP test.
- **Disk:** about 10 GB for Docker images. Add 4 GB for the DEEP-10M data.
- **Network access** to GitHub, Docker Hub, PyPI, the Go module proxy and Hugging Face. The DEEP data also comes from `storage.yandexcloud.net` and `dl.fbaipublicfiles.com`.

### 2. Get the code

```bash
git clone https://github.com/shishir637/PlasmodPOC.git
cd PlasmodPOC
```

### 3. Run the tests

Run them in this order: later steps reuse the images that earlier steps build.

| What it tests | Paper | Windows | Linux / macOS | Time |
|---|---|---|---|---|
| Build a light Plasmod server, start it, run its quickstart | – | `RUN_PLASMOD_DOCKER.cmd` ¹ | `./run.sh quickstart` | ~5 min |
| Agent-native: ingest by type, freshness, visibility modes, state, evidence, log replay | §7.2–7.6 | ¹ then `PART2_AND_TUNED.cmd` | `./run.sh agent` | ~25 min |
| Ingest with the tuned config (baseline algorithm, 16 workers) | Fig. 7 | included in `PART2_AND_TUNED.cmd` | `./run.sh tuned` | ~2 min |
| Freshness, visibility modes and state with the tuned config, including visibility lag | §7.3–7.5 | `TUNED_7_3_TO_7_5.cmd` | `./run.sh tuned75` | ~10 min |
| Build Plasmod's full image with its native vector library, and its benchmark tool | – | `DEEP10M_BENCH.cmd` ² | `./run.sh full` | 30–90 min |
| NFCorpus retrieval: 4 index types, JSON API and binary RPC | Table 1 | `NFCORPUS_BENCH.cmd`, `NFCORPUS_BINARY.cmd` | `./run.sh nfcorpus` | ~5 min |
| Download and prepare DEEP-10M (3.9 GB) | – | included in ² | `./run.sh deep-prep` | 20–40 min |
| DEEP-10M recall sweep, batches of 500 | §7.1 | `DEEP10M_SWEEP.cmd` | `./run.sh deep` | ~25 min |

¹ `RUN_PLASMOD_DOCKER.cmd` builds the light server, runs the quickstart, then the full agent-native benchmark.
² `DEEP10M_BENCH.cmd` builds the full image and benchmark tool, prepares DEEP-10M, and runs Plasmod's own benchmark tool on it (default settings).

- **Windows:** double-click a `.cmd` file, or run it from PowerShell (`.\RUN_PLASMOD_DOCKER.cmd`). Docker Desktop must be running. You can also run `./run.sh` inside WSL.
- **Linux/macOS:** `./run.sh <step>`. Run `./run.sh stop` afterwards to remove the containers. `run.sh` mirrors the Windows launchers; we ran the Windows launchers ourselves.
- **Outputs:** results go to `results_*.json` in the repository root, and console output to `logs/`. Compare them with ours in `results/` and [RESULTS.md](RESULTS.md).
- **Leave a long run alone.** Don't type into its console window: a stray Ctrl+C stops it.

### 4. Try Plasmod by hand

After the quick start, a server runs on your machine with two ports:

| Port | Purpose | Try in a browser |
|---|---|---|
| 9091 | Management | http://127.0.0.1:9091/healthz → `{"status":"ok"}` |
| 19530 | Data API | http://127.0.0.1:19530/v1/memory (lists stored memories) |

Opening `http://127.0.0.1:19530/` itself returns 404. That's expected, because Plasmod is an API with no web page.

Write a memory and search for it from Python (in a container, so nothing is installed locally):

```bash
docker run --rm --network container:plasmod -v "$PWD/poc:/poc" python:3.12-slim \
  sh -c "pip install -q -U pyplasmod && python /poc/vscode_example.py"
```

On Windows PowerShell, write `${PWD}\poc` in place of `$PWD/poc`. Edit `poc/vscode_example.py` to try your own events and queries.

### 5. How the tests work

- **Agent-native tests** (`poc/plasmod_bench.py`) send events through Plasmod's REST API. They measure:
  - write throughput and latency;
  - *write-to-visible* time: how long until a query sees a write;
  - query latency under mixed writes;
  - whether the latest state is returned;
  - evidence completeness, and write-log replay speed.
- **NFCorpus** (`poc/nfcorpus_bench.py`) embeds the BEIR NFCorpus documents and queries with `bge-small-en-v1.5`. It builds each index type in Plasmod and measures:
  - build time;
  - batch speed (500 queries per request) and serial speed;
  - latency;
  - recall@10 against exact search.

  `--transport binary` uses Plasmod's binary RPC endpoints instead of JSON.
- **DEEP-10M** (`poc/deep10m/deepbench.go`) indexes 10 million vectors once through Plasmod's retrieval layer. It then sweeps the HNSW search width, measures batches of 500 with and without Plasmod's L2NormSort query reordering, and reports recall@10 against the official ground truth.

---

## Troubleshooting

| Problem | Fix |
|---|---|
| `docker pull adamwerw/plasmod:v1.0` fails with "no matching manifest for linux/amd64" | The published image has no x86-64 build. Use the launchers, which build images from source. |
| `pip.exe` or `go.exe` "blocked by an Application Control policy" on Windows | Run everything in Docker, as the launchers do; nothing needs to run directly on Windows. |
| Queries take 30 s and time out during the freshness test | The 100 and 500 events/s stages build a backlog. Restart the server before other tests (the launchers do). |
| A DEEP-10M run stops early, or the machine starts swapping | Give Docker at least 12 GB of memory and close other heavy applications. |
| The first DEEP-10M measurement is much slower than later ones | The first pass over a freshly built 10M index is several times slower; the sweep driver warms up and repeats. |

---

## Repository layout

```
.
├── README.md                  this file
├── RESULTS.md                 detailed results and comparison with the paper
├── run.sh                     Linux/macOS launcher (./run.sh <step>)
├── *.cmd                      Windows launchers
├── poc/
│   ├── Dockerfile.lite        pure-Go Plasmod image (agent-native tests)
│   ├── plasmod_bench.py       agent-native benchmark harness
│   ├── nfcorpus_bench.py      NFCorpus retrieval benchmark
│   ├── pyplasmod_demo.py      Plasmod's quickstart
│   ├── vscode_example.py      ingest + search example
│   ├── run_poc.sh             native Linux build (needs Go 1.25)
│   └── deep10m/
│       ├── Dockerfile.bench   full Plasmod build + its benchmark tool
│       ├── Dockerfile.sweep   adds the DEEP-10M sweep driver
│       ├── deepbench.go       DEEP-10M driver
│       └── prep_deep10m.py    downloads and prepares DEEP-10M
├── results/                   our raw JSON results
├── logs/                      our console and status logs
├── presentation/Plasmod.pptx  paper walkthrough with our POC results (slides 28, 29, 31, 35 and 37)
└── video/                     3-minute explainer and the scripts that render it
```

## Caveats

- The paper's baselines (System-A to System-E) are anonymized, so we compare against the paper's reported Plasmod numbers only.
- The paper's own retrieval driver (`scripts/benchmark_layer1.py`) isn't in Plasmod's public repository. Our drivers call Plasmod's API and retrieval layer directly.
- The paper doesn't name its NFCorpus embedding model or index settings. We used `bge-small-en-v1.5` and Plasmod's defaults, so absolute numbers can differ.
- On DEEP-10M we set the HNSW search width by asking for ef/2 results and scoring the first 10. Plasmod sets ef = max(2·k, `PLASMOD_HNSW_EF_SEARCH`), so this equals a top-10 search at that width.
- We found two issues in Plasmod's benchmark tool (`src/cmd/benchmark`):
  - it misreads ground-truth files that store more than 10 neighbours;
  - its HTTP mode can't index more than 500,000 vectors.

  `RESULTS.md` has details; our scripts work around both.

## Credits

Plasmod is developed by CodeSoul ([github.com/CodeSoul-co/Plasmod](https://github.com/CodeSoul-co/Plasmod), MIT licence). The benchmarks follow the Plasmod paper (arXiv:2612.07772).
DEEP-10M comes from big-ann-benchmarks, and NFCorpus from the BEIR benchmark. Embeddings use `BAAI/bge-small-en-v1.5` via fastembed.
