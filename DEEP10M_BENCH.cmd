@echo off
setlocal
set "ROOT=%~dp0"
set "ROOT=%ROOT:~0,-1%"
cd /d "%ROOT%"
if not exist logs mkdir logs
if not exist data\deep mkdir data\deep
set "ST=logs\deep_status.txt"
set "DATA=%ROOT%\data\deep"
echo %date% %time% DEEP10M START > "%ST%"
docker network create plasmodnet >nul 2>&1

echo %date% %time% [1/6] building plasmod:builder from their Dockerfile (C++ Knowhere/FAISS; can take 30-90 min) >> "%ST%"
docker build --target builder -t plasmod:builder https://github.com/CodeSoul-co/Plasmod.git#main > logs\deep_build_builder.txt 2>&1
if errorlevel 1 ( echo %date% %time% FAILED: builder build, see logs\deep_build_builder.txt >> "%ST%" & goto end )

echo %date% %time% [2/6] building plasmod:bench (their src/cmd/benchmark tool) >> "%ST%"
docker build -t plasmod:bench -f "%ROOT%\poc\deep10m\Dockerfile.bench" "%ROOT%\poc\deep10m" > logs\deep_build_bench.txt 2>&1
if errorlevel 1 ( echo %date% %time% FAILED: bench build, see logs\deep_build_bench.txt >> "%ST%" & goto end )

echo %date% %time% [3/6] downloading + preparing DEEP-10M (about 3.9 GB) >> "%ST%"
docker run --rm -v "%DATA%:/work/data/deep" -v "%ROOT%\poc\deep10m:/poc" python:3.12-slim sh -c "pip install -q numpy && python -u /poc/prep_deep10m.py /work/data/deep" > logs\deep_prep.txt 2>&1
findstr /c:"PREP OK" logs\deep_prep.txt >nul || ( echo %date% %time% FAILED: data prep, see logs\deep_prep.txt >> "%ST%" & goto end )

echo %date% %time% [4/6] G4 HTTP mode, 500k vectors, 1000 queries >> "%ST%"
docker rm -f plasmod-native >nul 2>&1
docker run -d --name plasmod-native --network plasmodnet plasmod:bench >nul 2>&1
timeout /t 10 /nobreak >nul
docker run --rm --network plasmodnet -v "%DATA%:/data" plasmod:bench /src/bin/plasmod-benchmark -mode http-query -server-url http://plasmod-native:8080 -indexed-dataset /data/base.10M.fbin -indexed-count 500000 -query-dataset /data/query.public.10K.fbin -queries 1000 -groundtruth /data/gt_500k_k10.ibin -topk 10 -batch-size 500 -segment bench.deep > results_deep_g4_http_500k.json 2> logs\deep_g4_http_500k.txt
docker stats --no-stream plasmod-native > logs\deep_g4_server_mem.txt 2>&1
docker logs plasmod-native > logs\deep_g4_server.txt 2>&1
docker rm -f plasmod-native >nul 2>&1

echo %date% %time% [5/6] G3 vector-only (Plasmod retrieval layer), 10M vectors, 10000 queries >> "%ST%"
docker run --rm --name plasmod-g3 -v "%DATA%:/data" plasmod:bench /src/bin/plasmod-benchmark -mode vector-only -indexed-dataset /data/base.10M.fbin -query-dataset /data/query.public.10K.fbin -queries 10000 -groundtruth /data/gt_10M_k10.ibin -topk 10 -segment deep10m > results_deep_g3_vectoronly_10M.json 2> logs\deep_g3_10M.txt

echo %date% %time% [6/6] G2 knowhere-build (raw Knowhere HNSW), 10M vectors, 10000 queries >> "%ST%"
docker run --rm --name plasmod-g2 -v "%DATA%:/data" plasmod:bench /src/bin/plasmod-benchmark -mode knowhere-build -indexed-dataset /data/base.10M.fbin -query-dataset /data/query.public.10K.fbin -queries 10000 -groundtruth /data/gt_10M_k10.ibin -topk 10 -segment deep10m_kw > results_deep_g2_knowhere_10M.json 2> logs\deep_g2_10M.txt

echo %date% %time% DEEP10M DONE >> "%ST%"
:end
type "%ST%"
echo Finished. You can close this window.
pause
