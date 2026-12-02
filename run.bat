@echo off
setlocal
cd /d "%~dp0"

echo ====================================================
echo   Starting Mosaic Studio...
echo ====================================================

:: 1. Check Python 3.11 with py launcher
py -3.11 -c "import PySide6" >nul 2>nul
if %ERRORLEVEL% equ 0 (
    py -3.11 main.py %*
    goto :END
)

:: 2. Check local Python 3.11 path directly
if exist "%LOCALAPPDATA%\Programs\Python\Python311\python.exe" (
    "%LOCALAPPDATA%\Programs\Python\Python311\python.exe" main.py %*
    goto :END
)

:: 3. Check standard python command
python -c "import PySide6" >nul 2>nul
if %ERRORLEVEL% equ 0 (
    python main.py %*
    goto :END
)

:: 4. Fallback to py launcher
py -3 main.py %*
if %ERRORLEVEL% equ 0 goto :END

:: 5. Fallback to default python
python main.py %*
if %ERRORLEVEL% equ 0 goto :END

echo.
echo [ERROR] Failed to start Mosaic Studio.
echo Required libraries (PySide6) may not be installed.
echo Please run: pip install -r requirements.txt
pause

:END
endlocal
