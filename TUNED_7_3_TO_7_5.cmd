@echo off
setlocal
rem Paper 7.3 (freshness, Table 2), 7.4 (visibility modes, Table 3), 7.5 (dynamic state, Table 4)
rem with the tuned config: baseline algorithm, 16 consistency workers.
rem Each test gets a fresh server so a backlog from one test cannot slow the next.
set "ROOT=%~dp0"
set "ROOT=%ROOT:~0,-1%"
cd /d "%ROOT%"
if not exist logs mkdir logs
set "ST=logs\docker_status.txt"
docker network create plasmodnet >nul 2>&1
echo %date% %time% TUNED 7.3-7.5 START >> "%ST%"
call :run fresh "7.3 freshness" fresh ""
call :run modes "7.4 visibility modes" modes ""
call :run state "7.5 dynamic state" state ""
echo %date% %time% TUNED 7.3-7.5 DONE >> "%ST%"
type "%ST%"
echo Finished. You can close this window.
pause
goto :eof

:run
echo %date% %time% tuned %~2 >> "%ST%"
echo Running %~2 ...
docker rm -f plasmod-t75 >nul 2>&1
docker run -d --name plasmod-t75 --network plasmodnet -e PLASMOD_ACTIVE_ALGORITHM=baseline -e PLASMOD_CONSISTENCY_WORKERS=16 %~4 plasmod:lite >nul 2>&1
timeout /t 8 /nobreak >nul
docker run --rm --network plasmodnet -v "%ROOT%:/work" python:3.12-slim python -u /work/poc/plasmod_bench.py --url http://plasmod-t75:19530 --admin-url http://plasmod-t75:9091 --scale small --only %1 --out /work/results_tuned_%3.json > logs\bench_tuned_%3.txt 2>&1
docker logs plasmod-t75 > logs\plasmod_tuned_%3_server.txt 2>&1
docker rm -f plasmod-t75 >nul 2>&1
goto :eof
