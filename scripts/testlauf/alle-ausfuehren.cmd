@echo off
setlocal EnableExtensions DisableDelayedExpansion

rem Nur fuer diesen Sammellauf und seine Kindprozesse, kein globaler Schalter.
set "SDS_TESTLAUF_OHNE_PAUSE=1"

rem Im Repository unter scripts\testlauf ablegen. Projektverzeichnis aus
rem dem Skriptstandort ableiten, nicht aus dem aktuellen Arbeitsordner.
for %%D in ("%~dp0..\..") do set "SDS_QUELLE=%%~fD"

rem Optional kann der Planordner als erstes Argument angegeben werden.
rem Ohne Argument den gemeinsamen Abnahmeordner verwenden.
set "SDS_PLANORDNER="
if not "%~1"=="" for %%D in ("%~1") do set "SDS_PLANORDNER=%%~fD"
if not defined SDS_PLANORDNER if exist "%LOCALAPPDATA%\SynologyDocumentSearch\Abnahme\a01-suche-dialoge.json" set "SDS_PLANORDNER=%LOCALAPPDATA%\SynologyDocumentSearch\Abnahme"

if not exist "%SDS_QUELLE%\start.cmd" (
  echo Fehler: start.cmd fehlt unter "%SDS_QUELLE%".
  exit /b 2
)
if not defined SDS_PLANORDNER (
  echo Fehler: Kein Testplanordner gefunden.
  echo Gesucht unter "%LOCALAPPDATA%\SynologyDocumentSearch\Abnahme".
  echo Alternativ den Planordner als erstes Argument angeben.
  exit /b 2
)
if not exist "%SDS_PLANORDNER%\a01-suche-dialoge.json" (
  echo Fehler: JSON-Plaene fehlen unter "%SDS_PLANORDNER%".
  echo Die JSON-Dateien muessen im angegebenen Ordner liegen.
  exit /b 2
)

set "SDS_LAUFORDNER=%SDS_PLANORDNER%\berichte\lauf-%RANDOM%%RANDOM%"
mkdir "%SDS_LAUFORDNER%" 2>nul
if not exist "%SDS_LAUFORDNER%" (
  echo Fehler: Berichtordner konnte nicht erstellt werden.
  exit /b 2
)
pushd "%SDS_QUELLE%" || (
  echo Fehler: Projektordner nicht erreichbar: "%SDS_QUELLE%".
  exit /b 2
)

> "%SDS_LAUFORDNER%\exitcodes.txt" echo Testplan: Exitcode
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

rem Ab 0.31: optionale neue sichere Download-Abnahmen. Alte 15er-Pakete bleiben lauffaehig.
if exist "%SDS_PLANORDNER%\g01-drive-einzel-download.json" call :LAUF g01-drive-einzel-download
if exist "%SDS_PLANORDNER%\g02-drive-mehrfach-download.json" call :LAUF g02-drive-mehrfach-download

popd
>> "%SDS_LAUFORDNER%\exitcodes.txt" echo Fehlgeschlagene Testlaeufe: %SDS_FEHLER%
set "SDS_ZIP=%SDS_LAUFORDNER%.zip"
powershell -NoProfile -NonInteractive -Command "$ErrorActionPreference = 'Stop'; Compress-Archive -LiteralPath $env:SDS_LAUFORDNER -DestinationPath $env:SDS_ZIP"
set "SDS_ZIP_FEHLER=%errorlevel%"
if not "%SDS_ZIP_FEHLER%"=="0" echo [FEHLER] Bericht-ZIP konnte nicht erstellt werden.
echo.
echo Berichtordner: "%SDS_LAUFORDNER%"
echo ZIP: "%SDS_ZIP%"
echo Fehlgeschlagene Testlaeufe: %SDS_FEHLER%
echo.
if %SDS_FEHLER% GTR 0 exit /b 1
if not "%SDS_ZIP_FEHLER%"=="0" exit /b 1
exit /b 0

:LAUF
echo.
echo ===== TESTLAUF %1 =====
call "%SDS_QUELLE%\start.cmd" --testlauf "%SDS_PLANORDNER%\%1.json" --bericht "%SDS_LAUFORDNER%\%1"
set "SDS_TEST_EXIT=%errorlevel%"
>> "%SDS_LAUFORDNER%\exitcodes.txt" echo %1: %SDS_TEST_EXIT%
if not "%SDS_TEST_EXIT%"=="0" (
  echo [FEHLER] %1: Exitcode %SDS_TEST_EXIT%. Bericht trotzdem erzeugt oder Abbruchgrund pruefen.
  set /a SDS_FEHLER+=1
) else (
  echo [OK] %1
)
exit /b 0
