@echo off
setlocal EnableExtensions DisableDelayedExpansion

rem Only for this batch run and its child processes, not a global switch.
set "SDS_TESTLAUF_OHNE_PAUSE=1"

rem Belongs into scripts\testlauf in the repository. Derive the project directory
rem from the location of the script, not from the current working folder.
for %%D in ("%~dp0..\..") do set "SDS_QUELLE=%%~fD"

rem The plan folder can be given as the first argument.
rem Without an argument use the common acceptance folder.
set "SDS_PLANORDNER="
if not "%~1"=="" for %%D in ("%~1") do set "SDS_PLANORDNER=%%~fD"
if not defined SDS_PLANORDNER if exist "%LOCALAPPDATA%\SynologyDocumentSearch\Abnahme\a01-suche-dialoge.json" set "SDS_PLANORDNER=%LOCALAPPDATA%\SynologyDocumentSearch\Abnahme"

if not exist "%SDS_QUELLE%\start.cmd" (
  echo Error: start.cmd is missing in "%SDS_QUELLE%".
  exit /b 2
)
if not defined SDS_PLANORDNER (
  echo Error: No test plan folder found.
  echo Searched in "%LOCALAPPDATA%\SynologyDocumentSearch\Abnahme".
  echo Or give the plan folder as the first argument.
  exit /b 2
)
if not exist "%SDS_PLANORDNER%\a01-suche-dialoge.json" (
  echo Error: JSON plans are missing in "%SDS_PLANORDNER%".
  echo The JSON files must be in the given folder.
  exit /b 2
)

set "SDS_LAUFORDNER=%SDS_PLANORDNER%\berichte\lauf-%RANDOM%%RANDOM%"
mkdir "%SDS_LAUFORDNER%" 2>nul
if not exist "%SDS_LAUFORDNER%" (
  echo Error: The report folder could not be created.
  exit /b 2
)
pushd "%SDS_QUELLE%" || (
  echo Error: Project folder not reachable: "%SDS_QUELLE%".
  exit /b 2
)

> "%SDS_LAUFORDNER%\exitcodes.txt" echo Test plan: exit code
set /a SDS_FEHLER=0
for %%P in (
  a01-suche-dialoge
  a02-kennzeichnungen
  a03-negation-endung
  a04-negation-besitzer
  a05-negation-bewertung
  a06-nicht-zwischen
  a07-nicht-uebertragbar
  a08-kennzeichnung-nicht-uebertragbar
  b01-universal-foto
  b02-drive-freigabe-pdf
  b03-drive-freigabe-bild
  b04-laufwerk-papierkorb-mehrfach
  c-ansicht-cache
  d-ablage-neustart
  e-extern-sichtbelege
) do call :LAUF %%P

rem Since 0.31: optional safe download checks. Old packages of 15 plans still run.
if exist "%SDS_PLANORDNER%\g01-drive-einzel-download.json" call :LAUF g01-drive-einzel-download
if exist "%SDS_PLANORDNER%\g02-drive-mehrfach-download.json" call :LAUF g02-drive-mehrfach-download

popd
>> "%SDS_LAUFORDNER%\exitcodes.txt" echo Failed test runs: %SDS_FEHLER%
set "SDS_ZIP=%SDS_LAUFORDNER%.zip"
powershell -NoProfile -NonInteractive -Command "$ErrorActionPreference = 'Stop'; Compress-Archive -LiteralPath $env:SDS_LAUFORDNER -DestinationPath $env:SDS_ZIP"
set "SDS_ZIP_FEHLER=%errorlevel%"
if not "%SDS_ZIP_FEHLER%"=="0" echo [FAILED] The report ZIP could not be created.
echo.
echo Report folder: "%SDS_LAUFORDNER%"
echo ZIP: "%SDS_ZIP%"
echo Failed test runs: %SDS_FEHLER%
echo.
if %SDS_FEHLER% GTR 0 exit /b 1
if not "%SDS_ZIP_FEHLER%"=="0" exit /b 1
exit /b 0

:LAUF
echo.
echo ===== TEST RUN %1 =====
call "%SDS_QUELLE%\start.cmd" --testlauf "%SDS_PLANORDNER%\%1.json" --bericht "%SDS_LAUFORDNER%\%1"
set "SDS_TEST_EXIT=%errorlevel%"
>> "%SDS_LAUFORDNER%\exitcodes.txt" echo %1: %SDS_TEST_EXIT%
if not "%SDS_TEST_EXIT%"=="0" (
  echo [FAILED] %1: exit code %SDS_TEST_EXIT%. Check the report, if there is one, or why the run stopped.
  set /a SDS_FEHLER+=1
) else (
  echo [OK] %1
)
exit /b 0
