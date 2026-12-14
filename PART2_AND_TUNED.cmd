@echo off
setlocal
set "ROOT=%~dp0"
set "ROOT=%ROOT:~0,-1%"
cd /d "%ROOT%"
set "ST=logs\docker_status.txt"
echo %date% %time% PART2 START >> "%ST%"
copy /y results_small.json results_part1_ingest_fresh.json >nul
copy /y logs\bench_small.txt logs\bench_part1.txt >nul
docker kill plasmod-bench >nul 2>&1
docker logs plasmod > logs\plasmod_server_part1.txt 2>&1
docker rm -f plasmod >nul 2>&1
docker run -d --name plasmod --network plasmodnet -p 127.0.0.1:19530:19530 -p 127.0.0.1:9091:9091 plasmod:lite >> "%ST%" 2>&1
curl.exe -fsS --retry 30 --retry-delay 2 --retry-connrefused http://127.0.0.1:9091/healthz > logs\healthz.txt 2>&1
echo %date% %time% part2: modes,state,evidence,replay >> "%ST%"
docker run --rm --name plasmod-bench --network plasmodnet -v "%ROOT%:/work" python:3.12-slim python -u /work/poc/plasmod_bench.py --url http://plasmod:19530 --admin-url http://plasmod:9091 --scale small --only modes,state,evidence,replay --out /work/results_part2.json > logs\bench_part2.txt 2>&1
docker logs plasmod > logs\plasmod_server_part2.txt 2>&1
echo %date% %time% PART2 DONE >> "%ST%"
call "%ROOT%\TUNED_BENCH.cmd" < nul
