@echo off
rem Corre todas las pruebas automaticas. No toca inventario.db: cada prueba usa una base temporal.
cd /d "%~dp0"
"venv\Scripts\python.exe" -m unittest discover -s tests -t tests %*
if errorlevel 1 (
  echo.
  echo  ALGUNA PRUEBA FALLO. Revisa los mensajes de arriba.
) else (
  echo.
  echo  Todas las pruebas pasaron.
)
pause
