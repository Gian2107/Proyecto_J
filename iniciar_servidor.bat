@echo off
rem Arranca el servidor del inventario. Dejar esta ventana abierta mientras se use la app.
cd /d "%~dp0"
title Inventario Jomatur (no cerrar)
echo.
echo  Inventario Jomatur
echo  ------------------
echo  En esta PC:          http://localhost:8000
for /f "usebackq delims=" %%i in (`powershell -NoProfile -Command "(Get-NetIPAddress -AddressFamily IPv4 -PrefixOrigin Dhcp,Manual -ErrorAction SilentlyContinue | Where-Object { $_.IPAddress -notlike '169.*' } | Select-Object -First 1).IPAddress"`) do echo  Desde los celulares: http://%%i:8000
echo.
echo  Para apagar el servidor cierra esta ventana.
echo.
"venv\Scripts\python.exe" -m uvicorn main:app --host 0.0.0.0 --port 8000
echo.
echo  El servidor se detuvo.
pause
