@echo off
rem Test mode: no server window, no password, this PC only
start "" pythonw "%~dp0main.py" --test
