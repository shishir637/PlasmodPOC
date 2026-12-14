@echo off
setlocal
set "ROOT=%~dp0"
set "ROOT=%ROOT:~0,-1%"
cd /d "%ROOT%"
set "ST=logs\docker_status.txt"
echo %date% %time% RERUN START >> "%ST%"
for /f %%c in ('docker ps -q --filter ancestor^=python:3.12-slim') do docker kill %%c >nul 2>&1
docker logs plasmod > logs\plasmod_server_run1.txt 2>&1
docker rm -f plasmod >nul 2>&1
docker info --format "CPUs={{.NCPU}} Mem={{.MemTotal}} OS={{.OperatingSystem}} Kernel={{.KernelVersion}}" > logs\docker_host.txt 2>&1
docker run -d --name plasmod --network plasmodnet -p 127.0.0.1:19530:19530 -p 127.0.0.1:9091:9091 plasmod:lite >> "%ST%" 2>&1
curl.exe -fsS --retry 30 --retry-delay 2 --retry-connrefused http://127.0.0.1:9091/healthz > logs\healthz.txt 2>&1
if errorlevel 1 ( echo %date% %time% FAILED: healthz >> "%ST%" & goto end )
echo %date% %time% SERVER HEALTHY, running benchmark (small) >> "%ST%"
docker run --rm --name plasmod-bench --network plasmodnet -v "%ROOT%:/work" python:3.12-slim python -u /work/poc/plasmod_bench.py --url http://plasmod:19530 --admin-url http://plasmod:9091 --scale small --out /work/results_small.json > logs\bench_small.txt 2>&1
echo %date% %time% Benchmark exit %errorlevel% >> "%ST%"
docker logs plasmod > logs\plasmod_server.txt 2>&1
echo %date% %time% ALL DONE (container 'plasmod' left running) >> "%ST%"
:end
type "%ST%"
echo Finished. You can close this window.
pause
