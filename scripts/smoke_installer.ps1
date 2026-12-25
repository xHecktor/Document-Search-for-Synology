param([Parameter(Mandatory=$true)][string]$Installer, [string]$ReportDirectory, [string]$PreviousInstaller, [string]$PreviousVersion='0.14.1', [switch]$ReuseSyntheticFixture)
$ErrorActionPreference='Stop'
$existing='HKCU:\Software\Microsoft\Windows\CurrentVersion\Uninstall\{C370682C-27CD-4B9F-A625-BC0FB6EE7C72}_is1'
if (Test-Path -LiteralPath $existing) { throw 'Run this destructive install/uninstall smoke only in a clean test user or Windows Sandbox; an existing installation was found.' }
$desktopLink=Join-Path ([Environment]::GetFolderPath('DesktopDirectory')) 'Document Search for Synology.lnk'
if (Test-Path -LiteralPath $desktopLink) { throw 'An existing desktop shortcut would be replaced; use a clean sandbox.' }
$credentialTarget='SynologyDocumentSearch/InstallerTest/'+[guid]::NewGuid().ToString('N')
$taskRoot=if ($ReportDirectory) { $ReportDirectory } else { Join-Path $env:TEMP ('SDS-InstallerTest-Räume-'+[guid]::NewGuid()) }
New-Item -ItemType Directory -Path $taskRoot -Force | Out-Null
$installRoot=Join-Path $taskRoot 'Installed App'
# main.py's organization/application names select this real per-user location.
# Fixture creation refuses any existing data: this script requires a clean user.
$userData=Join-Path $env:LOCALAPPDATA 'SynologyDocumentSearch\Synology-Document-Search'
$fixturePython=(Get-Command python -ErrorAction Stop).Source
$fixtureScript=Join-Path $PSScriptRoot 'installer_state_fixture.py'
$fixtureAction=if ($ReuseSyntheticFixture) { 'verify' } else { 'create' }
& $fixturePython $fixtureScript $fixtureAction $userData
if ($LASTEXITCODE -ne 0) { throw 'Synthetic user-data fixture creation failed.' }
$settings=Join-Path $userData 'settings.json'
$targetName=[IO.Path]::GetFileName($Installer)
if ($targetName -notmatch '^Synology-Document-Search-(\d+\.\d+\.\d+)-Windows-x64\.exe$') { throw 'Unexpected target installer name.' }
$targetVersion=$Matches[1]
function Start-Exact([string]$File,[string[]]$Parameters) {
    $info=[Diagnostics.ProcessStartInfo]::new(); $info.FileName=$File; $info.UseShellExecute=$false
    if ($info.PSObject.Properties.Name -contains 'ArgumentList') {
        foreach ($item in $Parameters) { $info.ArgumentList.Add($item) }
    } else {
        # CRT argument quoting for Windows PowerShell 5.1; no command shell.
        $quoted=foreach ($item in $Parameters) {
            '"'+[regex]::Replace([regex]::Replace($item,'(\\*)"','$1$1\"'),'(\\+)$','$1$1')+'"'
        }
        $info.Arguments=$quoted -join ' '
    }
    $process=[Diagnostics.Process]::Start($info)
    if (-not $process.WaitForExit(180000)) { $process.Kill(); throw 'Installer smoke timed out.' }
    if ($process.ExitCode -ne 0) { throw "Installer/app exited with code $($process.ExitCode)." }
}
$env:QT_QPA_PLATFORM='offscreen'
$env:QT_QPA_FONTDIR=Join-Path $env:WINDIR 'Fonts'
$oldPath=$env:PATH
$executable=Join-Path $installRoot 'SynologyDocumentSearch.exe'
function Install-App([string]$Setup,[string]$LogName) {
    Start-Exact $Setup @('/VERYSILENT','/SUPPRESSMSGBOXES','/NORESTART','/SP-',('/DIR='+$installRoot),'/TASKS=desktopicon',('/LOG='+ (Join-Path $taskRoot ($LogName+'.log'))))
    if (-not (Test-Path -LiteralPath $executable)) { throw 'Installed executable missing.' }
}
function Verify-UserData {
    & $fixturePython $fixtureScript verify $userData
    if ($LASTEXITCODE -ne 0) { throw 'Settings, saved searches or diagnostic history changed.' }
}
function Uninstall-App([string]$LogName) {
    # Inno may allocate unins001.exe (or later) across component changes.
    # Use the installation's registered uninstaller, never a guessed filename.
    $command=(Get-ItemProperty -LiteralPath $existing -Name UninstallString).UninstallString
    if ($command -notmatch '^"([^"]+)"\s*$') { throw 'Unexpected registered uninstall command.' }
    $uninstaller=$Matches[1]
    if ([IO.Path]::GetDirectoryName($uninstaller) -ne $installRoot -or -not (Test-Path -LiteralPath $uninstaller)) { throw 'Registered uninstaller is missing or outside the test installation.' }
    Start-Exact $uninstaller @('/VERYSILENT','/SUPPRESSMSGBOXES','/NORESTART',('/LOG='+ (Join-Path $taskRoot ($LogName+'.log'))))
    # The original uninstaller can hand off to a temporary process.
    $deadline=[DateTime]::UtcNow.AddSeconds(30)
    while ((Test-Path -LiteralPath $existing) -or (Test-Path -LiteralPath $executable)) {
        if ([DateTime]::UtcNow -ge $deadline) { throw 'Uninstaller did not finish removing the test installation.' }
        Start-Sleep -Milliseconds 200
    }
}
function WebEngine-Files {
    $runtime=Join-Path $installRoot '_internal\PySide6'
    if (-not (Test-Path -LiteralPath $runtime)) { return @() }
    return @(Get-ChildItem $runtime -File -Recurse | Where-Object { $_.FullName.Substring($installRoot.Length) -match 'webengine|icudtl\.dat|v8_context_snapshot' } | ForEach-Object { $_.FullName })
}
function Run-Smoke([string]$Name,[string]$Expected,[string]$CredentialMode='') {
    $report=Join-Path $taskRoot ($Name+'.json')
    $arguments=@('--self-test','--self-test-report',$report,'--settings',$settings)
    if ($CredentialMode) { $arguments+=@('--credential-test-target',$credentialTarget,'--credential-test-mode',$CredentialMode) }
    try { Start-Exact $executable $arguments } catch {
        if (Test-Path -LiteralPath $report) {
            $failure=Get-Content -LiteralPath $report -Raw | ConvertFrom-Json
            throw "App self-test $Name failed: $($failure.failure_type): $($failure.reason)"
        }
        throw
    }
    $data=Get-Content -LiteralPath $report -Raw | ConvertFrom-Json
    if (-not $data.passed -or $data.nas_access -or $data.version -ne $Expected) { throw "Offline bundled-app smoke/version failed: $Name" }
    return $data
}
try {
    # Test a clean installation of the new release before the upgrade scenario.
    Install-App $Installer 'clean-install'
    $env:PATH=$env:SystemRoot+'\System32;'+$env:SystemRoot
    $clean=Run-Smoke 'clean-install' $targetVersion
    if ((WebEngine-Files).Count) { throw 'Installation unexpectedly includes Qt WebEngine files.' }
    Verify-UserData
    Uninstall-App 'clean-uninstall'
    if (Test-Path -LiteralPath $executable) { throw 'Clean-install uninstall left the executable.' }
    Verify-UserData
    $firstInstaller=if ($PreviousInstaller) { $PreviousInstaller } else { $Installer }
    Install-App $firstInstaller 'install'
    # The installed app and PDF child process must run without Python/Git on PATH.
    $env:PATH=$env:SystemRoot+'\System32;'+$env:SystemRoot
    $sourceVersion=if ($PreviousInstaller) { $PreviousVersion } else { $targetVersion }
    $data=Run-Smoke 'app-smoke' $sourceVersion 'write'
    if (-not (Test-Path -LiteralPath $desktopLink)) { throw 'Desktop shortcut missing.' }
    $startLink=Join-Path ([Environment]::GetFolderPath('Programs')) 'Document Search for Synology.lnk'
    if (-not (Test-Path -LiteralPath $startLink)) { throw 'Start menu shortcut missing.' }
    # Leftovers of the former optional developer component (until 0.17) must
    # disappear on update, whatever the previous installation contained.
    $runtime=Join-Path $installRoot '_internal\PySide6'
    $legacy=@('Qt6WebEngineCore.dll','QtWebEngineProcess.exe','resources\qtwebengine_resources.pak','resources\icudtl.dat','translations\qtwebengine_locales\de.pak','translations\qtwebengine_ca.qm','qml\QtWebEngine\ControlsDelegates\ToolTip.qml')
    foreach ($name in $legacy) {
        $path=Join-Path $runtime $name
        New-Item -ItemType Directory -Force -Path (Split-Path $path) | Out-Null
        Set-Content -LiteralPath $path -Value 'legacy' -Encoding ASCII
    }
    Install-App $Installer 'update'
    $updated=Run-Smoke 'after-update' $targetVersion 'read'
    $remaining=@(WebEngine-Files)
    if ($remaining.Count) {
        $names=($remaining | Select-Object -First 25 | ForEach-Object { $_.Substring($installRoot.Length+1) }) -join ', '
        throw "Update left $($remaining.Count) former WebEngine files: $names"
    }
    Verify-UserData
    $null=Run-Smoke 'credential-cleanup' $targetVersion 'delete'
    Uninstall-App 'final-uninstall'
    if (Test-Path -LiteralPath $executable) { throw 'Uninstall left the application executable.' }
    if ((Test-Path -LiteralPath $desktopLink) -or (Test-Path -LiteralPath $startLink)) { throw 'Uninstall left shortcuts.' }
    Verify-UserData
    $result=@{passed=$true;installed=$true;clean_install=$true;app_start=$true;python_on_path=$false;update_from_version=$data.version;update_to_version=$targetVersion;update_preserves_settings=$true;storage_mappings_preserved=$true;saved_searches_preserved=$true;diagnostic_history_preserved=$true;credential_manager_preserved=$true;legacy_webengine_removed=$true;shortcuts=$true;uninstalled=$true;nas_access=$false}
    $result | ConvertTo-Json | Set-Content -LiteralPath (Join-Path $taskRoot 'installer-smoke.json') -Encoding UTF8
    Write-Output ('::notice title=Installer acceptance::'+($result | ConvertTo-Json -Compress))
    Write-Output 'Windows installer smoke passed: install, offline app/PDF worker, update preserves settings, uninstall.'
} catch {
    $safe=$_.Exception.Message.Replace('%','%25').Replace("`r",'%0D').Replace("`n",'%0A')
    Write-Output ('::error title=Installer acceptance::'+$safe)
    throw
} finally { $env:PATH=$oldPath }
