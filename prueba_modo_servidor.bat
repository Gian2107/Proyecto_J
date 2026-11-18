@echo off
rem Prueba el modo servidor como en el servidor de una empresa: instala, revisa, simula una caida y deja un informe.
echo Probando el modo servidor... Windows te pedira permiso: responde Si. Tarda unos minutos.
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0herramientas\prueba_modo_servidor.ps1"
