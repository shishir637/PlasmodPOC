@echo off
setlocal
set "ROOT=%~dp0"
set "ROOT=%ROOT:~0,-1%"
cd /d "%ROOT%"
if not exist logs mkdir logs
if not exist data mkdir data
set "ST=logs\nfcbin_status.txt"
echo %date% %time% NFCORPUS BINARY START > "%ST%"
docker image inspect plasmod:bench >nul 2>&1 || ( echo %date% %time% FAILED: plasmod:bench image missing, run DEEP10M_BENCH.cmd first >> "%ST%" & goto end )
docker rm -f plasmod-nfcbin >nul 2>&1
echo %date% %time% starting native Plasmod server (plasmod:bench) >> "%ST%"
docker run -d --name plasmod-nfcbin plasmod:bench >> "%ST%" 2>&1
timeout /t 10 /nobreak >nul
echo %date% %time% running nfcorpus_bench.py --transport binary (4 index types) >> "%ST%"
docker run --rm --network container:plasmod-nfcbin -v "%ROOT%:/work" python:3.12-slim sh -c "pip install -q numpy fastembed && python -u /work/poc/nfcorpus_bench.py --url http://127.0.0.1:8080 --data /work/data --transport binary --out /work/results_nfcorpus_binary.json" > logs\nfcbin_bench.txt 2>&1
echo %date% %time% bench exit %errorlevel% >> "%ST%"
docker stats --no-stream plasmod-nfcbin > logs\nfcbin_server_mem.txt 2>&1
docker logs plasmod-nfcbin > logs\nfcbin_server.txt 2>&1
docker rm -f plasmod-nfcbin >nul 2>&1
echo %date% %time% NFCORPUS BINARY DONE >> "%ST%"
:end
type "%ST%"
echo Finished. You can close this window.
pause
