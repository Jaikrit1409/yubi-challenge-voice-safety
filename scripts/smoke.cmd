@echo off
setlocal
"%~dp0..\.venv\Scripts\python.exe" -m voice_safety smoke
exit /b %errorlevel%
