@echo off
chcp 65001 >nul
setlocal
cd /d "%~dp0"

echo ============================================
echo   金干 BtWriter 写字机上位机 - 一键安装
echo ============================================
echo.

REM 1. 找 Python
where py >nul 2>nul
if %errorlevel%==0 (
    set "PY=py"
) else (
    where python >nul 2>nul
    if %errorlevel%==0 (
        set "PY=python"
    ) else (
        echo [错误] 没找到 Python。
        echo 请先安装 Python 3.9 或更高版本： https://www.python.org/downloads/
        echo 安装时务必勾选 "Add Python to PATH"。
        pause
        exit /b 1
    )
)

echo 使用 Python 命令: %PY%
%PY% --version
echo.

REM 2. 安装依赖
echo 正在安装依赖 (pyserial, pillow)...
%PY% -m pip install --upgrade pip >nul 2>nul
%PY% -m pip install -r requirements.txt
if %errorlevel% neq 0 (
    echo.
    echo [错误] 依赖安装失败。请检查网络，或尝试用管理员身份运行。
    pause
    exit /b 1
)

echo.
echo ============================================
echo   安装完成！双击 "启动.bat" 即可运行。
echo ============================================
pause
