@echo off
title SMART Validation - Servidor Local
cd /d "C:\Users\fjbon\OneDrive\Escritorio\SMART Validation\SMART_Validation"

echo =============================================
echo  SMART Validation - Servidor de desarrollo
echo =============================================
echo.

:: Cerrar instancia previa
echo  Cerrando instancia previa...
for /f "tokens=5" %%a in ('netstat -ano 2^>nul ^| findstr ":11294 " ^| findstr LISTENING') do (
    taskkill /PID %%a /F >nul 2>nul
)
ping -n 3 127.0.0.1 >nul

:: Variables de entorno
set ALLOW_NO_AUTH=true
set AUTH_SECRET_KEY=
set DATA_DIR=C:\Users\fjbon\OneDrive\Escritorio\SMART Validation\data
set FIRMAS_BASE_URL=http://localhost:8090
set BRIDGE_API_KEY=dev-bridge-key-local-no-usar-en-produccion

:: El motor de análisis vive dentro del servidor: no hay nada más que arrancar.

:: ── Browser ────────────────────────────────────────────────────────────────
set CHROME_PROFILE=%LOCALAPPDATA%\SmartValidation\ChromeProfile
start /b powershell -NoProfile -WindowStyle Hidden -Command "$url='http://localhost:11294'; $prof='%CHROME_PROFILE%'; Start-Sleep 5; $paths=@('C:\Program Files\Google\Chrome\Application\chrome.exe','C:\Program Files (x86)\Google\Chrome\Application\chrome.exe',\"$env:LOCALAPPDATA\Google\Chrome\Application\chrome.exe\"); $c=''; foreach($p in $paths){if(Test-Path $p){$c=$p;break}}; if($c){Start-Process $c \"--app=$url --user-data-dir=\`\"$prof\`\" --no-first-run\"}else{Start-Process $url}"

echo  Servidor principal en http://localhost:11294
echo  (browser abre en ~5 segundos)
echo.
echo  Ctrl+C o cerrar ventana para detener el servidor.
echo.

:: ── Servidor principal (puerto 11294) — bloquea hasta Ctrl+C ──────────────
".venv\Scripts\python.exe" server.py 11294

echo.
echo  Servidor detenido.
pause
