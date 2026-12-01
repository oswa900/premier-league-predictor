@echo off
rem Abre Vispera con doble clic. Este archivo no lleva acentos: la consola podria leerlos mal.
title Vispera
cd /d "%~dp0src"
if not exist "..\.venv\Scripts\python.exe" (
    echo Falta instalar el proyecto. Sigue los pasos de README.md.
    pause
    exit /b 1
)
"..\.venv\Scripts\python.exe" -X utf8 -m plp serve --open
if errorlevel 1 pause
