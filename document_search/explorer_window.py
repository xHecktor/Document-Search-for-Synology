"""Activate an existing Explorer folder without passing file names to diagnostics."""
import ntpath

def normal(path):
    from urllib.parse import unquote,urlsplit
    if path.lower().startswith('file:'):
        url=urlsplit(path);path=('//'+url.netloc if url.netloc else '')+unquote(url.path)
        if len(path)>3 and path[0]=='/' and path[2]==':':path=path[1:]
    return ntpath.normcase(ntpath.normpath(path))

def activate_folder(path,*,shell=None,user32=None):
    try:
        if shell is None:
            return activate_native(path)
        if user32 is None:
            import ctypes
            user32=ctypes.windll.user32
        for window in shell.Windows():
            try:
                if normal(window.Document.Folder.Self.Path)!=normal(str(path)):continue
                hwnd=int(window.HWND)
                user32.AllowSetForegroundWindow(-1)
                if user32.IsIconic(hwnd):user32.ShowWindow(hwnd,9)
                return bool(user32.SetForegroundWindow(hwnd))
            except Exception:continue
    except Exception:
        pass
    return False


def activate_native(path):
    # Use the existing PowerShell runtime; no optional COM Python dependency.
    import os
    from .powershell import run_powershell
    import ctypes
    # Foreground permission must be granted by the application, not its child.
    try:ctypes.windll.user32.AllowSetForegroundWindow(-1)
    except (AttributeError,OSError):pass
    script = r'''Add-Type -TypeDefinition @"
using System; using System.Runtime.InteropServices;
public class SDSForeground {
[DllImport("user32.dll")] public static extern bool IsIconic(IntPtr hwnd);
[DllImport("user32.dll")] public static extern bool ShowWindow(IntPtr hwnd,int cmd);
[DllImport("user32.dll")] public static extern bool SetForegroundWindow(IntPtr hwnd);
}
"@
$wanted=[IO.Path]::GetFullPath($env:SDS_EXPLORER_FOLDER).TrimEnd('\');
foreach($w in (New-Object -ComObject Shell.Application).Windows()) {
 try { $p=$w.Document.Folder.Self.Path;
 if ([IO.Path]::GetFullPath($p).TrimEnd('\') -ieq $wanted) {
 $h=[IntPtr]$w.HWND;
 if ([SDSForeground]::IsIconic($h)) {[void][SDSForeground]::ShowWindow($h,9)}
 if ([SDSForeground]::SetForegroundWindow($h)) {Write-Output 'activated';exit 0}
 }} catch {}
}
'''
    code,text,_=run_powershell(script,timeout=8,env={**os.environ,'SDS_EXPLORER_FOLDER':str(path)})
    activated=code==0 and text.strip()=='activated'
    from . import diagnostics
    diagnostics.event('explorer_activate',outcome='activated' if activated else 'fallback')
    return activated
