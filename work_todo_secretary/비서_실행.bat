@echo off
set "PY=C:\Python314\pythonw.exe"
if not exist "%PY%" set "PY=pythonw"
start "" "%PY%" "%~dp0secretary.py"
