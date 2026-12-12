@echo off
rem Starts Jarvis hidden every time you sign in to Windows.
set "VBS=%APPDATA%\Microsoft\Windows\Start Menu\Programs\Startup\jarvis.vbs"
> "%VBS%" echo Set s = CreateObject("WScript.Shell")
>>"%VBS%" echo s.Run """%~dp0.venv\Scripts\pythonw.exe"" ""%~dp0jarvis_voice.py""", 0, False
echo Jarvis will start when you sign in. Log: %USERPROFILE%\.openjarvis\jarvis.log
pause
