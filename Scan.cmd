@echo off
setlocal
if exist "%~dp0DirtyUpdateAnalyzer.exe" (
    start "" "%~dp0DirtyUpdateAnalyzer.exe" "%~1" "%~2"
    exit /b 0
)
if "%~1"=="" (
    "%~dp0DirtTownUpdateAnalyzer.exe" update --open
) else if "%~2"=="" (
    "%~dp0DirtTownUpdateAnalyzer.exe" update --open --game "%~1"
) else (
    "%~dp0DirtTownUpdateAnalyzer.exe" update --open --game "%~1" --baseline "%~2"
)
if errorlevel 1 (
    pause
    exit /b 1
)
