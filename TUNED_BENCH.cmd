@echo off
setlocal
set "ROOT=%~dp0"
set "ROOT=%ROOT:~0,-1%"
cd /d "%ROOT%"
set "ST=logs\docker_status.txt"
echo %date% %time% TUNED START >> "%ST%"
docker rm -f plasmod-tuned >nul 2>&1
docker run -d --name plasmod-tuned --network plasmodnet -e PLASMOD_ACTIVE_ALGORITHM=baseline -e PLASMOD_CONSISTENCY_WORKERS=16 plasmod:lite >> "%ST%" 2>&1
timeout /t 8 /nobreak >nul
echo %date% %time% tuned: ingest strict >> "%ST%"
docker run --rm --network plasmodnet -v "%ROOT%:/work" python:3.12-slim python -u /work/poc/plasmod_bench.py --url http://plasmod-tuned:19530 --admin-url http://plasmod-tuned:9091 --scale small --only ingest --ingest-consistency strict --out /work/results_tuned_ingest_strict.json > logs\bench_tuned_strict.txt 2>&1
echo %date% %time% tuned: ingest eventual >> "%ST%"
docker run --rm --network plasmodnet -v "%ROOT%:/work" python:3.12-slim python -u /work/poc/plasmod_bench.py --url http://plasmod-tuned:19530 --admin-url http://plasmod-tuned:9091 --scale small --only ingest --ingest-consistency eventual --concurrency 16 --out /work/results_tuned_ingest_eventual.json > logs\bench_tuned_eventual.txt 2>&1
docker logs plasmod-tuned > logs\plasmod_tuned_server.txt 2>&1
docker rm -f plasmod-tuned >nul 2>&1
echo %date% %time% TUNED DONE >> "%ST%"
type "%ST%"
echo Finished. You can close this window.
pause
