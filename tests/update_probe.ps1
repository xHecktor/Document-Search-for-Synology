# Throwaway diagnosis: the released version updates itself to this branch, as on a user's computer.
param([string]$Packages, [string]$Released = 'v0.47.0')
$ErrorActionPreference = 'Continue'
$t = $env:RUNNER_TEMP; $shots = "$t/shots"; New-Item -ItemType Directory -Force $shots | Out-Null
Add-Type -AssemblyName System.Windows.Forms, System.Drawing
Add-Type @'
using System; using System.Text; using System.Collections.Generic; using System.Runtime.InteropServices;
public class W { delegate bool P(IntPtr h, IntPtr l);
 [DllImport("user32")] static extern bool EnumWindows(P p, IntPtr l);
 [DllImport("user32")] static extern bool IsWindowVisible(IntPtr h);
 [DllImport("user32", CharSet=CharSet.Unicode)] static extern int GetWindowText(IntPtr h, StringBuilder s, int n);
 [DllImport("user32", CharSet=CharSet.Unicode)] static extern int GetClassName(IntPtr h, StringBuilder s, int n);
 [DllImport("user32")] static extern uint GetWindowThreadProcessId(IntPtr h, out uint p);
 public static string[] All() { var r = new List<string>(); EnumWindows((h, l) => { if (IsWindowVisible(h)) {
  var s = new StringBuilder(300); var c = new StringBuilder(300); uint p; GetWindowText(h, s, 300); GetClassName(h, c, 300); GetWindowThreadProcessId(h, out p);
  if (c.ToString().StartsWith("Qt")) r.Add(p + " | " + s + " | " + c); } return true; }, IntPtr.Zero); return r.ToArray(); } }
'@
function Shot($name) {
  $b = [System.Windows.Forms.Screen]::PrimaryScreen.Bounds; $i = New-Object System.Drawing.Bitmap $b.Width, $b.Height
  $g = [System.Drawing.Graphics]::FromImage($i); $g.CopyFromScreen($b.Location, [System.Drawing.Point]::Empty, $b.Size); $g.Dispose(); $i.Save("$shots/$name.png"); $i.Dispose() }
git config --global user.name probe; git config --global user.email probe@example.com
$new = (git rev-parse HEAD).Trim()
if ($Packages -eq 'unchanged') {
  # Same requirements.lock: no pip run, so the splash screen of the old version stays open for the new one.
  git checkout -q $Released -- requirements.lock; git commit -q -m 'probe: old lock'; $new = (git rev-parse HEAD).Trim()
}
git clone -q --bare . "$t/origin.git"
git -C "$t/origin.git" update-ref refs/heads/main "$Released^{commit}"
git -C "$t/origin.git" symbolic-ref HEAD refs/heads/main
git clone -q "$t/origin.git" "$t/app"
Set-Location "$t/app"
"installed: $(git log -1 --format='%h %s')"
cmd /c "start.cmd --no-update --prepare-only"
"prepare exit $LASTEXITCODE"
# Data of the released version that the new one takes over.
$data = "$env:LOCALAPPDATA"
function Run($name, $arguments, $seconds) {
  "=== $name"
  $env:SDS_TESTLAUF_OHNE_PAUSE = '1'
  $p = Start-Process cmd -ArgumentList '/c', "start.cmd $arguments > `"$shots/$name.txt`" 2>&1" -PassThru -WindowStyle Hidden
  $seen = @{}; $clock = [Diagnostics.Stopwatch]::StartNew(); $main = $false; $n = 0
  while ($clock.Elapsed.TotalSeconds -lt $seconds) {
    foreach ($w in [W]::All()) { if (-not $seen[$w]) { $seen[$w] = 1; $n++; "{0,6:n1} s  {1}" -f $clock.Elapsed.TotalSeconds, $w; Shot "$name-$n" } }
    if ($p.HasExited) { "start.cmd ended after $([int]$clock.Elapsed.TotalSeconds) s, exit $($p.ExitCode)"; break }
    Start-Sleep -Milliseconds 150
  }
  Shot "$name-end"; 'open at the end:'; [W]::All()
  Get-Content "$shots/$name.txt"
  Get-Process python, pythonw -ErrorAction SilentlyContinue | Where-Object { $_.Path -like "$t*" } | Stop-Process -Force
  Get-CimInstance Win32_Process | Where-Object { $_.CommandLine -like "*$($t.Split('\')[-1])*app*main.py*" } | ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }
  Start-Sleep 3
}
Run 'old' '--no-update' 40
Get-ChildItem $data -Recurse -File -Include *.json, *.ini, *.log -ErrorAction SilentlyContinue | Where-Object { $_.FullName -match 'ynology|SDS|Document' } | ForEach-Object { $_.FullName }
git -C "$t/origin.git" update-ref refs/heads/main $new
Run 'update' '--update' 240
"now: $(git log -1 --format='%h %s'); expected $new"
Run 'again' '--no-update' 40
Get-ChildItem $data -Recurse -File -Include *.json, *.ini, *.log -ErrorAction SilentlyContinue | Where-Object { $_.FullName -match 'ynology|SDS|Document' } | ForEach-Object { $_.FullName }
Get-ChildItem $data -Recurse -File -Filter *.log -ErrorAction SilentlyContinue | Where-Object { $_.FullName -match 'ynology|SDS|Document' } | ForEach-Object { "--- $($_.Name)"; Get-Content $_.FullName -Tail 60 }
exit 0
