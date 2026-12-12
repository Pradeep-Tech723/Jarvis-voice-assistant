@echo off
cd /d "%~dp0"
python --version || (echo Install Python 3.10-3.12 from python.org and tick "Add to PATH" & pause & exit /b 1)
if not exist ".venv\Scripts\python.exe" python -m venv .venv || (pause & exit /b 1)
".venv\Scripts\python.exe" -m pip install --upgrade pip
".venv\Scripts\python.exe" -m pip install -r requirements.txt || (echo Install failed. & pause & exit /b 1)
if not exist "%USERPROFILE%\.openjarvis" mkdir "%USERPROFILE%\.openjarvis"
if exist "%USERPROFILE%\.openjarvis\free.key" goto done
set "KEY="
set /p KEY=Paste your Groq API key (or press Enter to skip): 
if defined KEY >"%USERPROFILE%\.openjarvis\free.key" echo %KEY%
:done
echo.
echo Setup finished. Double-click start.bat
pause
