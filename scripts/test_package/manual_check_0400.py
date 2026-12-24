"""Create only synthetic, local references for the 0.40.0 opening check.

Copy the resulting folder to an indexed NAS share with no local/SMB mapping.
This script never connects to a NAS and never overwrites existing files.
"""
import argparse
import os
from pathlib import Path

LARGE_BYTES=51_000_000
FOLDER='urlaub_nur_nas'
LARGE='urlaub_nur_nas_gross.txt'


def build(root, *, large_bytes=LARGE_BYTES):
    if type(large_bytes) is not int or large_bytes<1:raise ValueError('Positive Dateigröße erforderlich.')
    if str(root).startswith(('\\\\','//')):raise ValueError('Einen lokalen Ordner wählen.')
    if os.name=='nt':
        import ctypes
        if ctypes.windll.kernel32.GetDriveTypeW(str(Path(root).absolute().anchor))==4:
            raise ValueError('Einen lokalen Ordner wählen.')
    folder=Path(root)/FOLDER
    folder.mkdir(parents=True,exist_ok=True)
    content=b'Synthetischer Urlaubstest. Keine privaten Daten.\n'
    with (folder/LARGE).open('xb') as stream:
        block=content*20000
        remaining=large_bytes
        while remaining:
            part=block[:min(len(block),remaining)]
            stream.write(part);remaining-=len(part)
    with (folder/'urlaub_nur_nas_klein.txt').open('xb') as stream:stream.write(content)
    return folder


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('paket',type=Path,help='Lokaler Hauptordner des synthetischen Testpakets')
    args=parser.parse_args()
    print(build(args.paket))


if __name__=='__main__':main()
