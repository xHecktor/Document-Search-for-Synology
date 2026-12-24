param()

# Synthetic regression tests, never a third-party installation or a NAS write.
$ErrorActionPreference = 'Stop'
$project = (Resolve-Path (Join-Path $PSScriptRoot '..\..\..')).Path
$runner = Join-Path $project 'scripts\run_tests.py'
$localPython = Join-Path $project '.venv\Scripts\python.exe'
if (-not (Test-Path -LiteralPath $runner)) { throw 'Test module starter missing.' }
$modules = @(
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
$failed = @()
try {
    $env:QT_QPA_PLATFORM = 'offscreen'
    $env:QT_STYLE_OVERRIDE = 'Fusion'
    Push-Location $project
    try {
        foreach ($test in $modules) {
            $env:SDS_TEST_PATTERN = $test
            Write-Output "=== Regression $test ==="
            if (Test-Path -LiteralPath $localPython) {
                & $localPython $runner
            } else {
                & py -3.12 $runner
            }
            if ($LASTEXITCODE -ne 0) { $failed += $test }
        }
    } finally {
        Pop-Location
    }
} finally {
    $env:SDS_TEST_PATTERN = $oldPattern
    $env:QT_QPA_PLATFORM = $oldQt
    $env:QT_STYLE_OVERRIDE = $oldStyle
}
Write-Output ("Regression: {0} modules, {1} failed." -f $modules.Count, $failed.Count)
if ($failed.Count -gt 0) {
    foreach ($item in $failed) { Write-Output "FAILED $item" }
    exit 1
}
exit 0
