@echo off
setlocal
set "ROOT=%~dp0"
set "ROOT=%ROOT:~0,-1%"
cd /d "%ROOT%"
set "ST=logs\docker_status.txt"
echo %date% %time% ABLATION START >> "%ST%"
call :run memorybank_w16 memorybank 16 "--only ingest --ingest-consistency strict"
call :run baseline_w4 baseline 4 "--only ingest --ingest-consistency strict"
call :run tuned_fresh baseline 16 "--only fresh"
echo %date% %time% ABLATION DONE >> "%ST%"
type "%ST%"
echo Finished. You can close this window.
pause
goto :eof

:run
echo %date% %time% ablation %1 algo=%2 workers=%3 >> "%ST%"
docker rm -f plasmod-abl >nul 2>&1
docker run -d --name plasmod-abl --network plasmodnet -e PLASMOD_ACTIVE_ALGORITHM=%2 -e PLASMOD_CONSISTENCY_WORKERS=%3 plasmod:lite >nul 2>&1
timeout /t 8 /nobreak >nul
docker run --rm --network plasmodnet -v "%ROOT%:/work" python:3.12-slim python -u /work/poc/plasmod_bench.py --url http://plasmod-abl:19530 --admin-url http://plasmod-abl:9091 --scale small %~4 --out /work/results_abl_%1.json > logs\bench_abl_%1.txt 2>&1
docker rm -f plasmod-abl >nul 2>&1
goto :eof
