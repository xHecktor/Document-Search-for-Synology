"""One metadata-only storage status shared by every result presentation.

A ResolvedPath is evidence supplied by the I/O worker, never a request to probe
files from a delegate. A readable API hit proves only the NAS route; a missing
local mapping never proves a Windows cloud placeholder.
"""
from dataclasses import dataclass
from .drive.paths import Availability

PIN_STRATEGIES = frozenset({'unverified', 'attributes_verified', 'local_fallback'})


@dataclass(frozen=True)
class StorageStatus:
    icon: str
    text: str
    explanation: str
    kind: str = ""

    @property
    def tooltip(self):
        return self.text + '. ' + self.explanation


STATUSES = {
    'online_cloud': StorageStatus('online_cloud','Nur online','Nicht auf diesem PC; wird beim Öffnen geladen.'),
    'local_available': StorageStatus('local_available','Lokal','Auf diesem PC; Synology Drive kann den Platz wieder freigeben.'),
    'synology_pinned': StorageStatus('synology_pinned','Dauerhaft lokal','Auf diesem PC; bleibt dort.'),
    'smb_network': StorageStatus('smb_network','Netzwerkfreigabe','Über die Netzwerkfreigabe (SMB) erreichbar.'),
    'app_cache': StorageStatus('app_cache','Zwischenspeicher','Schreibgeschützte Kopie der App; Änderungen gehen nicht zurück zur NAS.'),
}
UNKNOWN=StorageStatus('','Unbekannt','Zustand nicht feststellbar.')
NAS_ONLY=StorageStatus('online_cloud',STATUSES['online_cloud'].text,STATUSES['online_cloud'].explanation,'nas_only')
LOCAL_FALLBACK=StorageStatus('synology_pinned',STATUSES['synology_pinned'].text,STATUSES['synology_pinned'].explanation,'local_fallback')


def api_readable(hit):
    # Auftrag 44 K5: Treffer nur aus Synology Photos liegen ebenso unter einem NAS-Pfad (File Station).
    return bool(hit is not None and hit.readable and hit.source in {'universal','drive','photos'} and hit.share_path.startswith('/'))


def storage_status(path,hit=None):
    if hit is not None and not hit.readable:return None
    if path is None:return NAS_ONLY if api_readable(hit) else None
    state=getattr(path,'availability',None)
    local=getattr(path,'is_local',state in {Availability.LOCAL,Availability.PINNED,Availability.CACHED,Availability.ONLINE})
    native=getattr(path,'native_storage',None)
    if native is not None and native.classification()[0]=='unknown':return None
    if local and state==Availability.CACHED:return STATUSES['app_cache']
    if not local and getattr(path,'smb_verified',False):return STATUSES['smb_network']
    if local and state==Availability.ONLINE:return STATUSES['online_cloud']
    if local and state in {Availability.LOCAL,Availability.PINNED}:
        if native is not None:
            kind,_=native.classification()
            if kind=='pinned':return STATUSES['synology_pinned'] if getattr(path,'drive_mapping',False) else LOCAL_FALLBACK
            if kind=='cloud_local':return STATUSES['local_available']
            if kind=='local':
                return LOCAL_FALLBACK
            return None
        from .drive.metadata import FILE_ATTRIBUTE_PINNED,FILE_ATTRIBUTE_UNPINNED,ONLINE_ATTRIBUTES
        flags=getattr(path,'file_attributes',None)
        if type(flags) is int and flags & FILE_ATTRIBUTE_PINNED and flags & FILE_ATTRIBUTE_UNPINNED:return None
        proven=(type(flags) is int and flags & FILE_ATTRIBUTE_PINNED and not flags & (FILE_ATTRIBUTE_UNPINNED|ONLINE_ATTRIBUTES) and getattr(path,'drive_mapping',False))
        if state==Availability.PINNED and getattr(path,'pin_strategy','unverified')=='attributes_verified' and proven:
            return STATUSES['synology_pinned']
        return LOCAL_FALLBACK
    if state==Availability.UNKNOWN:return None
    return NAS_ONLY if api_readable(hit) else None


def status_text(path,*,detailed=False,hit=None):
    status=storage_status(path,hit) or UNKNOWN
    return status.tooltip if detailed else status.text


def details_status_text(path,hit):
    status=storage_status(path,hit) or UNKNOWN
    if status.icon=='online_cloud':
        return status.text+(' · Platzhalter von Synology Drive' if status.kind!='nas_only' else ' · kein lokaler Ordner zugeordnet')
    return status.text


def storage_diagnosis(hit,path,*,mapping_configured=False):
    """Technical explanation only. Safe for logs and exported diagnostics."""
    from .drive.metadata import FILE_ATTRIBUTE_PINNED,FILE_ATTRIBUTE_UNPINNED
    status=storage_status(path,hit)
    flags=getattr(path,'file_attributes',None);flags=flags if type(flags) is int else None
    native=getattr(path,'native_storage',None)
    native_kind,native_reason=native.classification() if native else ('unknown','native_metadata_missing')
    semantic=status.kind or status.icon if status else 'unknown'
    pin=bool(flags is not None and flags & FILE_ATTRIBUTE_PINNED)
    unpin=bool(flags is not None and flags & FILE_ATTRIBUTE_UNPINNED)
    reason=(native_reason if native else 'pin_flags_conflict' if pin and unpin else
        'nas_only_mapped_path_unavailable' if semantic=='nas_only' and mapping_configured else
        'nas_only_no_local_route' if semantic=='nas_only' else
        'local_fallback_no_pin_claim' if semantic=='local_fallback' else
        'classified' if status else 'no_access_evidence')
    # A regular local file can also live inside an on-demand syncroot. Its
    # file metadata does not prove the synchronization mode of the folder.
    mode='on_demand' if native_kind in {'online','cloud_local','pinned'} else 'unknown'
    proven=bool(status and semantic=='synology_pinned')
    return dict(source=hit.source,quelle=hit.source,path_type=path.availability.value if path else 'nas_only' if semantic=='nas_only' else 'unknown',
        drive_mapping=bool(getattr(path,'drive_mapping',False) or mapping_configured),file_attributes=flags,
        local_content=bool(path and path.content_available),lokaler_weg_verifiziert=bool(path and path.content_available and path.availability!=Availability.CACHED),
        online_placeholder=bool(path and path.availability==Availability.ONLINE),
        synchronisationsmodus=mode,nachweis_methode='windows_native' if native else 'route_metadata',
        synchronisationsnachweis='native_cf_syncroot' if mode=='on_demand' else ('native_regular_directory' if flags is not None and flags & 0x10 else 'native_regular_file') if native_kind=='local' else 'unbestimmt',
        cloud_syncroot_verifiziert=native.syncroot_ok if native else None,api_lesbar=api_readable(hit),smb_verifiziert=bool(path and path.smb_verified),
        app_cache_gueltig=bool(path and path.availability==Availability.CACHED),
        pinned_flag=pin,unpinned_flag=unpin,pin_flags=dict(pinned=pin,unpinned=unpin),pin_strategy=getattr(path,'pin_strategy','unverified'),
        pin_proven=proven,status_id=status.icon if status else None,asset_id=status.icon if status else None,
        status_text=status.text if status else UNKNOWN.text,semantic_state=semantic,reason=reason,
        reparse_tag=native.reparse_tag if native else None,cloud_state=native.cloud_state if native else None,
        cloud_on_disk_bytes=native.on_disk_bytes if native else None,logical_size=native.logical_size if native else None,
        cloud_pin_state=native.pin_state if native else None,
        placeholder_mode=native.placeholder_mode if native else None,
        placeholder_mode_previous=native.placeholder_mode_previous if native else None,
        placeholder_mode_restored=native.placeholder_mode_restored if native else None,
        native_is_directory=bool(flags & 0x10) if flags is not None else None)


def storage_description(hit,path,*,mapping_configured=False):
    status=storage_status(path,hit)
    if status:return status.explanation
    reason=storage_diagnosis(hit,path,mapping_configured=mapping_configured)['reason']
    return {
        'pin_flags_conflict':'Windows meldet widersprüchliche Anheftungsmerkmale. Kein Speicherstatus wird behauptet.',
        'pin_state_inconsistent':'Pin-Attribut und Cloud-Status widersprechen sich. Die Metadaten werden erneut geprüft.',
        'native_metadata_timeout':'Windows hat die Metadaten nicht rechtzeitig geliefert. Es wird kein Dateiinhalt gelesen.',
        'native_workers_busy':'Die begrenzten Windows-Metadatenprüfungen laufen noch.',
        'cloud_api_unavailable':'Die Windows-Cloud-Metadaten sind nicht verfügbar. Der lokale Zustand bleibt unbestimmt.',
        'placeholder_visibility_unavailable':'Windows stellt die vollständige Platzhaltersicht für diese Prüfung nicht bereit. Der Speicherzustand bleibt unbestimmt.',
        'placeholder_visibility_failed':'Windows hat die vollständige Platzhaltersicht für diese Prüfung abgelehnt. Es wird kein lokaler oder angehefteter Zustand behauptet.',
        'placeholder_visibility_restore_failed':'Die Windows-Metadatenprüfung konnte nicht sauber abgeschlossen werden. Ihr Ergebnis wird nicht als Speicherstatus übernommen.',
        'cloud_context_inconsistent':'Windows liefert widersprüchliche lokale und Cloud-Merkmale. Anheftung und Verfügbarkeit sind daraus nicht zuverlässig bestimmbar.',
        'no_access_evidence':'Kein hinreichender Nachweis für einen lesbaren Zugriffsweg.',
    }.get(reason,'Die Windows-Metadaten belegen den Speicherzustand noch nicht eindeutig. Keine automatische Bereitstellung.')


def mapping_evidence(resolver,hit):
    from .errors import ConfigurationError
    mappings=getattr(resolver,'local',())
    if not isinstance(mappings,(tuple,list)):return False
    try:return any(m.candidate(hit.share_path) is not None for m in mappings)
    except ConfigurationError:return False


# UI choices and filters share the exact same evidence as badges and details.
AVAILABILITY_FILTERS=(
    ('Alle','all'),('Auf diesem PC','local'),
    (STATUSES['synology_pinned'].text,'synology_pinned'),
    (STATUSES['local_available'].text,'local_available'),
    (STATUSES['online_cloud'].text,'online'),
    (STATUSES['smb_network'].text,'smb'),
    (STATUSES['app_cache'].text,'app_cache'),(UNKNOWN.text,'unknown'),
)
AVAILABILITY_LABELS={key:label for label,key in AVAILABILITY_FILTERS}
AVAILABILITY_ICONS={'local':'synology_pinned','synology_pinned':'synology_pinned','local_available':'local_available','online':'online_cloud','smb':'smb_network','app_cache':'app_cache'}


def availability_text(selection):
    """One label formatter for scalar and multiple selected availability states."""
    values=selection if isinstance(selection,(tuple,list)) else (selection,)
    return ', '.join(AVAILABILITY_LABELS[key] for key in values)


def normalize_availability(value,local_only=False):
    from .errors import ConfigurationError
    if isinstance(value,(tuple,list)):
        values=tuple(dict.fromkeys(normalize_availability(item) for item in value))
        return "all" if not values or "all" in values else values
    if not isinstance(value,str) or type(local_only) is not bool:
        raise ConfigurationError('Ungültiger Verfügbarkeitsfilter.')
    # The former browser option described an access route, not a storage state.
    # Readable NAS-only hits need no separate browser-probe evidence.
    value='online' if value in {'browser','nas'} else value
    if value not in AVAILABILITY_LABELS:
        raise ConfigurationError('Ungültiger Verfügbarkeitsfilter.')
    if local_only:
        if value not in {'all','local'}:
            raise ConfigurationError('Widersprüchliche Verfügbarkeitsfilter. Verfügbarkeit einmal auswählen.')
        return 'local'
    return value


def matches_availability(value,hit,path):
    value=normalize_availability(value)
    if isinstance(value,tuple):return any(matches_availability(item,hit,path) for item in value)
    if value=='all':return True
    status=storage_status(path,hit)
    if status is None:return value=='unknown'
    semantic=status.kind or status.icon
    if value=='unknown':return False
    if value=='local':return semantic in {'local_available','synology_pinned','local_fallback'}
    if value=='online':return semantic in {'online_cloud','nas_only'}
    if value=='smb':return semantic=='smb_network'
    if value=='synology_pinned':return status.icon=='synology_pinned'
    return semantic==value
