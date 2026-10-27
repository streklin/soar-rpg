@echo off
echo Starting Soar Cognitive Architecture Bridge Server...
set PYTHONPATH=%~dp0..;%PYTHONPATH%
python "%~dp0server.py"
pause
