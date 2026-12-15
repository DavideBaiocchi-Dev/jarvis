@echo off
rem Avvia Jarvis come amministratore: i programmi che apre ereditano i permessi
rem (niente prompt UAC per Gestione attivita e simili). Windows chiede conferma una volta, qui.

net session >nul 2>&1
if errorlevel 1 (
    powershell -NoProfile -Command "Start-Process -FilePath '%~f0' -Verb RunAs"
    exit /b
)

cd /d "%~dp0"
title Jarvis
".venv\Scripts\python.exe" main.py %*
pause
