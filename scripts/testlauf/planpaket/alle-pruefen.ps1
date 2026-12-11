param(
    [string]$Werte = (Join-Path $env:LOCALAPPDATA 'SynologyDocumentSearch\Abnahme\werte.privat.json'),
    [string]$Ziel = (Join-Path $env:LOCALAPPDATA 'SynologyDocumentSearch\Abnahme\generiert'),
    [string]$DriveAuswahlplan = (Join-Path $env:LOCALAPPDATA 'SynologyDocumentSearch\Abnahme\phase2\labor-d-auswahl.privat.json'),
    [switch]$ExterneAktionen,
    [switch]$MitModultests
)

$ErrorActionPreference = 'Stop'
$projekt = (Resolve-Path (Join-Path $PSScriptRoot '..\..\..')).Path
$render = Join-Path $PSScriptRoot 'render_plans.py'
$runner = Join-Path $projekt 'scripts\testlauf\alle-ausfuehren.cmd'

if (-not (Test-Path -LiteralPath $runner)) {
    throw "Sammelstarter fehlt: $runner"
}
if (-not (Test-Path -LiteralPath $Werte)) {
    throw "Private Wertedatei fehlt: $Werte"
}

$argumente = @($render, '--values', $Werte, '--output', $Ziel)
if ($ExterneAktionen) { $argumente += '--allow-external' }
if (Test-Path -LiteralPath $DriveAuswahlplan -PathType Leaf) {
    $argumente += @('--drive-selection-plan', $DriveAuswahlplan)
} else {
    Write-Warning 'Kein privater Phase-2-Drive-Auswahlplan vorhanden: B04/G02 nutzen alte Testreferenzen; deren Vorbedingungen sind nicht bestätigt.'
}
& py -3.12 @argumente
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }

$berichte = Join-Path $Ziel 'berichte'
$vorher = @()
if (Test-Path -LiteralPath $berichte) {
    $vorher = @(Get-ChildItem -LiteralPath $berichte -Directory | ForEach-Object { $_.Name })
}

& $runner $Ziel
$laufExitcode = $LASTEXITCODE

$neu = @()
if (Test-Path -LiteralPath $berichte) {
    $neu = @(Get-ChildItem -LiteralPath $berichte -Directory | Where-Object { $vorher -notcontains $_.Name })
}
$berichtExitcode = 1
if ($neu.Count -eq 1) {
    & py -3.12 (Join-Path $PSScriptRoot 'pruefe_berichte.py') --berichte $neu[0].FullName
    $berichtExitcode = $LASTEXITCODE
} else {
    Write-Error 'Neuer Berichtordner konnte nicht eindeutig erkannt werden.' -ErrorAction Continue
}

$modulExitcode = 0
if ($MitModultests) {
    & (Join-Path $PSScriptRoot 'technikpruefung.ps1')
    $modulExitcode = $LASTEXITCODE
}

if ($laufExitcode -ne 0 -or $berichtExitcode -ne 0 -or $modulExitcode -ne 0) { exit 1 }
exit 0
