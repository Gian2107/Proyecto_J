@echo off
rem Demo en linea: app con datos de ejemplo y un link para enviar (no usa tus datos reales).
cd /d "%~dp0.."
title Inventario GVA - demo en linea (no cerrar mientras dure la demo)
"venv\Scripts\python.exe" herramientas\demo.py
pause
