@echo off
setlocal EnableExtensions DisableDelayedExpansion

rem Only for this batch run and its child processes, not a global switch.
set "SDS_NO_PAUSE=1"

rem Belongs into scripts\testlauf in the repository. Derive the project directory
rem from the location of the script, not from the current working folder.
for %%D in ("%~dp0..\..") do set "SDS_SOURCE=%%~fD"

rem The plan folder can be given as the first argument.
rem Without an argument use the common acceptance folder.
set "SDS_PLAN_FOLDER="
if not "%~1"=="" for %%D in ("%~1") do set "SDS_PLAN_FOLDER=%%~fD"
if not defined SDS_PLAN_FOLDER if exist "%LOCALAPPDATA%\SynologyDocumentSearch\Abnahme\a01-search-dialogs.json" set "SDS_PLAN_FOLDER=%LOCALAPPDATA%\SynologyDocumentSearch\Abnahme"
if not defined SDS_PLAN_FOLDER if exist "%LOCALAPPDATA%\SynologyDocumentSearch\Abnahme\a01-suche-dialoge.json" set "SDS_PLAN_FOLDER=%LOCALAPPDATA%\SynologyDocumentSearch\Abnahme"

if not exist "%SDS_SOURCE%\start.cmd" (
  echo Error: start.cmd is missing in "%SDS_SOURCE%".
  exit /b 2
)
if not defined SDS_PLAN_FOLDER (
  echo Error: No test plan folder found.
  echo Searched in "%LOCALAPPDATA%\SynologyDocumentSearch\Abnahme".
  echo Or give the plan folder as the first argument.
  exit /b 2
)
rem Plan names. Packages from before the English names are still run with their own names.
set "SDS_PLANS=a01-search-dialogs a02-labels a03-negation-extension a04-negation-owner"
set "SDS_PLANS=%SDS_PLANS% a05-negation-rating a06-not-between a07-not-transferable a08-label-not-transferable"
set "SDS_PLANS=%SDS_PLANS% b01-universal-photo b02-drive-share-pdf b03-drive-share-image b04-drive-recycle-bin-multiple"
set "SDS_PLANS=%SDS_PLANS% c-view-cache d-storage-restart e-external-screenshots"
set "SDS_DOWNLOAD_PLANS=g01-drive-single-download g02-drive-multiple-download"
if not exist "%SDS_PLAN_FOLDER%\a01-search-dialogs.json" if exist "%SDS_PLAN_FOLDER%\a01-suche-dialoge.json" call :OLD_NAMES
for /f "tokens=1" %%P in ("%SDS_PLANS%") do if not exist "%SDS_PLAN_FOLDER%\%%P.json" (
  echo Error: JSON plans are missing in "%SDS_PLAN_FOLDER%".
  echo The JSON files must be in the given folder.
  exit /b 2
)

set "SDS_RUN_FOLDER=%SDS_PLAN_FOLDER%\reports\run-%RANDOM%%RANDOM%"
mkdir "%SDS_RUN_FOLDER%" 2>nul
if not exist "%SDS_RUN_FOLDER%" (
  echo Error: The report folder could not be created.
  exit /b 2
)
pushd "%SDS_SOURCE%" || (
  echo Error: Project folder not reachable: "%SDS_SOURCE%".
  exit /b 2
)

> "%SDS_RUN_FOLDER%\exitcodes.txt" echo Test plan: exit code
set /a SDS_FAILED=0
for %%P in (%SDS_PLANS%) do call :RUN %%P

rem Since 0.31: optional safe download checks. Old packages of 15 plans still run.
for %%P in (%SDS_DOWNLOAD_PLANS%) do if exist "%SDS_PLAN_FOLDER%\%%P.json" call :RUN %%P

popd
>> "%SDS_RUN_FOLDER%\exitcodes.txt" echo Failed test runs: %SDS_FAILED%
set "SDS_ZIP=%SDS_RUN_FOLDER%.zip"
powershell -NoProfile -NonInteractive -Command "$ErrorActionPreference = 'Stop'; Compress-Archive -LiteralPath $env:SDS_RUN_FOLDER -DestinationPath $env:SDS_ZIP"
set "SDS_ZIP_ERROR=%errorlevel%"
if not "%SDS_ZIP_ERROR%"=="0" echo [FAILED] The report ZIP could not be created.
echo.
echo Report folder: "%SDS_RUN_FOLDER%"
echo ZIP: "%SDS_ZIP%"
echo Failed test runs: %SDS_FAILED%
echo.
if %SDS_FAILED% GTR 0 exit /b 1
if not "%SDS_ZIP_ERROR%"=="0" exit /b 1
exit /b 0

:RUN
echo.
echo ===== TEST RUN %1 =====
call "%SDS_SOURCE%\start.cmd" --testlauf "%SDS_PLAN_FOLDER%\%1.json" --bericht "%SDS_RUN_FOLDER%\%1"
set "SDS_TEST_EXIT=%errorlevel%"
>> "%SDS_RUN_FOLDER%\exitcodes.txt" echo %1: %SDS_TEST_EXIT%
if not "%SDS_TEST_EXIT%"=="0" (
  echo [FAILED] %1: exit code %SDS_TEST_EXIT%. Check the report, if there is one, or why the run stopped.
  set /a SDS_FAILED+=1
) else (
  echo [OK] %1
)
exit /b 0

:OLD_NAMES
set "SDS_PLANS=a01-suche-dialoge a02-kennzeichnungen a03-negation-endung a04-negation-besitzer"
set "SDS_PLANS=%SDS_PLANS% a05-negation-bewertung a06-nicht-zwischen a07-nicht-uebertragbar a08-kennzeichnung-nicht-uebertragbar"
set "SDS_PLANS=%SDS_PLANS% b01-universal-foto b02-drive-freigabe-pdf b03-drive-freigabe-bild b04-laufwerk-papierkorb-mehrfach"
set "SDS_PLANS=%SDS_PLANS% c-ansicht-cache d-ablage-neustart e-extern-sichtbelege"
set "SDS_DOWNLOAD_PLANS=g01-drive-einzel-download g02-drive-mehrfach-download"
exit /b 0
