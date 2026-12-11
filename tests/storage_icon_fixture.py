"""Synthetic rows for the visual storage contract and reproducible Qt captures."""
from document_search.drive.paths import Availability, ResolvedPath
from document_search.search.models import SearchHit
from document_search.drive.native_storage import NativeStorage


def storage_rows():
    routes = [
        ResolvedPath(r'X:\Drive\Beispiel 1.pdf', True, Availability.ONLINE),
        ResolvedPath(r'X:\Drive\Beispiel 2.pdf', True, Availability.LOCAL,native_storage=NativeStorage(attributes=0x420,path_attributes=0x420,reparse_tag=0x9000601a,logical_size=1024,cloud_state=9,syncroot_ok=True,standard_hresult=0,on_disk_bytes=1024,pin_state=0)),
        ResolvedPath(r'X:\Drive\Beispiel 3.pdf', True, Availability.PINNED, pin_strategy='attributes_verified',file_attributes=0x80000,drive_mapping=True),
        ResolvedPath('\\\\files.example.invalid\\Beispiele\\Beispiel 4.pdf', False, smb_verified=True),
        ResolvedPath(r'X:\Ablage\Beispiel 5.pdf', True, Availability.CACHED),
        ResolvedPath(r'X:\Drive\Unbekannt.pdf', True, Availability.UNKNOWN,native_storage=NativeStorage(error='synthetic_unknown')),
    ]
    names = ['Nur online', 'Lokal verfügbar', 'Dauerhaft lokal', 'Netzwerk', 'Unsere Ablage', 'Unbekannt']
    return [(SearchHit(f'{i+1}. {name}.pdf', f'/Beispiele/Beispiel {i+1}.pdf', '', False,
                      extension='pdf', size=1024, modified='2026-01-01',
                      snippets=('Synthetische Fundstelle im Beispieldokument.',),
                      source='drive' if i==5 else 'universal'), route) for i, (name, route) in enumerate(zip(names, routes))]
