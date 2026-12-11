param()

# Synthetic regression tests, never a third-party installation or a NAS write.
$ErrorActionPreference = 'Stop'
$projekt = (Resolve-Path (Join-Path $PSScriptRoot '..\..\..')).Path
$runner = Join-Path $projekt 'scripts\run_tests.py'
$lokalPython = Join-Path $projekt '.venv\Scripts\python.exe'
if (-not (Test-Path -LiteralPath $runner)) { throw 'Testmodul-Starter fehlt.' }
$module = @(
    'test_downloads.py',
    'test_download_ui.py',
    'test_transfers_ui.py',
    'test_native_counts.py',
    'test_native_counts_ui.py',
    'test_program_updates_0282.py',
    'test_installer_updates.py',
    'test_optional_office.py',
    'test_optional_office_ui.py',
    'test_optional_ocr.py',
    'test_optional_ocr_runtime.py',
    'test_optional_ocr_ui.py',
    'test_setup_extras.py',
    'test_setup_extras_entrypoints.py'
)

$oldPattern = $env:SDS_TEST_PATTERN
$oldQt = $env:QT_QPA_PLATFORM
$oldStyle = $env:QT_STYLE_OVERRIDE
$fehler = @()
try {
    $env:QT_QPA_PLATFORM = 'offscreen'
    $env:QT_STYLE_OVERRIDE = 'Fusion'
    Push-Location $projekt
    try {
        foreach ($test in $module) {
            $env:SDS_TEST_PATTERN = $test
            Write-Output "=== Regression $test ==="
            if (Test-Path -LiteralPath $lokalPython) {
                & $lokalPython $runner
            } else {
                & py -3.12 $runner
            }
            if ($LASTEXITCODE -ne 0) { $fehler += $test }
        }
    } finally {
        Pop-Location
    }
} finally {
    $env:SDS_TEST_PATTERN = $oldPattern
    $env:QT_QPA_PLATFORM = $oldQt
    $env:QT_STYLE_OVERRIDE = $oldStyle
}
Write-Output ("Regression: {0} Module, {1} fehlgeschlagen." -f $module.Count, $fehler.Count)
if ($fehler.Count -gt 0) {
    foreach ($item in $fehler) { Write-Output "FEHLER $item" }
    exit 1
}
exit 0
