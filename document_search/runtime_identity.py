"""Safe code provenance; no executable paths, process IDs or remote URLs."""
from functools import lru_cache
from pathlib import Path
import re
import sys
from . import __version__


def _small(path,limit=1048576):
    if path.stat().st_size>limit:raise ValueError('Metadata file too large')
    return path.read_text(encoding='utf-8').strip()


@lru_cache(maxsize=1)
def runtime_identity():
    result=dict(version=__version__,herkunft='gepackt' if getattr(sys,'frozen',False) else 'Python-Quellcode',
                git_commit=None,lokale_aenderungen='nicht geprüft')
    if getattr(sys,'frozen',False):return dict(result)
    try:
        root=Path(__file__).resolve().parents[1];directory=root/'.git'
        if directory.is_file():
            pointer=_small(directory,4096)
            if not pointer.startswith('gitdir: '):return dict(result)
            directory=(root/pointer[8:]).resolve()
        head=_small(directory/'HEAD',4096)
        result['herkunft']='Git-Arbeitsbaum'
        if head.startswith('ref: '):
            ref=head[5:]
            if '..' in ref or not re.fullmatch(r'refs/[A-Za-z0-9_./-]+',ref):return dict(result)
            common=directory
            if (directory/'commondir').is_file():common=(directory/_small(directory/'commondir',4096)).resolve()
            for place in (directory,common):
                if (place/ref).is_file():head=_small(place/ref,4096);break
            else:
                for line in _small(common/'packed-refs').splitlines():
                    if line.endswith(' '+ref):head=line.split(' ',1)[0];break
        if re.fullmatch('[0-9a-f]{40,64}',head):result['git_commit']=head
    except (OSError,ValueError,UnicodeError):pass
    return dict(result)
