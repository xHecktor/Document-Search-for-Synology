# This changes only the disposable native CI desktop, not Qt/test assertions.
$ErrorActionPreference='Stop'
if ($env:GITHUB_ACTIONS -ne 'true') { throw 'Display setup is restricted to the disposable GitHub Actions runner.' }
Add-Type -TypeDefinition @'
using System;
using System.Runtime.InteropServices;
public static class SdsCiDisplay {
    [StructLayout(LayoutKind.Sequential, CharSet=CharSet.Unicode)]
    public struct Mode {
        [MarshalAs(UnmanagedType.ByValTStr, SizeConst=32)] public string device;
        public ushort spec, driver, size, extra;
        public uint fields;
        public int x, y;
        public uint orientation, fixedOutput;
        public short color, duplex, yResolution, ttOption, collate;
        [MarshalAs(UnmanagedType.ByValTStr, SizeConst=32)] public string form;
        public ushort logPixels;
        public uint bitsPerPixel, width, height, flags, frequency;
        public uint icmMethod, icmIntent, mediaType, ditherType, reserved1, reserved2, panningWidth, panningHeight;
    }
    [DllImport("user32.dll", CharSet=CharSet.Unicode)]
    private static extern bool EnumDisplaySettings(string device, int index, ref Mode mode);
    [DllImport("user32.dll", CharSet=CharSet.Unicode)]
    private static extern int ChangeDisplaySettings(ref Mode mode, uint flags);
    public static string Configure() {
        Mode mode=new Mode();
        mode.size=(ushort)Marshal.SizeOf(typeof(Mode));
        if (!EnumDisplaySettings(null, -1, ref mode)) throw new InvalidOperationException("Cannot read native display mode");
        string before=mode.width+"x"+mode.height;
        if (mode.width!=1920 || mode.height!=1080) {
            mode.width=1920; mode.height=1080;
            mode.fields=0x00080000 | 0x00100000; // DM_PELSWIDTH | DM_PELSHEIGHT
            int result=ChangeDisplaySettings(ref mode, 0); // temporary; no registry update
            if (result!=0) throw new InvalidOperationException("Cannot set 1920x1080: "+result);
        }
        mode.size=(ushort)Marshal.SizeOf(typeof(Mode));
        if (!EnumDisplaySettings(null, -1, ref mode) || mode.width!=1920 || mode.height!=1080)
            throw new InvalidOperationException("Native display did not confirm 1920x1080");
        return before+" -> "+mode.width+"x"+mode.height;
    }
}
'@
Write-Output ('::notice title=Native CI-Anzeige::'+[SdsCiDisplay]::Configure())
