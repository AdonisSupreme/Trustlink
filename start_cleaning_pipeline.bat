@echo off
echo Starting Trustlink cleaning pipeline...
echo.

REM Activate virtual environment
call trustlink\Scripts\activate.bat

REM Check if activation was successful
if %ERRORLEVEL% NEQ 0 (
    echo Failed to activate virtual environment
    pause
    exit /b 1
)

echo Virtual environment activated successfully
echo.

REM Pipeline execution
echo Running cleaning pipeline...
echo.
echo Press Ctrl+C to stop the pipeline
echo.

python cleanerr.py run

pause
