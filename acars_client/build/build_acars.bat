@echo off
title Build PAC ACARS / PRA ACARS
cd /d "%~dp0"
set "ROOT=%~dp0..\.."
set "VERSION=1.4.6.1"

rem Which edition: "build_acars.bat" makes PAC ACARS; "build_acars.bat pra" makes PRA ACARS for Pagani Remote
rem Aviation (same app, PRA's name, logo, colours and website).
set "EDITION=pac"
if /i "%~1"=="pra" set "EDITION=pra"
if "%EDITION%"=="pra" goto :pra
set "APP_NAME=PAC ACARS"
set "FILE_BASE=PAC-ACARS"
set "APP_ICON=pac-acars.ico"
set "SCHEME=pacacars"
set "APP_ID={{0945C192-A719-4B31-A88D-929DE0688128}"
set "PUBLISHER=Pagani Air Cargo"
set "OUT=%ROOT%\static\downloads"
rem The airline's website, baked into the build so pilots don't have to type it.
if "%PAC_SITE%"=="" set "PAC_SITE=https://pac-va.com"
goto :edition_set
:pra
set "APP_NAME=PRA ACARS"
set "FILE_BASE=PRA-ACARS"
set "APP_ICON=pra-acars.ico"
set "SCHEME=praacars"
set "APP_ID={{6B1F3E2A-58C4-4D7B-9E21-3A7C5D0F8B14}"
set "PUBLISHER=Pagani Remote Aviation"
set "OUT=%~dp0out-pra"
if "%PAC_SITE%"=="" set "PAC_SITE=https://pra.pac-va.com"
:edition_set
if not exist "%OUT%" mkdir "%OUT%"
echo Edition: %APP_NAME%. Pilots' copies will point at: %PAC_SITE%
> "%ROOT%\acars_client\site_url.py" echo SITE = "%PAC_SITE%"
> "%ROOT%\acars_client\edition_build.py" echo KEY = "%EDITION%"

echo === %APP_NAME% %VERSION% build ===
if not exist "%ROOT%\.venv" (
  echo Setting up the Python environment...
  py -3 -m venv "%ROOT%\.venv" || python -m venv "%ROOT%\.venv"
)
set "PY=%ROOT%\.venv\Scripts\python.exe"
"%PY%" -m pip install --upgrade pip >nul
"%PY%" -m pip install -r "%ROOT%\requirements.txt" pyinstaller pywebview pystray pillow || goto :fail

echo.
echo === Packaging %APP_NAME%.exe ===
"%PY%" -m PyInstaller --noconfirm --clean --distpath dist --workpath work pac_acars.spec || goto :fail
echo Built: %~dp0dist\%APP_NAME%\%APP_NAME%.exe
copy /y "%ROOT%\acars_client\CHANGELOG.txt" "dist\%APP_NAME%\" >nul
copy /y "%ROOT%\acars_client\CHANGELOG.txt" "%OUT%\%FILE_BASE%-CHANGELOG.txt" >nul

echo.
echo === Portable zip ===
powershell -NoProfile -Command "Compress-Archive -Force -Path 'dist\%APP_NAME%\*' -DestinationPath '%OUT%\%FILE_BASE%-%VERSION%-portable.zip'" || goto :fail
echo Saved %OUT%\%FILE_BASE%-%VERSION%-portable.zip

echo.
echo === Installer ===
set "ISCC="
if exist "%ProgramFiles(x86)%\Inno Setup 6\ISCC.exe" set "ISCC=%ProgramFiles(x86)%\Inno Setup 6\ISCC.exe"
if exist "%ProgramFiles%\Inno Setup 6\ISCC.exe" set "ISCC=%ProgramFiles%\Inno Setup 6\ISCC.exe"
if exist "%LOCALAPPDATA%\Programs\Inno Setup 6\ISCC.exe" set "ISCC=%LOCALAPPDATA%\Programs\Inno Setup 6\ISCC.exe"
set "INSTALLER_MANIFEST_ARG="
if defined ISCC (
  "%ISCC%" /Q "/DAppName=%APP_NAME%" "/DAppIdValue=%APP_ID%" "/DPublisher=%PUBLISHER%" "/DFileBase=%FILE_BASE%" "/DAppIcon=%APP_ICON%" "/DScheme=%SCHEME%" installer.iss || goto :fail
  copy /y "Output\%FILE_BASE%-Setup-%VERSION%.exe" "%OUT%\" >nul || goto :fail
  set INSTALLER_MANIFEST_ARG="%OUT%\%FILE_BASE%-Setup-%VERSION%.exe"
  echo Saved %OUT%\%FILE_BASE%-Setup-%VERSION%.exe
) else (
  echo Inno Setup 6 isn't installed, so no installer was made. The portable zip works on its own.
  echo For the installer, get Inno Setup from https://jrsoftware.org/isdl.php and run this again.
)

echo.
if "%EDITION%"=="pra" (
  echo Done. PRA ACARS is in %OUT%. Upload the installer for PRA pilots (see BUILD.md, PRA edition^).
) else (
  "%PY%" windows_manifest.py "%OUT%\%FILE_BASE%-%VERSION%-portable.zip" %INSTALLER_MANIFEST_ARG% || goto :fail
  echo Done. The PAC website now offers the download on its ACARS page and in the handbook.
)
if not defined PAC_BUILD_NONINTERACTIVE pause
exit /b 0

:fail
echo.
echo Build failed. Scroll up for the error.
if not defined PAC_BUILD_NONINTERACTIVE pause
exit /b 1
