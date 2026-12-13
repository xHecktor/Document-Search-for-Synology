"""One metadata-only storage status shared by every result presentation.

A ResolvedPath is evidence supplied by the I/O worker, never a request to probe
files from a delegate. A readable API hit proves only the NAS route; a missing
local mapping never proves a Windows cloud placeholder.
"""
from dataclasses import dataclass, replace
from collections.abc import Callable
from .drive.paths import Availability

from PySide6.QtCore import QObject


class StorageTexts(QObject):
    pass


PIN_STRATEGIES = frozenset({'unverified', 'attributes_verified', 'local_fallback'})


@dataclass(frozen=True)
class StorageStatus:
    icon: str
    _text: Callable[[], str]
    _explanation: Callable[[], str]
    kind: str = ""

    @property
    def text(self):
        return self._text()

    @property
    def explanation(self):
        return self._explanation()

    @property
    def tooltip(self):
        return self.text + '. ' + self.explanation


STATUSES = {
    'online_cloud': StorageStatus('online_cloud',lambda: StorageTexts.tr("Online only"),lambda: StorageTexts.tr("Not on this PC; downloads when opened.")),
    'local_available': StorageStatus('local_available',lambda: StorageTexts.tr("Local"),lambda: StorageTexts.tr("On this PC; Synology Drive can free up the space again.")),
    'synology_pinned': StorageStatus('synology_pinned',lambda: StorageTexts.tr("Always available locally"),lambda: StorageTexts.tr("On this PC; stays there.")),
    'smb_network': StorageStatus('smb_network',lambda: StorageTexts.tr("Network share"),lambda: StorageTexts.tr("Accessible through the network share (SMB).")),
    'app_cache': StorageStatus('app_cache',lambda: StorageTexts.tr("Cache"),lambda: StorageTexts.tr("Read-only app copy; changes are not sent back to the NAS.")),
}
UNKNOWN=StorageStatus('',lambda: StorageTexts.tr("Unknown"),lambda: StorageTexts.tr("Status could not be determined."))
NAS_ONLY = replace(STATUSES['online_cloud'], kind='nas_only')
LOCAL_FALLBACK = replace(STATUSES['synology_pinned'], kind='local_fallback')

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
        if status.kind == 'nas_only':
            return StorageTexts.tr("%1 · no local folder mapped").replace("%1", status.text)
        return StorageTexts.tr("%1 · Synology Drive placeholder").replace("%1", status.text)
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
        'pin_flags_conflict':StorageTexts.tr("Windows reports conflicting pin attributes. Storage status is undetermined."),
        'pin_state_inconsistent':StorageTexts.tr("The pin attribute conflicts with the cloud status. Metadata will be checked again."),
        'native_metadata_timeout':StorageTexts.tr("Windows did not return metadata in time. No file content is read."),
        'native_workers_busy':StorageTexts.tr("The limited Windows metadata checks are still running."),
        'cloud_api_unavailable':StorageTexts.tr("Windows cloud metadata is unavailable. The local status is undetermined."),
        'placeholder_visibility_unavailable':StorageTexts.tr("Windows does not provide full placeholder visibility for this check. Storage status is undetermined."),
        'placeholder_visibility_failed':StorageTexts.tr("Windows denied full placeholder visibility for this check. Local and pinned status are undetermined."),
        'placeholder_visibility_restore_failed':StorageTexts.tr("The Windows metadata check did not finish cleanly. Its result is not used as the storage status."),
        'cloud_context_inconsistent':StorageTexts.tr("Windows reports conflicting local and cloud attributes. Pinning and availability cannot be determined reliably."),
        'no_access_evidence':StorageTexts.tr("There is insufficient evidence of a readable access route."),
    }.get(reason,StorageTexts.tr("Windows metadata does not yet establish the storage status. Automatic download is disabled."))


def mapping_evidence(resolver,hit):
    from .errors import ConfigurationError
    mappings=getattr(resolver,'local',())
    if not isinstance(mappings,(tuple,list)):return False
    try:return any(m.candidate(hit.share_path) is not None for m in mappings)
    except ConfigurationError:return False


# UI choices and filters share the exact same evidence as badges and details.
AVAILABILITY_KEYS = frozenset({
    "all", "local", "synology_pinned", "local_available", "online", "smb", "app_cache", "unknown",
})


def availability_filters():
    return (
        (StorageTexts.tr("All"), 'all'), (StorageTexts.tr("On this PC"), 'local'),
        (STATUSES['synology_pinned'].text, 'synology_pinned'),
        (STATUSES['local_available'].text, 'local_available'),
        (STATUSES['online_cloud'].text, 'online'),
        (STATUSES['smb_network'].text, 'smb'),
        (STATUSES['app_cache'].text, 'app_cache'), (UNKNOWN.text, 'unknown'),
    )


def availability_labels():
    return {key: label for label, key in availability_filters()}


AVAILABILITY_ICONS={'local':'synology_pinned','synology_pinned':'synology_pinned','local_available':'local_available','online':'online_cloud','smb':'smb_network','app_cache':'app_cache'}


def availability_text(selection):
    """One label formatter for scalar and multiple selected availability states."""
    values=selection if isinstance(selection,(tuple,list)) else (selection,)
    labels = availability_labels()
    return ', '.join(labels[key] for key in values)


def normalize_availability(value,local_only=False):
    from .errors import ConfigurationError
    if isinstance(value,(tuple,list)):
        values=tuple(dict.fromkeys(normalize_availability(item) for item in value))
        return "all" if not values or "all" in values else values
    if not isinstance(value,str) or type(local_only) is not bool:
        raise ConfigurationError(StorageTexts.tr("Invalid availability filter."))
    # The former browser option described an access route, not a storage state.
    # Readable NAS-only hits need no separate browser-probe evidence.
    value='online' if value in {'browser','nas'} else value
    if value not in AVAILABILITY_KEYS:
        raise ConfigurationError(StorageTexts.tr("Invalid availability filter."))
    if local_only:
        if value not in {'all','local'}:
            raise ConfigurationError(StorageTexts.tr("Conflicting availability filters. Select availability once."))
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
