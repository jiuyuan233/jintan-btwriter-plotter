@echo off
chcp 65001 >nul
setlocal
cd /d "%~dp0"

REM 优先用 pythonw，避免黑框
where pythonw >nul 2>nul
if %errorlevel%==0 (
    start "" pythonw "scripts\writer_gui.py"
) else (
    where py >nul 2>nul
    if %errorlevel%==0 (
        start "" py "scripts\writer_gui.py"
    ) else (
        start "" python "scripts\writer_gui.py"
    )
)
