param(
    [Alias('Werte')]
    [string]$Values = (Join-Path $env:LOCALAPPDATA 'SynologyDocumentSearch\Abnahme\values.private.json'),
    [Alias('Ziel')]
    [string]$Target = (Join-Path $env:LOCALAPPDATA 'SynologyDocumentSearch\Abnahme\generated'),
    [Alias('DriveAuswahlplan')]
    [string]$DriveSelectionPlan = (Join-Path $env:LOCALAPPDATA 'SynologyDocumentSearch\Abnahme\phase2\labor-d-auswahl.privat.json'),
    [Alias('ExterneAktionen')]
    [switch]$ExternalActions,
    [Alias('MitModultests')]
    [switch]$WithModuleTests
)

$ErrorActionPreference = 'Stop'
$project = (Resolve-Path (Join-Path $PSScriptRoot '..\..\..')).Path
$render = Join-Path $PSScriptRoot 'render_plans.py'
$runner = Join-Path $project 'scripts\test_run\run-all.cmd'

if (-not (Test-Path -LiteralPath $runner)) {
    throw "Batch starter missing: $runner"
}
# Values files from before the English names stay usable.
if (-not (Test-Path -LiteralPath $Values)) {
    $oldValues = Join-Path (Split-Path -Parent $Values) 'werte.privat.json'
    if (Test-Path -LiteralPath $oldValues) { $Values = $oldValues }
}
if (-not (Test-Path -LiteralPath $Values)) {
    throw "Private values file missing: $Values"
}

$arguments = @($render, '--values', $Values, '--output', $Target)
if ($ExternalActions) { $arguments += '--allow-external' }
if (Test-Path -LiteralPath $DriveSelectionPlan -PathType Leaf) {
    $arguments += @('--drive-selection-plan', $DriveSelectionPlan)
} else {
    Write-Warning 'No private phase 2 Drive selection plan found: B04/G02 use old test references; their preconditions are not confirmed.'
}
& py -3.12 @arguments
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }

$reports = Join-Path $Target 'reports'
$before = @()
if (Test-Path -LiteralPath $reports) {
    $before = @(Get-ChildItem -LiteralPath $reports -Directory | ForEach-Object { $_.Name })
}

& $runner $Target
$runExitcode = $LASTEXITCODE

$new = @()
if (Test-Path -LiteralPath $reports) {
    $new = @(Get-ChildItem -LiteralPath $reports -Directory | Where-Object { $before -notcontains $_.Name })
}
$reportExitcode = 1
if ($new.Count -eq 1) {
    & py -3.12 (Join-Path $PSScriptRoot 'check_reports.py') --reports $new[0].FullName
    $reportExitcode = $LASTEXITCODE
} else {
    Write-Error 'The new report folder could not be identified clearly.' -ErrorAction Continue
}

$moduleExitcode = 0
if ($WithModuleTests) {
    & (Join-Path $PSScriptRoot 'technical-check.ps1')
    $moduleExitcode = $LASTEXITCODE
}

if ($runExitcode -ne 0 -or $reportExitcode -ne 0 -or $moduleExitcode -ne 0) { exit 1 }
exit 0
