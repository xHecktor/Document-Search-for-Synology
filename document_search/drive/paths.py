"""Explicit share-prefix mappings; local files first, SMB without query-time I/O."""

import ntpath
import os
import threading
from document_search import external
from dataclasses import dataclass
from enum import Enum
from pathlib import PureWindowsPath

from ..errors import ConfigurationError, deferred
from .metadata import ONLINE_ATTRIBUTES, FILE_ATTRIBUTE_PINNED, FILE_ATTRIBUTE_UNPINNED, metadata_realpath
from PySide6.QtCore import QObject


class PathsTexts(QObject):
    pass



def _parts(path: str) -> tuple[str, ...]:
    if not isinstance(path, str) or not path.startswith("/") or "\\" in path:
        raise ConfigurationError(lambda: PathsTexts.tr("Share paths must be absolute NAS paths with /."))
    parts = tuple(p for p in path.split("/") if p)
    for part in parts:
        stem = part.split(".", 1)[0].upper()
        if (
            part in (".", "..") or part.endswith((".", " "))
            or any(c in '<>:"|?*' or ord(c) < 32 for c in part)
            or stem in {"CON", "PRN", "AUX", "NUL"}
            or stem in {f"{base}{n}" for base in ("COM", "LPT") for n in range(1, 10)}
        ):
            raise ConfigurationError(lambda: PathsTexts.tr("The NAS path contains path parts that are not allowed on Windows."))
    return parts


@dataclass(frozen=True)
class PathMapping:
    share_prefix: str
    windows_root: str

    def __post_init__(self):
        _parts(self.share_prefix)
        if not isinstance(self.windows_root, str):
            raise ConfigurationError(lambda: PathsTexts.tr("The Windows destination must be an absolute path."))
        root = PureWindowsPath(self.windows_root)
        if (
            not root.is_absolute() or str(root).startswith(("\\\\?\\", "\\\\.\\"))
            or ".." in root.parts or any(ord(c) < 32 for c in self.windows_root)
        ):
            raise ConfigurationError(lambda: PathsTexts.tr("The Windows destination must be an absolute drive or UNC path."))

    def candidate(self, share_path: str) -> str | None:
        parts, prefix = _parts(share_path), _parts(self.share_prefix)
        if parts[:len(prefix)] != prefix:
            return None
        return str(PureWindowsPath(self.windows_root).joinpath(*parts[len(prefix):]))


class Availability(str, Enum):
    LOCAL = "local"
    PINNED = "pinned"  # Observed flag, not a verified Synology contract by itself.
    CACHED = "cached"
    ONLINE = "online"
    UNAVAILABLE = "unavailable"
    UNKNOWN = "unknown"
    REMOTE = "remote"  # SMB existence is deliberately not probed during search.


@dataclass(frozen=True)
class ResolvedPath:
    path: str
    is_local: bool
    availability: Availability | None = None
    smb_candidates: tuple = ()
    smb_verified: bool = False
    browser_verified: bool = False
    pin_strategy: str = "unverified"
    file_attributes: int | None = None
    drive_mapping: bool = False
    native_storage: object | None = None

    def __post_init__(self):
        if self.native_storage is not None and self.is_local and self.availability!=Availability.CACHED:
            kind,_=self.native_storage.classification()
            state={'local':Availability.LOCAL,'cloud_local':Availability.LOCAL,
                   'pinned':Availability.PINNED,'online':Availability.ONLINE}.get(kind,Availability.UNKNOWN)
            object.__setattr__(self,'availability',state)
            object.__setattr__(self,'file_attributes',self.native_storage.attributes)
        if (self.native_storage is None and self.is_local and self.availability != Availability.CACHED
                and type(self.file_attributes) is int and self.file_attributes & ONLINE_ATTRIBUTES):
            object.__setattr__(self, 'availability', Availability.ONLINE)
        if self.availability is None:
            object.__setattr__(self, "availability", Availability.LOCAL if self.is_local else Availability.REMOTE)

    @property
    def content_available(self):
        return self.is_local and self.availability in {Availability.LOCAL, Availability.PINNED, Availability.CACHED}

    @property
    def label(self):
        from ..storage_status import status_text
        return status_text(self)




def missing_mapping_text(share_path):
    """Message when a NAS share has no Windows folder (task 44 K3); translated when it is shown."""
    parts = [part for part in str(share_path).replace("\\", "/").split("/") if part]
    if not parts:
        return lambda: PathsTexts.tr(
            "No local mapping for this share. Assign the NAS share to a Windows folder under Settings → Storage locations.")
    #: %1: name of the NAS share
    return deferred(lambda: PathsTexts.tr(
        "No local mapping for the share “%1”. Assign the NAS share to a Windows folder under Settings → Storage locations."),
        parts[0])


class PathResolver:
    def __init__(self, local=(), smb=(), *, smb_fallback=False, exists=os.path.exists, canonicalize=None, stat=None, pin_strategy="unverified", native_reader=None, allow_mapping=None, root_probe=None):
        self.local = sorted(local, key=lambda m: len(_parts(m.share_prefix)), reverse=True)
        self.smb = sorted(smb, key=lambda m: len(_parts(m.share_prefix)), reverse=True)
        self.smb_fallback = True  # Only explicitly configured network mappings are used.
        self.exists = exists
        self.allow_mapping = allow_mapping
        from ..storage_status import PIN_STRATEGIES
        if pin_strategy not in PIN_STRATEGIES:
            raise ConfigurationError(lambda: PathsTexts.tr("Invalid strategy for the storage status."))
        self.pin_strategy = pin_strategy
        self.stat = stat
        self.native_reader=native_reader
        if self.native_reader is None and os.name=='nt' and stat is None and exists is os.path.exists:
            from .native_storage import NativeMetadataCache
            self.native_reader=NativeMetadataCache()
        # Runde nach 0461b (5): Wurzel (Laufwerk oder Freigabe) einmal je Abruf prüfen. Ohne eigene
        # Prüfung nur mit dem echten Dateisystem; erzeugte ``exists`` in Tests prüfen keine Wurzel.
        self.root_probe=root_probe if root_probe is not None else (
            os.path.exists if exists is os.path.exists and os.name=='nt' else None)
        self._root_lock=threading.Lock();self._root_state={}
        self.canonicalize=canonicalize or (
            lambda p:metadata_realpath(p,tag_lookup=self.native_reader.get if self.native_reader else None)
            if os.name=='nt' and exists is os.path.exists else p)

    def forget_unreachable(self):
        """Neu prüfen: bei der nächsten Suche und nach erfolgreichem „Verbinden“ (Runde nach 0461b, 5)."""
        with self._root_lock:self._root_state.clear()

    def unreachable_roots(self):
        with self._root_lock:return sorted(key for key,ok in self._root_state.items() if not ok)

    def root_reachable(self,path):
        """Ist die Wurzel von ``path`` (Laufwerk ``Z:`` oder ``\\\\nas.example\\Freigabe``) erreichbar?

        Ein Zugriff je Wurzel und Abruf; scheitert er, bekommen weitere Treffer dieser Freigabe ohne
        neuen Versuch keinen Weg über sie (Browser bzw. Download). Windows versucht bei jedem Zugriff
        auf ein gespeichertes, nicht verbundenes Laufwerk neu zu verbinden (0461b: rund 40 s je 100 Treffer).
        """
        if self.root_probe is None:return True
        drive=ntpath.splitdrive(path)[0]
        if not drive:return True
        key=drive.casefold()
        with self._root_lock:
            known=self._root_state.get(key)
        if known is not None:return known
        from ..search.route_diagnostics import part
        import time
        started=time.perf_counter()
        with part('freigabe_pruefen'):
            try:reachable=bool(self.root_probe(drive+'\\'))
            except (OSError,ValueError):reachable=False
        with self._root_lock:self._root_state[key]=reachable
        if not reachable:
            from ..diagnostics import event
            unc=drive.startswith('\\\\')
            event('storage_share_unreachable',freigabe='unc' if unc else 'laufwerk',letter='' if unc else drive.upper(),
                  elapsed_ms=round((time.perf_counter()-started)*1000,2))
        return reachable

    def invalidate_metadata(self):
        if self.native_reader:self.native_reader.invalidate()

    def _local_candidate_allowed(self,path):
        if path.startswith('\\\\'):return False
        if os.name=='nt':
            import ctypes
            drive=ntpath.splitdrive(path)[0]
            if drive and ctypes.windll.kernel32.GetDriveTypeW(drive+'\\')==4:return False
        return True

    def _local_evidence(self,path,*,refresh=False):
        if self.native_reader is None:
            state,flags=self._local_metadata(path)
            return state,flags,None
        if os.name=='nt':
            import ctypes
            drive=ntpath.splitdrive(path)[0]
            if drive and ctypes.windll.kernel32.GetDriveTypeW(drive+'\\')==4:
                return Availability.UNAVAILABLE,None,None
        try:
            canonical=self.canonicalize(path)
            if not self._local_candidate_allowed(canonical):return Availability.UNAVAILABLE,None,None
        except (OSError,ValueError):return Availability.UNAVAILABLE,None,None
        evidence=self.native_reader.get(canonical,refresh=refresh)
        kind,reason=evidence.classification()
        if reason in {'path_unavailable','handle_unavailable'}:
            return Availability.UNAVAILABLE,evidence.attributes,evidence
        state={'local':Availability.LOCAL,'cloud_local':Availability.LOCAL,
               'pinned':Availability.PINNED,'online':Availability.ONLINE}.get(kind,Availability.UNKNOWN)
        return state,evidence.attributes,evidence

    def _within(self, mapping, candidate):
        try:
            root = ntpath.normcase(ntpath.normpath(self.canonicalize(mapping.windows_root)))
            path = ntpath.normcase(ntpath.normpath(self.canonicalize(candidate)))
            root_drive, root_tail = ntpath.splitdrive(root)
            path_drive, path_tail = ntpath.splitdrive(path)
            root_tail = root_tail or '\\'
            return (root_drive == path_drive
                    and ntpath.commonpath([root_tail, path_tail or '\\']) == root_tail)
        except (ValueError, OSError):
            return False

    def _local_metadata(self, path):
        if self.stat is None and self.exists is not os.path.exists:
            return (Availability.LOCAL if self.exists(path) else Availability.UNAVAILABLE), None
        try:
            if os.name == "nt":
                import ctypes
                drive=ntpath.splitdrive(path)[0]
                if drive and ctypes.windll.kernel32.GetDriveTypeW(drive + "\\") == 4:
                    return Availability.UNAVAILABLE, None
            info = (self.stat or os.lstat)(self.canonicalize(path))
            raw_attributes = getattr(info, "st_file_attributes", None)
            attributes = raw_attributes if type(raw_attributes) is int else 0
            if attributes & ONLINE_ATTRIBUTES:
                return Availability.ONLINE, attributes
            if attributes & FILE_ATTRIBUTE_PINNED and not attributes & FILE_ATTRIBUTE_UNPINNED:
                return Availability.PINNED, attributes
            return Availability.LOCAL, getattr(info,"st_file_attributes",None)
        except (OSError, ValueError):
            return Availability.UNAVAILABLE, None

    def _local_availability(self,path):
        return self._local_metadata(path)[0]

    def resolve(self, share_path: str, *, refresh=False, include_smb=True) -> ResolvedPath | None:
        _parts(share_path)
        local = self.candidate_mappings(share_path, local=True)
        smb = self.candidate_mappings(share_path, local=False) if include_smb else ()
        smb_candidates = tuple(mapping.candidate(share_path) for mapping in smb)
        matches=[(len(_parts(m.share_prefix)),True,m) for m in local]
        matches += [(len(_parts(m.share_prefix)),False,m) for m in smb]
        depths=sorted({depth for depth,_,_ in matches},reverse=True)
        for depth in depths:
            deferred=None
            for _,local,mapping in sorted((m for m in matches if m[0]==depth),key=lambda m:not m[1]):
                candidate=mapping.candidate(share_path)
                if local:
                    from ..search.route_diagnostics import part  # Runde nach 0461b (3): nur messen
                    if not self.root_reachable(candidate):continue  # 0461b (5): vor jedem Zugriff
                    with part('laufwerkstyp'):allowed=self._local_candidate_allowed(candidate)
                    if not allowed:continue
                    with part('pfadpruefung'):inside=self._within(mapping,candidate)
                    if not inside:continue
                    with part('drive_client'):state,attributes,native=self._local_evidence(candidate,refresh=refresh)
                    if state==Availability.UNAVAILABLE:continue
                    route=ResolvedPath(candidate,True,state,smb_candidates=smb_candidates,pin_strategy=self.pin_strategy,file_attributes=attributes,drive_mapping=True,native_storage=native)
                    if route.content_available:return route
                    deferred=route
                else:return ResolvedPath(candidate,False,smb_candidates=smb_candidates)
            if deferred:return deferred
        return None

    def candidate_mappings(self, share_path, *, local):
        mappings = self.local if local else self.smb
        return tuple(mapping for mapping in mappings if mapping.candidate(share_path)
                     and (self.allow_mapping is None or self.allow_mapping(local, mapping)))

    def best_readable(self, share_path, *, allow_smb=True):
        """Pick hydrated Drive data, then a verified SMB path."""
        preferred = self.resolve(share_path, refresh=True, include_smb=False)
        if preferred and preferred.content_available:
            return preferred
        if allow_smb:
            for mapping in self.candidate_mappings(share_path, local=False):
                path = mapping.candidate(share_path)
                if self.root_reachable(path) and self.exists(path) and self._within(mapping, path):
                    return ResolvedPath(path, False, smb_verified=True)
        return None

    def validated(self, share_path: str):
        resolved = self.resolve(share_path,refresh=True)
        # Validation proves path boundaries, not permission for automatic
        # content reads. UNKNOWN stays explicit; previews/miniatures check
        # content_available, while an explicit parent-folder action stays safe.
        if resolved is None:
            from ..diagnostics import event

            mapped = any(mapping.candidate(share_path) is not None for mapping in self.local)
            state = "mapped_path_unavailable" if mapped else "missing_local_mapping"
            event("path_unavailable", state=state)
            if not mapped:
                # Auftrag 44 K3: gilt für jede Freigabe (auch „photo“), nicht nur für Synology Drive.
                raise ConfigurationError(missing_mapping_text(share_path))
            raise ConfigurationError(
                lambda: PathsTexts.tr("The Windows mapping entered cannot be used for this file. Check the destination folder and the NAS share under Settings → Storage locations. The file may be missing, or the safe path check may deny access.")
            )
        mappings = self.local if resolved.is_local else self.smb
        mapping = next((m for m in mappings if m.candidate(share_path) == resolved.path), None)
        exists = (self._local_evidence(resolved.path)[0] != Availability.UNAVAILABLE
                  if resolved.is_local else self.exists(resolved.path))
        if mapping is None or not exists or not self._within(mapping, resolved.path):
            raise ConfigurationError(lambda: PathsTexts.tr("The file is missing or lies outside the intended mapping."))
        if not resolved.is_local:
            from dataclasses import replace
            resolved = replace(resolved, smb_verified=True)
        return resolved, mapping

    def open(self, share_path: str, *, containing_folder=False, startfile=None, reveal=None):
        resolved, mapping = self.validated(share_path)
        path = ntpath.dirname(resolved.path) if containing_folder else resolved.path
        if not self._within(mapping, path):
            raise ConfigurationError(lambda: PathsTexts.tr("The containing folder lies outside the intended mapping."))
        if containing_folder and (reveal is not None or startfile is None):
            from .explorer import reveal_files
            try:
                external.reveal((resolved.path,), reveal)
            except OSError:
                raise ConfigurationError(lambda: PathsTexts.tr("Windows could not select the file in the folder.")) from None
            return resolved
        if startfile is None and not external.recording():
            if os.name != "nt":
                raise ConfigurationError(lambda: PathsTexts.tr("Files can only be opened on Windows."))
            startfile = None
        # Only an explicit user action reaches the shell. Windows/Drive may
        # hydrate the selected file; opening its parent never reads that file.
        try:
            external.open_file(path, startfile)
        except OSError:
            raise ConfigurationError(
                lambda: PathsTexts.tr("Windows could not open the file or folder. Check Synology Drive, the connection, permissions and the file mapping.")
            ) from None
        return resolved


def access_routes(path):
    """Only proven access routes; an unassigned or unprobed path stays unknown.

    Candidate SMB paths are kept independently of the preferred local path.
    Existence is deliberately not checked during search. Browser-only requires
    evidence both for browser access and for the absence of Windows candidates.
    """
    routes = set()
    if path is None:
        return frozenset()
    if path.content_available:
        routes.add("local")
    if path.is_local and path.availability == Availability.ONLINE:
        routes.add("online")
    if path.smb_verified:
        routes.add("smb")
    if path.browser_verified and not path.is_local and not path.smb_candidates and not path.path:
        routes.add("browser")
    return frozenset(routes)
