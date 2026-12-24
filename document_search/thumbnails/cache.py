"""Thread-safe image LRU and private, bounded disk cache with opaque keys."""
from collections import OrderedDict
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import tempfile
import threading
from PySide6.QtCore import QByteArray, QBuffer, QIODevice, QSize, Qt
from PySide6.QtGui import QImage, QImageReader
from ..config.legacy_names import THUMBNAIL_FOLDER
from ..downloads import application_data
from ..ocr.private_temp import protect_directory
from ..errors import ProtocolError
from ..observations import count
from PySide6.QtCore import QObject


class CacheTexts(QObject):
    pass



def cache_key(scope, hit, stage):
    # Drive's one NAS image serves both stages. Local Shell images also request
    # enough pixels for both stages, including 200 % displays.
    stage = 'shared' if hit.source == 'drive' else 'finder-large' if stage in ('tiles_medium','tiles_large') else stage
    identity = hit.file_identity or hit.absolute_nas_path
    values = [3, scope, hit.source, identity, hit.size, hit.modified, hit.photo_revision, stage]
    return hashlib.sha256(json.dumps(values,ensure_ascii=False).encode()).hexdigest()


def decode_image(raw):
    if not raw or len(raw) > 8*1024*1024:
        raise ProtocolError(lambda: CacheTexts.tr("No valid thumbnail received."))
    buffer = QBuffer()
    buffer.setData(QByteArray(raw))
    buffer.open(QIODevice.OpenModeFlag.ReadOnly)
    reader = QImageReader(buffer)
    # Do not let a remote SVG resolve external files or resources.
    if bytes(reader.format()).lower() not in {b'jpeg',b'jpg',b'png',b'webp',b'bmp',b'gif',b'tiff'}:
        raise ProtocolError(lambda: CacheTexts.tr("No supported image data received for the thumbnail."))
    size = reader.size()
    if not size.isValid() or size.width()*size.height() > 40_000_000:
        raise ProtocolError(lambda: CacheTexts.tr("The thumbnail is too large or invalid."))
    if max(size.width(),size.height()) > 1024:
        reader.setScaledSize(size.scaled(QSize(1024,1024),Qt.AspectRatioMode.KeepAspectRatio))
    image = reader.read()
    if image.isNull():
        raise ProtocolError(lambda: CacheTexts.tr("The thumbnail could not be read."))
    return image


class ThumbnailCache:
    def __init__(self,root=None,*,memory_bytes=64*1024*1024,disk_bytes=200*1024*1024):
        self.root = Path(root) if root else application_data()/'thumbnails'
        self.old_root = None if root else application_data()/THUMBNAIL_FOLDER
        self.memory_limit,self.disk_limit = memory_bytes,disk_bytes
        self.memory = OrderedDict()
        self.bytes = 0
        self.lock = threading.RLock()
        self.ready = False
        self.memory_edge = 1024
        self.removed_accounts = set()

    def memory_get(self,key):
        with self.lock:
            image = self.memory.get(key)
            if image is not None:
                self.memory.move_to_end(key)
                count('cache_memory', key.rsplit('/', 1)[-1])
            return image

    def remember(self,key,image):
        if max(image.width(),image.height())>self.memory_edge:
            image=image.scaled(QSize(self.memory_edge,self.memory_edge),Qt.AspectRatioMode.KeepAspectRatio,Qt.TransformationMode.SmoothTransformation)
        with self.lock:
            if key.partition('/')[0] in self.removed_accounts:
                return
            old = self.memory.pop(key,None)
            if old is not None:
                self.bytes -= old.sizeInBytes()
            if image.sizeInBytes() <= self.memory_limit:
                self.memory[key] = image
                self.bytes += image.sizeInBytes()
            while self.bytes > self.memory_limit:
                _,old = self.memory.popitem(last=False)
                self.bytes -= old.sizeInBytes()

    def take_over_old_folder(self):
        """Rename the folder of version 0.47.0 once. If that fails, the images are loaded again."""
        old = self.old_root
        if old is None or self.root.exists() or self.root.is_symlink() or old.is_symlink() or not old.is_dir():
            return
        try:
            old.rename(self.root)
        except OSError:
            pass

    def prepare(self):
        if not self.ready:
            self.take_over_old_folder()
            self.root.mkdir(parents=True,exist_ok=True)
            if self.root.is_symlink():
                raise OSError("Thumbnail folder is a link")
            protect_directory(self.root)
            self.ready = True
            self.trim()

    def path(self,key):
        if not re.fullmatch(r'(?:[0-9a-f]{64}/)?[0-9a-f]{64}', key):
            raise ValueError('Invalid opaque thumbnail key')
        return self.root/(key+'.png')

    def remove_account(self, identifier):
        if not re.fullmatch('[0-9a-f]{64}', identifier):
            raise ValueError('Invalid thumbnail account')
        with self.lock:
            self.take_over_old_folder()
            # The old folder still exists if it could not be renamed or if version 0.47.0 ran again.
            for root in (self.root, *([self.old_root] if self.old_root is not None else [])):
                folder = root / identifier
                if root.is_symlink() or folder.is_symlink():
                    raise OSError("Thumbnail folder is a link")
                if folder.is_dir():
                    shutil.rmtree(folder)
            self.removed_accounts.add(identifier)
            for key in tuple(self.memory):
                if key.startswith(identifier + '/'):
                    self.bytes -= self.memory.pop(key).sizeInBytes()

    def allow_account(self, identifier):
        with self.lock:
            self.removed_accounts.discard(identifier)

    def get(self,key):
        image = self.memory_get(key)
        if image is not None:
            return image
        with self.lock:
            if key.partition('/')[0] in self.removed_accounts:
                return None
            self.prepare()
            path = self.path(key)
            if path.parent.is_symlink() or path.is_symlink():
                return None
            try:
                if path.stat().st_size > 8*1024*1024:
                    return None
                image = decode_image(path.read_bytes())
            except (OSError,ProtocolError):
                return None
            self.remember(key,image)
            count('cache_disk', key.rsplit('/', 1)[-1])
            return image

    def put(self,key,image):
        self.remember(key,image)
        with self.lock:
            if key.partition('/')[0] in self.removed_accounts:
                return
            self.prepare()
            output = QBuffer()
            output.open(QIODevice.OpenModeFlag.WriteOnly)
            if not image.save(output,'PNG'):
                return
            raw = bytes(output.data())
            if len(raw) > min(self.disk_limit,8*1024*1024):
                return
            path = self.path(key)
            if path.parent.is_symlink():
                raise OSError("Thumbnail folder is a link")
            path.parent.mkdir(exist_ok=True)
            fd,name = tempfile.mkstemp(prefix='.thumbnail-',dir=path.parent)
            try:
                with os.fdopen(fd,'wb') as stream:
                    stream.write(raw)
                os.replace(name, path)
                self.trim()
            finally:
                Path(name).unlink(missing_ok=True)

    def trim(self):
        rows = []
        folders = [self.root, *(folder for folder in self.root.iterdir()
                                if folder.is_dir() and not folder.is_symlink() and re.fullmatch('[0-9a-f]{64}', folder.name))]
        for path in (image for folder in folders for image in folder.glob('*.png') if not image.is_symlink()):
            try:
                info = path.stat()
                rows.append((info.st_mtime_ns,info.st_size,path))
            except OSError:
                pass
        total = sum(size for _,size,_ in rows)
        for _,size,path in sorted(rows):
            if total <= self.disk_limit:
                break
            try:
                path.unlink()
                total -= size
            except OSError:
                pass
