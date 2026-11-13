@echo off
rem Crea una licencia para un cliente. Solo funciona en la PC que tiene la clave privada (carpeta privado).
cd /d "%~dp0.."
"venv\Scripts\python.exe" herramientas\generar_licencia.py
