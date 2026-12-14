@echo off
setlocal
set "ROOT=%~dp0"
set "ROOT=%ROOT:~0,-1%"
cd /d "%ROOT%"
set "ST=logs\deep_sweep_status.txt"
set "DATA=%ROOT%\data\deep"
echo %date% %time% SWEEP START > "%ST%"
echo %date% %time% waiting for the raw-Knowhere run (plasmod-g2) to finish >> "%ST%"
:waitg2
for /f %%c in ('docker ps -q -f name^=plasmod-g2') do ( timeout /t 30 /nobreak >nul & goto waitg2 )
echo %date% %time% building plasmod:sweep >> "%ST%"
docker build -t plasmod:sweep -f "%ROOT%\poc\deep10m\Dockerfile.sweep" "%ROOT%\poc\deep10m" > logs\deep_sweep_build.txt 2>&1
if errorlevel 1 ( echo %date% %time% FAILED: sweep build, see logs\deep_sweep_build.txt >> "%ST%" & goto end )
echo %date% %time% running sweep: one 10M HNSW build, ef 96-256, batches of 500, L2NormSort off/on >> "%ST%"
docker run --rm --name plasmod-sweep -v "%DATA%:/data" -v "%ROOT%:/work" plasmod:sweep /src/bin/deepbench -batch-size 500 -out /work/results_deep_sweep.json > logs\deep_sweep_stdout.txt 2> logs\deep_sweep.txt
echo %date% %time% SWEEP DONE (exit %errorlevel%) >> "%ST%"
:end
type "%ST%"
echo Finished. You can close this window.
pause
