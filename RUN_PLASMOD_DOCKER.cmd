@echo off
setlocal
set "ROOT=%~dp0"
set "ROOT=%ROOT:~0,-1%"
cd /d "%ROOT%"
if not exist logs mkdir logs
set "ST=logs\docker_status.txt"
echo %date% %time% START > "%ST%"

docker info >nul 2>&1
if errorlevel 1 (
  echo %date% %time% Starting Docker Desktop >> "%ST%"
  start "" "%LOCALAPPDATA%\Programs\DockerDesktop\Docker Desktop.exe"
  for /l %%i in (1,1,60) do (
    docker info >nul 2>&1 && goto dockerok
    timeout /t 5 /nobreak >nul
  )
  echo %date% %time% FAILED: Docker engine not reachable >> "%ST%"
  goto end
)
:dockerok
echo %date% %time% Docker OK >> "%ST%"
docker version >> logs\docker_version.txt 2>&1

docker network create plasmodnet >nul 2>&1
docker rm -f plasmod >nul 2>&1
echo %date% %time% Building image plasmod:lite (first time takes several minutes) >> "%ST%"
docker build -t plasmod:lite -f "%ROOT%\poc\Dockerfile.lite" "%ROOT%\poc" > logs\docker_build.txt 2>&1
if errorlevel 1 ( echo %date% %time% FAILED: docker build, see logs\docker_build.txt >> "%ST%" & goto end )
echo %date% %time% BUILD OK >> "%ST%"
docker run -d --name plasmod --network plasmodnet -p 127.0.0.1:19530:19530 -p 127.0.0.1:9091:9091 plasmod:lite >> "%ST%" 2>&1
if errorlevel 1 ( echo %date% %time% FAILED: docker run >> "%ST%" & goto end )

curl.exe -fsS --retry 30 --retry-delay 2 --retry-connrefused http://127.0.0.1:9091/healthz > logs\healthz.txt 2>&1
if errorlevel 1 ( echo %date% %time% FAILED: healthz >> "%ST%" & docker logs plasmod > logs\plasmod_server.txt 2>&1 & goto end )
echo %date% %time% SERVER HEALTHY >> "%ST%"

echo %date% %time% Running pyplasmod quickstart >> "%ST%"
docker run --rm --network plasmodnet -v "%ROOT%\poc:/poc" python:3.12-slim sh -c "pip install -q -U pyplasmod && python /poc/pyplasmod_demo.py http://plasmod:19530" > logs\pyplasmod_demo.txt 2>&1
echo %date% %time% Quickstart exit %errorlevel% >> "%ST%"

echo %date% %time% Running benchmark (small) >> "%ST%"
docker run --rm --network plasmodnet -v "%ROOT%:/work" python:3.12-slim python -u /work/poc/plasmod_bench.py --url http://plasmod:19530 --admin-url http://plasmod:9091 --scale small --out /work/results_small.json > logs\bench_small.txt 2>&1
echo %date% %time% Benchmark exit %errorlevel% >> "%ST%"
docker logs plasmod > logs\plasmod_server.txt 2>&1
echo %date% %time% ALL DONE (container 'plasmod' left running) >> "%ST%"

:end
type "%ST%"
echo.
echo Finished. You can close this window.
pause
