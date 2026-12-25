"""Explicit, verified app-owned language models; never overwrite vendor/custom data."""
import hashlib
import os
from pathlib import Path
import time
import urllib.request
import uuid

from PySide6.QtCore import QObject

from ..errors import ConfigurationError,UserCancelled
from ..installer_updates import NoRedirect
from .private_temp import protect_directory

REVISION='87416418657359cb625c412a48b6e1d6d41c29bd'
HASHES={'deu':'19d219bbb6672c869d20a9636c6816a81eb9a71796cb93ebe0cb1530e2cdb22d',
        'eng':'7d4322bd2a7749724879683fc3912cb542f19906c83bcc1a52132556427170b2'}
MAX_MODEL=64*1024*1024


class OcrModelTexts(QObject):
    pass


def model_directory():
    base=os.environ.get('LOCALAPPDATA')
    if not base:raise ConfigurationError(OcrModelTexts.tr("The local Windows application folder is not available."))
    return Path(base)/'SynologyDocumentSearch/ocr-models'/REVISION


def needs_formats(config):
    if not config.ocr_tessdata:return False
    try:
        root=Path(config.ocr_tessdata)
        if root.resolve()!=model_directory().resolve():return False
        return any((root/'configs'/kind).is_symlink() or not (root/'configs'/kind).is_file()
            or (root/'configs'/kind).stat().st_size>1024
            or (root/'configs'/kind).read_text(encoding='ascii')!='tessedit_create_'+kind+' 1\n'
            for kind in ('hocr','txt','tsv'))
    except ConfigurationError:return False
    except (OSError,ValueError):return True


def _check_folder(root):
    if not root.is_absolute():raise ConfigurationError(OcrModelTexts.tr("The model folder must be local and absolute."))
    for item in (root,*root.parents):
        if item.exists() and (item.is_symlink() or getattr(item.lstat(),'st_file_attributes',0)&0x400):
            raise ConfigurationError(OcrModelTexts.tr("The model folder must not be a link."))


def _publish(staging,target,*,overwrite=False):
    """An existing file is only replaced on request."""
    if overwrite and target.exists():os.replace(staging,target)
    elif os.name=='nt':os.rename(staging,target)
    else:os.link(staging,target)


def _needs_model(root,language,*,may_repair):
    """False for a verified model; a different file is only replaced if the app loaded it."""
    target=root/(language+'.traineddata')
    if not target.exists():return True
    if verified_model(target,language):return False
    if not may_repair:
        raise ConfigurationError(OcrModelTexts.tr("An existing language model is not overwritten without a confirmed repair."))
    from .tessdata import provenance
    origin=provenance(root).get(language,{})
    if not isinstance(origin,dict) or origin.get('origin') not in {'download','system'}:
        raise ConfigurationError(OcrModelTexts.tr("The app's own origin record is missing. This file is not overwritten by a repair."))
    return True


def _download(language,spec,staging,opener,event,progress):
    """Load a model into ``staging`` and check it; returns its SHA-256."""
    url=f'https://raw.githubusercontent.com/tesseract-ocr/tessdata_fast/{REVISION}/{language}.traineddata'
    request=urllib.request.Request(url,headers={'User-Agent':'SynologyDocumentSearch'})
    digest=hashlib.sha256();blob=hashlib.sha1(f"blob {spec['size']}\0".encode());count=0;deadline=time.monotonic()+120
    with opener.open(request,timeout=8) as incoming,staging.open('xb') as outgoing:
        read=getattr(incoming,'read1',incoming.read)
        while True:
            if event.is_set():raise UserCancelled()
            if time.monotonic()>deadline:raise ConfigurationError(OcrModelTexts.tr("The model transfer reached its time limit."))
            block=read(65536)
            if not block:break
            count+=len(block)
            if count>spec['size']:raise ConfigurationError(OcrModelTexts.tr("The language model exceeds the bound size."))
            digest.update(block);blob.update(block);outgoing.write(block)
            progress(OcrModelTexts.tr("Language model %1: %2 bytes").replace('%2',str(count)).replace('%1',language))
        outgoing.flush();os.fsync(outgoing.fileno())
    expected=HASHES.get(language)
    if count!=spec['size'] or (digest.hexdigest()!=expected if expected else blob.hexdigest()!=spec['git_sha1']):
        raise ConfigurationError(OcrModelTexts.tr("The checksum of the language model does not match."))
    return digest.hexdigest()


def _install_configs(root,event):
    """A separate TESSDATA_PREFIX also changes the lookup for output configs.

    These are fixed Tesseract parameters, not downloaded programs or user data.
    """
    configs=root/'configs'
    if configs.is_symlink() or configs.exists() and getattr(configs.lstat(),'st_file_attributes',0)&0x400:
        raise ConfigurationError(OcrModelTexts.tr("The model configuration folder must not be a link."))
    configs.mkdir(exist_ok=True)
    for kind in ('hocr','txt','tsv'):
        target=configs/kind;content=('tessedit_create_'+kind+' 1\n').encode('ascii')
        if target.exists():
            if target.is_symlink() or target.stat().st_size>1024 or target.read_bytes()!=content:
                raise ConfigurationError(OcrModelTexts.tr("The existing model configuration stays unchanged. Check your own model folder."))
            continue
        staging=configs/('.'+uuid.uuid4().hex+'.part')
        try:
            with staging.open('xb') as handle:handle.write(content);handle.flush();os.fsync(handle.fileno())
            if event.is_set():raise UserCancelled()
            _publish(staging,target)
        finally:staging.unlink(missing_ok=True)


def install_models(event,*,directory=None,opener=None,languages=None,progress=lambda text:None,repair=False):
    root=safe_path(Path(directory) if directory is not None else model_directory())
    try:own=root.resolve()==model_directory().resolve()
    except ConfigurationError:own=False
    _check_folder(root)
    root.mkdir(parents=True,exist_ok=True)
    protect_directory(root)
    opener=opener or urllib.request.build_opener(NoRedirect())
    from .languages import tesseract_catalog
    catalog=tesseract_catalog()
    selected=tuple(HASHES) if languages is None else tuple(dict.fromkeys(languages))
    if any(code not in catalog for code in selected):
        raise ConfigurationError(OcrModelTexts.tr("No confirmed Tesseract language selection."))
    for language in selected:
        spec=catalog[language]
        if not 0<spec['size']<=MAX_MODEL:raise ConfigurationError(OcrModelTexts.tr("This language model exceeds the absolute download limit."))
        if event.is_set():raise UserCancelled()
        if not _needs_model(root,language,may_repair=repair and own):continue
        staging=root/('.'+uuid.uuid4().hex+'.part')
        try:
            digest=_download(language,spec,staging,opener,event,progress)
            if event.is_set():raise UserCancelled()
            _publish(staging,root/(language+'.traineddata'),overwrite=repair)
            if own:
                from .tessdata import record
                record(root,language,'download',digest)
        finally:staging.unlink(missing_ok=True)
    _install_configs(root,event)
    return str(root)


def safe_path(path):
    """Reject all reparse points, including parent junctions, before local writes."""
    path=Path(path)
    from ..pdf_audit.engine import network_path
    if network_path(path):raise ConfigurationError(OcrModelTexts.tr("A local model or test folder is required."))
    if not path.is_absolute():raise ConfigurationError(OcrModelTexts.tr("The model path must be absolute."))
    for item in (path,*path.parents):
        if item.is_symlink() or item.exists() and getattr(item.lstat(),'st_file_attributes',0)&0x400:
            raise ConfigurationError(OcrModelTexts.tr("Model paths must not contain links."))
    return path


def verified_model(path,code):
    from .languages import tesseract_catalog
    try:
        path=safe_path(path)
        if not path.is_file() or path.stat().st_size>MAX_MODEL:return False
        data=path.read_bytes()
        if code in HASHES:return hashlib.sha256(data).hexdigest()==HASHES[code]
        spec=tesseract_catalog().get(code)
        return bool(spec and len(data)==spec['size'] and hashlib.sha1(f'blob {len(data)}\0'.encode()+data).hexdigest()==spec['git_sha1'])
    except (OSError,ConfigurationError):return False


def remove_model(code,event):
    from .tessdata import CODE,copied_model
    if not CODE.fullmatch(code):raise ConfigurationError(OcrModelTexts.tr("An unknown model is not removed."))
    target=safe_path(model_directory()/(code+'.traineddata'))
    if not (verified_model(target,code) or copied_model(target,code)):raise ConfigurationError(OcrModelTexts.tr("Origin or ownership of the model not confirmed. No file removed."))
    if event.is_set():raise UserCancelled()
    target.unlink()
    if target.exists():raise ConfigurationError(OcrModelTexts.tr("The language model was not removed."))
