@echo off
echo =======================================================
echo          AI Auto Editor Packaging Tool
echo =======================================================
echo.

echo [1/5] Checking PyInstaller...
python -c "import PyInstaller" 2>nul
if not errorlevel 1 goto pyinstalled
echo PyInstaller is not installed. Installing...
pip install pyinstaller
:pyinstalled
echo PyInstaller is ready.

echo.
echo [2/5] Cleaning old builds...
if exist build rmdir /s /q build
if exist dist rmdir /s /q dist

echo.
echo [3/5] Compiling main.py (video engine)...
pyinstaller --clean -y -F --icon=logo.ico main.py

echo.
echo [4/5] Compiling web_gui.py (Flask interface)...
pyinstaller --clean -y -D --icon=logo.ico --add-data "templates;templates" --add-data "config.template.yaml;." web_gui.py

echo.
echo [5/5] Copying main.exe to web_gui...
if not exist dist\main.exe goto buildfailed
copy dist\main.exe dist\web_gui\ > nul
echo Done copying main.exe.
goto buildsuccess

:buildfailed
echo Error: Compiling main.exe failed.
pause
exit
:buildsuccess

echo.
echo [6/6] Building Setup Installer...
set "ISCC_PATH=ISCC.exe"
if exist "C:\Program Files (x86)\Inno Setup 6\ISCC.exe" set "ISCC_PATH=C:\Program Files (x86)\Inno Setup 6\ISCC.exe"

"%ISCC_PATH%" setup.iss > nul 2>nul
if errorlevel 1 goto noinno
echo Success: Setup Installer generated.
goto finish

:noinno
echo.
echo [Notice] Inno Setup compiler not found on system PATH.
echo To generate the single-file installer (AIAutoEditor_Setup_v2.1.4.exe):
echo 1. Download and install Inno Setup 6: https://jrsoftware.org/isdl.php
echo 2. Right-click setup.iss in the project folder and click "Compile".
echo.
goto finish

:finish
echo =======================================================
echo                 Build Finished!
echo =======================================================
echo Packaged folder: dist\web_gui
if exist AIAutoEditor_Setup_v2.1.4.exe echo Setup Installer: AIAutoEditor_Setup_v2.1.4.exe
echo.
pause
