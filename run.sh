#!/usr/bin/env bash
# Plasmod POC launcher for Linux and macOS (the *.cmd files do the same on Windows).
# Everything runs in Docker; no local Python or Go needed.
#
#   ./run.sh quickstart   build plasmod:lite, start it, run Plasmod's pyplasmod quickstart      (~5 min)
#   ./run.sh agent        agent-native benchmarks (paper §7.2-7.6) on plasmod:lite              (~25 min)
#   ./run.sh tuned        ingest benchmark with the tuned config (baseline algorithm, 16 workers) (~2 min)
#   ./run.sh tuned75      freshness, visibility modes and state (paper §7.3-7.5), tuned config   (~10 min)
#   ./run.sh full         build Plasmod's full image (native C++ vector library) + benchmark tool (30-90 min)
#   ./run.sh nfcorpus     NFCorpus retrieval benchmark, JSON API and binary RPC (paper Table 1)  (~5 min)
#   ./run.sh deep-prep    download and prepare DEEP-10M (about 3.9 GB)                            (~20-40 min)
#   ./run.sh deep         DEEP-10M recall sweep, batches of 500 (paper §7.1)                     (~25 min)
#   ./run.sh stop         stop and remove the containers this script started
#
# Results are written to ./results_*.json, logs to ./logs/.
set -euo pipefail
cd "$(dirname "$0")"
ROOT="$(pwd)"
mkdir -p logs data
NET=plasmodnet
docker network create "$NET" >/dev/null 2>&1 || true

wait_healthy() { # $1 = url
  for _ in $(seq 1 60); do curl -fsS "$1" >/dev/null 2>&1 && return 0; sleep 2; done
  echo "server did not become healthy: $1" >&2; return 1
}

start_lite() {
  docker rm -f plasmod >/dev/null 2>&1 || true
  docker run -d --name plasmod --network "$NET" -p 127.0.0.1:19530:19530 -p 127.0.0.1:9091:9091 "$@" plasmod:lite >/dev/null
  wait_healthy http://127.0.0.1:9091/healthz
}

need_image() { docker image inspect "$1" >/dev/null 2>&1 || { echo "image $1 missing: run './run.sh $2' first" >&2; exit 1; }; }

case "${1:-}" in
  quickstart)
    echo "building plasmod:lite (log: logs/docker_build.txt)"
    docker build -t plasmod:lite -f poc/Dockerfile.lite poc > logs/docker_build.txt 2>&1
    start_lite
    echo "server healthy; running Plasmod's quickstart"
    docker run --rm --network "$NET" -v "$ROOT/poc:/poc" python:3.12-slim \
      sh -c "pip install -q -U pyplasmod && python /poc/pyplasmod_demo.py http://plasmod:19530" | tee logs/pyplasmod_demo.txt
    echo "ingest + search example:"
    docker run --rm --network "container:plasmod" -v "$ROOT/poc:/poc" python:3.12-slim \
      sh -c "pip install -q -U pyplasmod && python /poc/vscode_example.py"
    ;;
  agent)
    need_image plasmod:lite quickstart
    start_lite
    docker run --rm --network "$NET" -v "$ROOT:/work" python:3.12-slim python -u /work/poc/plasmod_bench.py \
      --url http://plasmod:19530 --admin-url http://plasmod:9091 --scale small --only ingest,fresh \
      --out /work/results_part1_ingest_fresh.json | tee logs/bench_part1.txt
    # the 100/500 ev/s freshness stages leave a backlog: restart before the remaining tests
    start_lite
    docker run --rm --network "$NET" -v "$ROOT:/work" python:3.12-slim python -u /work/poc/plasmod_bench.py \
      --url http://plasmod:19530 --admin-url http://plasmod:9091 --scale small --only modes,state,evidence,replay \
      --out /work/results_part2.json | tee logs/bench_part2.txt
    ;;
  tuned)
    need_image plasmod:lite quickstart
    docker rm -f plasmod-tuned >/dev/null 2>&1 || true
    docker run -d --name plasmod-tuned --network "$NET" -e PLASMOD_ACTIVE_ALGORITHM=baseline \
      -e PLASMOD_CONSISTENCY_WORKERS=16 plasmod:lite >/dev/null
    sleep 8
    for mode in strict eventual; do
      conc=8; [ "$mode" = eventual ] && conc=16
      docker run --rm --network "$NET" -v "$ROOT:/work" python:3.12-slim python -u /work/poc/plasmod_bench.py \
        --url http://plasmod-tuned:19530 --admin-url http://plasmod-tuned:9091 --scale small --only ingest \
        --ingest-consistency "$mode" --concurrency "$conc" --out "/work/results_tuned_ingest_$mode.json" \
        | tee "logs/bench_tuned_$mode.txt"
    done
    docker rm -f plasmod-tuned >/dev/null
    ;;
  tuned75)
    need_image plasmod:lite quickstart
    for t in fresh modes state; do
      docker rm -f plasmod-t75 >/dev/null 2>&1 || true
      docker run -d --name plasmod-t75 --network "$NET" -e PLASMOD_ACTIVE_ALGORITHM=baseline \
        -e PLASMOD_CONSISTENCY_WORKERS=16 plasmod:lite >/dev/null
      sleep 8
      docker run --rm --network "$NET" -v "$ROOT:/work" python:3.12-slim python -u /work/poc/plasmod_bench.py \
        --url http://plasmod-t75:19530 --admin-url http://plasmod-t75:9091 --scale small --only "$t" \
        --out "/work/results_tuned_$t.json" | tee "logs/bench_tuned_$t.txt"
      docker logs plasmod-t75 > "logs/plasmod_tuned_${t}_server.txt" 2>&1
    done
    docker rm -f plasmod-t75 >/dev/null 2>&1 || true
    ;;
  full)
    echo "building plasmod:builder from Plasmod's Dockerfile (log: logs/deep_build_builder.txt; 30-90 min)"
    docker build --target builder -t plasmod:builder https://github.com/CodeSoul-co/Plasmod.git#main \
      > logs/deep_build_builder.txt 2>&1
    docker build -t plasmod:bench -f poc/deep10m/Dockerfile.bench poc/deep10m > logs/deep_build_bench.txt 2>&1
    docker build -t plasmod:sweep -f poc/deep10m/Dockerfile.sweep poc/deep10m > logs/deep_sweep_build.txt 2>&1
    echo "built plasmod:bench and plasmod:sweep"
    ;;
  nfcorpus)
    need_image plasmod:bench full
    for transport in json binary; do
      name=plasmod-nfc-$transport
      docker rm -f "$name" >/dev/null 2>&1 || true
      docker run -d --name "$name" plasmod:bench >/dev/null
      sleep 10
      out=results_nfcorpus.json; [ "$transport" = binary ] && out=results_nfcorpus_binary.json
      docker run --rm --network "container:$name" -v "$ROOT:/work" python:3.12-slim \
        sh -c "pip install -q numpy fastembed && python -u /work/poc/nfcorpus_bench.py --url http://127.0.0.1:8080 \
               --data /work/data --transport $transport --out /work/$out" | tee "logs/nfc_$transport.txt"
      docker rm -f "$name" >/dev/null
    done
    ;;
  deep-prep)
    mkdir -p data/deep
    docker run --rm -v "$ROOT/data/deep:/work/data/deep" -v "$ROOT/poc/deep10m:/poc" python:3.12-slim \
      sh -c "pip install -q numpy && python -u /poc/prep_deep10m.py /work/data/deep" | tee logs/deep_prep.txt
    ;;
  deep)
    need_image plasmod:sweep full
    [ -f data/deep/base.10M.fbin ] || { echo "DEEP-10M data missing: run './run.sh deep-prep' first" >&2; exit 1; }
    echo "one 10M-vector HNSW build (~20-35 min), then ef 96-256 at batches of 500 (log: logs/deep_sweep.txt)"
    docker run --rm --name plasmod-sweep -v "$ROOT/data/deep:/data" -v "$ROOT:/work" plasmod:sweep \
      /src/bin/deepbench -batch-size 500 -out /work/results_deep_sweep.json 2> >(tee logs/deep_sweep.txt >&2)
    ;;
  stop)
    docker rm -f plasmod plasmod-tuned plasmod-nfc-json plasmod-nfc-binary plasmod-sweep >/dev/null 2>&1 || true
    echo "stopped"
    ;;
  *)
    sed -n '2,15p' "$0"; exit 1 ;;
esac
