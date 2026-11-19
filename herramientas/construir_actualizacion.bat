@echo off
rem Arma un paquete de actualizacion firmado para enviar a los clientes (queda en la carpeta dist).
cd /d "%~dp0.."
"venv\Scripts\python.exe" herramientas\construir_actualizacion.py
pause
