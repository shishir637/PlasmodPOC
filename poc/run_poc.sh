#!/usr/bin/env bash
# Plasmod POC: clone, build (pure Go, no native ANN), start server, run benchmark harness.
# Usage: bash run_poc.sh [small|medium]
set -euo pipefail
SCALE="${1:-small}"
HERE="$(cd "$(dirname "$0")" && pwd)"
cd "$HERE"

if [ ! -d Plasmod ]; then
  git clone --depth 1 https://github.com/CodeSoul-co/Plasmod.git
fi
cd Plasmod
git rev-parse --short HEAD > ../commit.txt

command -v go >/dev/null || { echo "Go >= 1.25 is required (go.mod pins go 1.25.0)"; exit 1; }
go version
go build -o bin/plasmod ./src/cmd/server

DATA_DIR="$HERE/plasmod_data"
mkdir -p "$DATA_DIR" "$HERE/logs"
PLASMOD_STORAGE=disk PLASMOD_DATA_DIR="$DATA_DIR" PLASMOD_EMBEDDER=tfidf \
PLASMOD_GRPC_ENABLED=0 PLASMOD_HTTP_ADDR=127.0.0.1:8080 \
  nohup ./bin/plasmod > "$HERE/logs/server.log" 2>&1 &
echo $! > "$HERE/server.pid"
for i in $(seq 1 60); do
  curl -fsS http://127.0.0.1:8080/healthz >/dev/null 2>&1 && break
  sleep 1
done
curl -fsS http://127.0.0.1:8080/healthz && echo

cd "$HERE"
python3 plasmod_bench.py --url http://127.0.0.1:8080 --scale "$SCALE" --out "results_${SCALE}.json" | tee "logs/bench_${SCALE}.log"
