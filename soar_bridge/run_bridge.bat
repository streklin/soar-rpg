@echo off
echo Starting Soar Cognitive Architecture Bridge Server...
set SOAR_HOME=C:\Users\genef\Documents\SOAR\bin
set PATH=%SOAR_HOME%;%PATH%
set PYTHONPATH=%~dp0..;%PYTHONPATH%
python "%~dp0server.py" %*
pause
