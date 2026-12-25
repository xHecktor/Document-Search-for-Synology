"""Owner-only reusable downloaded copies. This is not a search index."""
from contextlib import contextmanager
from dataclasses import dataclass
import hashlib
import json
import math
import secrets
import os
from pathlib import Path
import re
import shutil
import stat
import tempfile
import threading
import time
from .config.accounts import account_id as account_scope  # noqa: F401 (used by other modules)
from .config.legacy_names import DOWNLOAD_MARKERS
from .config.settings import MEGABYTE
from .errors import ConfigurationError, UserCancelled, ProtocolError
from .download_lock import entry_lock, unsafe
from .ocr.private_temp import protect_directory
from PySide6.QtCore import QObject


class DownloadsTexts(QObject):
    pass


# Manifest of a cached copy; no NAS file gets a name with this prefix (``safe_name``).
MARKER = '.sds-entry.json'


def destination_folder(config, selected=None):
    """Resolve the explicit destination before reading or downloading content."""
    if selected is not None:
        return Path(selected)
    mode = getattr(config, 'download_destination', 'folder' if config.download_directory else 'windows')
    if mode == 'ask':
        raise ConfigurationError(lambda: DownloadsTexts.tr("First choose the download folder."))
    if mode == 'folder':
        if not config.download_directory:
            raise ConfigurationError(lambda: DownloadsTexts.tr("First choose a fixed download folder."))
        return Path(config.download_directory)
    from .drive.windows_files import downloads_directory
    return Path(downloads_directory())


def application_data():
    return Path(os.environ.get('LOCALAPPDATA') or os.environ.get('XDG_CACHE_HOME') or Path.home()/'.local/share')/'SynologyDocumentSearch'


def file_digest(path, cancelled=None):
    digest = hashlib.sha256()
    with Path(path).open('rb') as source:
        for block in iter(lambda: source.read(65536), b''):
            if cancelled is not None and cancelled.is_set(): raise UserCancelled()
            digest.update(block)
    return digest.hexdigest()


def safe_name(name, directory, *, internal=False):
    name = re.sub(r'[<>:"/\\|?*\x00-\x1f]','_',name).rstrip(' .') or 'file'
    stem = name.split('.')[0].rstrip(' .').upper()
    if stem in {'CON','PRN','AUX','NUL'} or re.fullmatch(r'(COM|LPT)[1-9¹²³]',stem):
        name = '_'+name
    if internal and (name.casefold() in DOWNLOAD_MARKERS or name.casefold().startswith('.sds-')):
        name = '_'+name
    suffix = Path(name).suffix[:20]
    stem = name[:-len(suffix)] if suffix else name
    while len(str(Path(directory)/(stem+suffix)).encode('utf-16-le'))//2 >= 240 and stem:
        stem = stem[:-1]
    if not stem:
        raise ConfigurationError(lambda: DownloadsTexts.tr("The cache path is too long. Use a shorter cache location."))
    return stem+suffix


def cache_directory():
    # The folder keeps its German name of earlier versions: it holds downloaded copies that may be open in other
    # programs and that the user reaches through the file history. Renaming it could fail halfway.
    return application_data() / 'Ablage'


@dataclass(frozen=True)
class CacheSpace:
    used: int
    maximum: int
    incoming: int | None
    removable: int

    @property
    def needs_confirmation(self):
        return self.incoming is None or self.used + self.incoming > self.maximum


class CacheFull(ConfigurationError):
    def __init__(self):
        super().__init__(lambda: DownloadsTexts.tr("The cache is full. Request the file again and make room."))


def last_used(entry):
    return entry.get('last_used', entry['loaded'])


def expired_entries(rows, now, days):
    if days is None:
        return ()
    return tuple(row for row in rows if now - last_used(row) >= days * 86400)


def entry_version(entry):
    return entry.get('generation', entry['sha256'])


class DownloadStore:
    """Account-isolated immutable versions, published by an atomic manifest pointer.

    Every disk read revalidates its manifest. `_index` is only a compatibility
    snapshot, never evidence of a usable file. Call from existing worker paths.
    """
    def __init__(self, root=None, *, scope=None, legacy_scopes=(), days=30, max_mb=2048, clock=time.time):
        self.root = Path(root) if root else cache_directory()
        self.scope='standalone' if scope is None else scope
        if not isinstance(self.scope,str) or not self.scope.strip():
            raise ConfigurationError(lambda: DownloadsTexts.tr("The cache needs a unique account context."))
        self.legacy_scopes={self.scope,*legacy_scopes}
        self.days,self.max_bytes,self.clock=days,max_mb*MEGABYTE,clock
        self.lock=threading.RLock()
        self.capacity_lock = threading.Lock()
        self.reservations = {}
        self.root.mkdir(parents=True,exist_ok=True)
        if unsafe(self.root): raise ConfigurationError(lambda: DownloadsTexts.tr("The cache must not be a link."))
        protect_directory(self.root)
        self._index={}
        self.cleanup()

    def key(self,source,identity):
        return hashlib.sha256(json.dumps([2,self.scope,source,identity],ensure_ascii=False,
                                        separators=(',',':')).encode('utf-8')).hexdigest()[:32]

    @staticmethod
    def legacy_key(source,identity):
        return hashlib.sha256((source+'\0'+identity).encode('utf-8')).hexdigest()[:16]

    @staticmethod
    def _read_json(path):
        if unsafe(path) or path.stat().st_size>128*1024: return None
        value=json.loads(path.read_text(encoding='utf-8'))
        return value if isinstance(value,dict) else None

    def _manifest(self,folder,*,legacy=False):
        try:
            if unsafe(self.root) or unsafe(folder): return None
            entry=self._read_json(folder/MARKER)
            if not entry or entry.get('scope') not in (self.legacy_scopes if legacy else {self.scope}): return None
            source,identity=entry.get('source'),entry.get('identity')
            if source not in ('drive','universal') or not isinstance(identity,str) or not identity: return None
            expected=self.legacy_key(source,identity) if legacy else self.key(source,identity)
            if folder.name!=expected: return None
            name=entry.get('name')
            if not isinstance(name,str) or name in ('.','..') or Path(name).name!=name or '\\' in name or '/' in name: return None
            if safe_name(name,folder,internal=True)!=name: return None
            if type(entry.get('size')) is not int or entry['size']<0: return None
            if entry.get('nas_size') is not None and (type(entry['nas_size']) is not int or entry['nas_size']<0): return None
            if not isinstance(entry.get('modified'),str): return None
            if not legacy and (entry.get('pending') is not False or not isinstance(entry.get('nas_name'),str)): return None
            if type(entry.get('loaded')) not in (int,float) or not math.isfinite(entry['loaded']): return None
            if not re.fullmatch('[0-9a-f]{64}',str(entry.get('sha256',''))): return None
            if legacy:
                location=folder
            else:
                generation=entry.get('generation')
                if not isinstance(generation,str) or not re.fullmatch('v-[0-9a-f]{16}',generation): return None
                location=folder/generation
                if unsafe(location): return None
                marker=self._read_json(location/MARKER)
                if marker!=entry: return None
            path=location/name
            if unsafe(path) or not path.is_file(): return None
            try:
                usage = self._read_json(folder / '.sds-usage.json')
                timestamp = usage.get('last_used') if usage and usage.get('version') == entry_version(entry) else None
                if type(timestamp) in (int, float) and math.isfinite(timestamp):
                    entry['last_used'] = max(last_used(entry), timestamp)
            except (OSError, ValueError):
                pass
            return dict(entry,key=folder.name,path=str(path),legacy=legacy)
        except (OSError,ValueError,KeyError,TypeError,ConfigurationError): return None

    def _verified(self,entry,*,cancelled=None):
        if not entry: return None
        try:
            path=Path(entry['path'])
            if unsafe(path) or path.stat().st_size!=entry['size']: return None
            if file_digest(path,cancelled)!=entry['sha256']: return None
            return path
        except OSError: return None

    def entries(self,*,cancelled=None,verify=True):
        result=[]
        if unsafe(self.root): return result
        try: folders=list(self.root.iterdir())
        except OSError: return []
        for folder in folders:
            if cancelled is not None and cancelled.is_set(): raise UserCancelled()
            if re.fullmatch('[0-9a-f]{32}',folder.name):
                entry=self._manifest(folder)
            elif re.fullmatch('[0-9a-f]{16}',folder.name):
                entry=self._manifest(folder,legacy=True)
            else: continue
            if entry and (not verify or self._verified(entry,cancelled=cancelled)): result.append(entry)
        return result

    def cached(self,source,identity,*,size=None,modified=None,name=None,cancelled=None):
        entry=self._manifest(self.root/self.key(source,identity))
        if not entry: return None
        if size is not None and entry.get('nas_size')!=size or modified is not None and entry.get('modified')!=str(modified): return None
        if name is not None and (entry.get('nas_name')!=name or entry['name']!=safe_name(name,Path(entry['path']).parent,internal=True)): return None
        return self._verified(entry,cancelled=cancelled)

    def peek(self,source,identity,size,modified,*,name=None,cancelled=None):
        # No optimistic shortcut. All callers run in the existing I/O workers.
        return self.cached(source,identity,size=size,modified=modified,name=name,cancelled=cancelled)

    def validated_entry(self,entry,cancelled):
        """Recheck a history selection immediately before external effects."""
        key=entry.get('key','')
        if not re.fullmatch('[0-9a-f]{16}|[0-9a-f]{32}',key): return None
        current=self._manifest(self.root/key,legacy=len(key)==16)
        if not current or any(current.get(k)!=entry.get(k) for k in ('scope','source','identity','generation','sha256','nas_name')):
            return None
        if current['legacy']:
            def no_download(path):
                raise ConfigurationError(lambda: DownloadsTexts.tr("The old copy was changed. Load the file again."))
            return self.fetch(current['source'],current['identity'],current.get('nas_name',current['name']),
                              current['nas_size'],current['modified'],no_download,cancelled,
                              nas_folder=current.get('nas_folder',''))
        return self._verified(current,cancelled=cancelled)

    @staticmethod
    def _write_manifest(path,value):
        fd,name=tempfile.mkstemp(prefix='.sds-manifest-',suffix='.tmp',dir=path.parent)
        temporary=Path(name)
        try:
            with os.fdopen(fd,'w',encoding='utf-8') as stream:
                json.dump(value,stream,ensure_ascii=False)
                stream.flush();os.fsync(stream.fileno())
            temporary.chmod(0o600)
            os.replace(temporary,path)
        finally: temporary.unlink(missing_ok=True)

    @staticmethod
    def _adopt_markers(folder):
        """Rename the manifests of 0.47.0 and earlier, the pointer last. Call it with the lock of the entry."""
        locations=[path for path in folder.iterdir() if re.fullmatch('v-[0-9a-f]{16}',path.name) and not unsafe(path)]
        for location in (*locations,folder):
            old=location/DOWNLOAD_MARKERS[0]
            if unsafe(old) or not old.is_file(): continue
            if (location/MARKER).exists(): old.unlink()  # superseded by a newer manifest
            else: os.replace(old,location/MARKER)

    def _versions(self,folder):
        """Only generation markers belonging to this physical account key."""
        if unsafe(self.root) or unsafe(folder): return []
        try: locations=list(folder.iterdir())
        except OSError: return []
        found=[]
        for location in locations:
            if not re.fullmatch('v-[0-9a-f]{16}',location.name) or unsafe(location): continue
            try:
                marker=self._read_json(location/MARKER)
                if (not marker or marker.get('scope')!=self.scope or marker.get('generation')!=location.name
                    or marker.get('source') not in ('drive','universal') or not isinstance(marker.get('identity'),str)
                    or self.key(marker['source'],marker['identity'])!=folder.name): continue
                name=marker.get('name')
                if not isinstance(name,str) or safe_name(name,location,internal=True)!=name: continue
                found.append((location,marker))
            except (OSError,ValueError,TypeError,ConfigurationError): continue
        return found

    def _discard_version(self,location,marker):
        # Never recurse into arbitrary directory content. Unknown files survive.
        names=[marker['name'],'.sds-payload','.sds-payload.part']
        try:
            for name in names:
                path=location/name
                if unsafe(path): return False
                if path.exists():
                    if not path.is_file(): return False
                    try:
                        path.chmod(stat.S_IRUSR|stat.S_IWUSR)
                        path.unlink()
                    except OSError:
                        if path.exists(): path.chmod(stat.S_IRUSR)
                        return False
            children=list(location.iterdir())
            if any(p.name!=MARKER for p in children): return False
            (location/MARKER).unlink(missing_ok=True)
            location.rmdir()
            return True
        except OSError: return False

    def touch(self, source, identity, path):
        """Record use of the exact generation that was opened or previewed."""
        for key in (self.key(source, identity), self.legacy_key(source, identity)):
            folder = self.root / key
            try:
                with entry_lock(self.root, key, timeout=0):
                    entry = self._manifest(folder, legacy=len(key) == 16)
                    if entry and Path(entry['path']) == Path(path):
                        self._write_manifest(folder / '.sds-usage.json',
                                             {'version': entry_version(entry), 'last_used': self.clock()})
                        return
            except (OSError, ConfigurationError):
                continue

    def capacity(self, incoming):
        with self.capacity_lock:
            used = self._reserved_usage()
        excess = used if incoming is not None and incoming > self.max_bytes else (
            max(0, used + incoming - self.max_bytes) if incoming is not None else used)
        removable = 0
        if excess:
            for entry in sorted(self.entries(verify=False), key=last_used):
                removable += entry['size']
                if removable >= excess:
                    break
        return CacheSpace(used, self.max_bytes, incoming, removable)

    def _reserved_usage(self, exclude=None):
        used = self.disk_usage()
        for key, (staging, size) in self.reservations.items():
            if key == exclude or size is None:
                continue
            occupied = 0
            for part in (staging, staging.with_suffix('.part')):
                try:
                    occupied += part.stat().st_size
                except OSError:
                    continue
            used += max(0, size - occupied)
        return used

    @contextmanager
    def _capacity_guard(self, cancelled):
        key = 'capacity-' + hashlib.sha256(self.scope.encode()).hexdigest()[:32]
        with self.capacity_lock, entry_lock(self.root, key, cancelled):
            yield

    def _make_space(self, key, incoming, cancelled, *, approved, protected, replacement=0, staged=0):
        def used():
            return self._reserved_usage(exclude=key) - replacement - staged
        if incoming is not None and used() + incoming <= self.max_bytes:
            return
        if not approved:
            raise CacheFull()
        if incoming is None:
            return
        target = max(0, self.max_bytes - incoming)
        protected = protected.union(self.reservations)
        for entry in sorted(self.entries(verify=False), key=last_used):
            if used() <= target:
                break
            if cancelled.is_set():
                raise UserCancelled()
            if entry['key'] not in protected:
                self.remove(entry['key'], expected_generation=entry_version(entry), verify_legacy=False)
        if used() > target:
            raise ConfigurationError(lambda: DownloadsTexts.tr("Not enough space could be freed in the cache."))

    def _legacy_manifest(self, source, identity, legacy_identity):
        """A copy stored under an earlier form of the key or under the earlier identity of the file."""
        legacy = self._manifest(self.root / self.legacy_key(source, identity), legacy=True)
        if legacy_identity and legacy_identity != identity:
            legacy = legacy or self._manifest(self.root / self.key(source, legacy_identity))
            if legacy is None:
                legacy = self._manifest(self.root / self.legacy_key(source, legacy_identity), legacy=True)
        return legacy

    def fetch(self, source, identity, name, size, modified, loader, cancelled, *, nas_folder='', make_space=False, legacy_identity=None):
        key=self.key(source,identity)
        with entry_lock(self.root,key,cancelled):
            if cancelled.is_set(): raise UserCancelled()
            current=self.cached(source,identity,size=size,modified=modified,name=name,cancelled=cancelled) if size is not None and modified not in (None,'') else None
            if current: return current
            folder=self.root/key
            previous = self._manifest(folder)
            legacy = self._legacy_manifest(source, identity, legacy_identity)
            reusable = previous or legacy
            same = (reusable and size is not None and modified not in (None, '')
                    and reusable.get('nas_size') == size and reusable.get('modified') == str(modified))
            old = self._verified(reusable, cancelled=cancelled) if same else None
            protected = {key, self.legacy_key(source, identity)}
            if legacy:
                protected.add(legacy['key'])
            replacement_bytes = previous['size'] if previous else 0
            folder.mkdir(exist_ok=True)
            if unsafe(folder): raise ConfigurationError(lambda: DownloadsTexts.tr("Invalid cache link."))
            protect_directory(folder)
            generation='v-'+secrets.token_hex(8)
            location=folder/generation
            location.mkdir()
            target=location/safe_name(name,location,internal=True)
            staging=location/'.sds-payload'
            entry=dict(source=source,identity=identity,name=target.name,nas_name=name,nas_size=size,
                       modified=str(modified),loaded=self.clock(),scope=self.scope,nas_folder=nas_folder,
                       generation=generation,pending=True)
            entry['last_used'] = entry['loaded']
            published = False
            try:
                with self._capacity_guard(cancelled):
                    if old is None:
                        self._make_space(key, size, cancelled, approved=make_space, protected=protected,
                                         replacement=replacement_bytes)
                    self.reservations[key] = staging, size
                    self._write_manifest(location/MARKER, entry)
                if old: shutil.copyfile(old,staging)
                else: loader(staging)
                if cancelled.is_set(): raise UserCancelled()
                if unsafe(staging) or not staging.is_file(): raise ConfigurationError(lambda: DownloadsTexts.tr("The file was not loaded completely."))
                actual=staging.stat().st_size
                if size is not None and actual!=size: raise ProtocolError(lambda: DownloadsTexts.tr("The file size does not match the NAS metadata."))
                digest=file_digest(staging,cancelled)
                if old and digest!=reusable['sha256']:
                    raise ProtocolError(lambda: DownloadsTexts.tr("The cached copy was changed during the check. Load the file again."))
                with self._capacity_guard(cancelled):
                    if old is None:
                        self._make_space(key, actual, cancelled, approved=make_space, protected=protected,
                                         replacement=replacement_bytes, staged=actual)
                    os.replace(staging, target)
                    target.chmod(stat.S_IRUSR)
                    entry.update(size=actual, sha256=digest, pending=False)
                    self._write_manifest(location/MARKER, entry)
                    if cancelled.is_set():
                        raise UserCancelled()
                    self._write_manifest(folder/MARKER, entry)
                    published = True
                    self.reservations.pop(key, None)
                    self._index[key] = dict(entry, key=key, path=str(target))
                    for other, marker in self._versions(folder):
                        if other != location:
                            self._discard_version(other, marker)
                    if legacy:
                        self.remove(legacy['key'], expected_generation=entry_version(legacy))
                return target
            finally:
                if not published:
                    self._discard_version(location, entry)
                with self.capacity_lock:
                    self.reservations.pop(key, None)

    def remove(self,key,*,expected_generation=None,verify_legacy=True,unused_before=None):
        if not re.fullmatch('[0-9a-f]{16}|[0-9a-f]{32}',key): return False
        try:
            with self.lock,entry_lock(self.root,key,timeout=0):
                folder=self.root/key
                entry=self._manifest(folder,legacy=len(key)==16)
                if entry is None: return False
                if expected_generation is not None and entry_version(entry)!=expected_generation: return False
                if unused_before is not None and last_used(entry) > unused_before: return False
                if len(key)==16:
                    path=Path(entry['path'])
                    if verify_legacy and not self._verified(entry): return False
                    if path.stat().st_size!=entry['size']: return False
                    try:
                        path.chmod(stat.S_IRUSR|stat.S_IWUSR);path.unlink()
                    except OSError:
                        if path.exists(): path.chmod(stat.S_IRUSR)
                        return False
                else:
                    failed=False
                    for location,marker in self._versions(folder):
                        if not self._discard_version(location,marker): failed=True
                    if failed: return False
                # Remove the pointer last, and leave unknown files untouched.
                if any(p.name not in {MARKER, '.sds-usage.json'} for p in folder.iterdir()): return False
                (folder/MARKER).unlink()
                (folder/'.sds-usage.json').unlink(missing_ok=True)
                folder.rmdir()
                self._index.pop(key,None)
                return True
        except (OSError,ConfigurationError): return False

    def disk_usage(self):
        total=0
        if unsafe(self.root): return total
        try: folders=list(self.root.iterdir())
        except OSError: return 0
        for folder in folders:
            if unsafe(folder): continue
            if re.fullmatch('[0-9a-f]{32}',folder.name):
                for location,marker in self._versions(folder):
                    for name in (marker['name'],'.sds-payload','.sds-payload.part'):
                        path=location/name
                        try:
                            if not unsafe(path) and path.is_file(): total+=path.stat().st_size
                        except OSError: pass
            elif re.fullmatch('[0-9a-f]{16}',folder.name):
                entry=self._manifest(folder,legacy=True)
                if entry:
                    try: total+=Path(entry['path']).stat().st_size
                    except OSError: pass
        return total

    def _remove_metadata_only(self, folder, *, allow_versions=False):
        """Remove managed remnants without following links or removing payloads."""
        marker = folder / MARKER
        try:
            manifest = self._read_json(marker)
        except (OSError, ValueError):
            manifest = None
        if manifest and manifest.get('scope') not in self.legacy_scopes | {None}:
            return False
        for child in folder.iterdir():
            if unsafe(child):
                return False
            if allow_versions and re.fullmatch(r'v-[0-9a-f]{16}', child.name) and child.is_dir():
                if not self._remove_metadata_only(child):
                    return False
            elif not child.is_file() or not (
                child.name in {MARKER, *DOWNLOAD_MARKERS, '.sds-usage.json'}
                or re.fullmatch(r'\.sds-manifest-[\w-]+\.tmp', child.name)
            ):
                return False
        for child in folder.iterdir():
            child.unlink()
        folder.rmdir()
        return True

    def cleanup(self, *, closing=False):
        if unsafe(self.root):
            return
        try:
            folders = list(self.root.iterdir())
        except OSError:
            return
        for folder in folders:
            if not re.fullmatch(r'[0-9a-f]{16}|[0-9a-f]{32}', folder.name) or unsafe(folder):
                continue
            try:
                with entry_lock(self.root, folder.name, timeout=0):
                    self._adopt_markers(folder)
                    current = self._manifest(folder, legacy=len(folder.name) == 16)
                    if len(folder.name) == 32 and current is not None:
                        for location, marker in self._versions(folder):
                            if location.name != current['generation']:
                                self._discard_version(location, marker)
                    if current is None:
                        try:
                            manifest = self._read_json(folder / MARKER)
                        except (OSError, ValueError):
                            manifest = None
                        if not manifest or manifest.get('scope') in self.legacy_scopes | {None}:
                            self._remove_metadata_only(folder, allow_versions=len(folder.name) == 32)
            except (OSError, ConfigurationError):
                continue
        for entry in expired_entries(self.entries(verify=False), self.clock(), self.days):
            self.remove(entry['key'], expected_generation=entry_version(entry), verify_legacy=False,
                        unused_before=self.clock() - self.days * 86400)


def copy_to_downloads(source, directory, name, cancelled):
    directory = Path(directory)
    directory.mkdir(parents=True,exist_ok=True)
    name = safe_name(name,directory)
    stem,suffix = Path(name).stem,Path(name).suffix
    fd, temporary = tempfile.mkstemp(prefix='.sds-',suffix='.part',dir=directory)
    try:
        from .transfer_progress import report
        with os.fdopen(fd,'wb') as output, Path(source).open('rb') as stream:
            total = os.fstat(stream.fileno()).st_size
            count = 0
            report('copying', 0, total)
            while block := stream.read(65536):
                if cancelled.is_set():
                    raise UserCancelled()
                output.write(block)
                count += len(block)
                report('copying', count, total)
            if count != total:
                raise ProtocolError(lambda: DownloadsTexts.tr("The source file was changed while copying."))
        if cancelled.is_set():
            raise UserCancelled()
        index = 1
        while True:
            if cancelled.is_set():
                raise UserCancelled()
            target = directory/(name if index == 1 else f'{stem} ({index}){suffix}')
            try:
                if os.name == 'nt':
                    # Windows rename fails atomically if the destination exists.
                    os.rename(temporary,target)
                else:
                    os.link(temporary,target)
                break
            except FileExistsError:
                index += 1
        target.chmod(stat.S_IRUSR|stat.S_IWUSR)
        return target
    finally:
        Path(temporary).unlink(missing_ok=True)


def clean_legacy_downloads():
    """Unmarked legacy directories cannot establish ownership. Never delete them."""
    return None
