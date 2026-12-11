"""Explicit, verified app-owned language models; never overwrite vendor/custom data."""
import hashlib
import os
from pathlib import Path
import time
import urllib.request
import uuid

from ..errors import ConfigurationError,UserCancelled
from ..installer_updates import NoRedirect
from .private_temp import protect_directory

REVISION='87416418657359cb625c412a48b6e1d6d41c29bd'
HASHES={'deu':'19d219bbb6672c869d20a9636c6816a81eb9a71796cb93ebe0cb1530e2cdb22d',
        'eng':'7d4322bd2a7749724879683fc3912cb542f19906c83bcc1a52132556427170b2'}
MAX_MODEL=64*1024*1024


def model_directory():
    base=os.environ.get('LOCALAPPDATA')
    if not base:raise ConfigurationError('Der lokale Windows-Anwendungsordner ist nicht verfügbar.')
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


def install_models(event,*,directory=None,opener=None,languages=None,progress=lambda text:None,repair=False):
    root=safe_path(Path(directory) if directory is not None else model_directory())
    try:own=root.resolve()==model_directory().resolve()
    except ConfigurationError:own=False
    if not root.is_absolute():raise ConfigurationError('Der Modellordner muss lokal und absolut sein.')
    for item in (root,*root.parents):
        if item.exists() and (item.is_symlink() or getattr(item.lstat(),'st_file_attributes',0)&0x400):
            raise ConfigurationError('Der Modellordner darf keine Verknüpfung sein.')
    root.mkdir(parents=True,exist_ok=True)
    protect_directory(root)
    opener=opener or urllib.request.build_opener(NoRedirect())
    from .languages import tesseract_catalog
    catalog=tesseract_catalog()
    selected=tuple(HASHES) if languages is None else tuple(dict.fromkeys(languages))
    if any(code not in catalog for code in selected):
        raise ConfigurationError('Keine bestätigte Tesseract-Sprachauswahl.')
    for language in selected:
        expected=HASHES.get(language)
        spec=catalog[language]
        if not 0<spec['size']<=MAX_MODEL:raise ConfigurationError('Dieses Sprachmodell überschreitet das absolute Downloadlimit.')
        if event.is_set():raise UserCancelled()
        target=root/(language+'.traineddata')
        if target.exists():
            if verified_model(target,language):continue
            if not repair or not own:
                raise ConfigurationError('Vorhandenes Sprachmodell wird ohne bestätigte Reparatur nicht überschrieben.')
            from .tessdata import provenance
            origin=provenance(root).get(language,{})
            if not isinstance(origin,dict) or origin.get('origin') not in {'download','system'}:
                raise ConfigurationError('Eigener Herkunftsbeleg fehlt. Diese Datei wird nicht durch eine Reparatur überschrieben.')
        staging=root/('.'+uuid.uuid4().hex+'.part')
        try:
            url=f'https://raw.githubusercontent.com/tesseract-ocr/tessdata_fast/{REVISION}/{language}.traineddata'
            request=urllib.request.Request(url,headers={'User-Agent':'SynologyDocumentSearch'})
            digest=hashlib.sha256();blob=hashlib.sha1(f"blob {spec['size']}\0".encode());count=0;deadline=time.monotonic()+120
            with opener.open(request,timeout=8) as incoming,staging.open('xb') as outgoing:
                read=getattr(incoming,'read1',incoming.read)
                while True:
                    if event.is_set():raise UserCancelled()
                    if time.monotonic()>deadline:raise ConfigurationError('Die Modellübertragung hat ihr Zeitlimit erreicht.')
                    block=read(65536)
                    if not block:break
                    count+=len(block)
                    if count>spec['size']:raise ConfigurationError('Sprachmodell überschreitet die gebundene Größe.')
                    digest.update(block);blob.update(block);outgoing.write(block)
                    progress(f'Sprachmodell {language}: {count} Bytes')
                outgoing.flush();os.fsync(outgoing.fileno())
            if count!=spec['size'] or (digest.hexdigest()!=expected if expected else blob.hexdigest()!=spec['git_sha1']):
                raise ConfigurationError('Die Prüfsumme des Sprachmodells stimmt nicht.')
            if event.is_set():raise UserCancelled()
            if repair and target.exists():os.replace(staging,target)
            elif os.name=='nt':os.rename(staging,target)
            else:os.link(staging,target)
            if own:
                from .tessdata import record
                record(root,language,'download',digest.hexdigest())
        finally:staging.unlink(missing_ok=True)
    # A separate TESSDATA_PREFIX also changes the lookup for output configs.
    # These are fixed Tesseract parameters, not downloaded programs or user data.
    configs=root/'configs'
    if configs.is_symlink() or configs.exists() and getattr(configs.lstat(),'st_file_attributes',0)&0x400:
        raise ConfigurationError('Der Modellkonfigurationsordner darf keine Verknüpfung sein.')
    configs.mkdir(exist_ok=True)
    for kind in ('hocr','txt','tsv'):
        target=configs/kind;content=('tessedit_create_'+kind+' 1\n').encode('ascii')
        if target.exists():
            if target.is_symlink() or target.stat().st_size>1024 or target.read_bytes()!=content:
                raise ConfigurationError('Vorhandene Modellkonfiguration bleibt unverändert. Eigenen Modellordner prüfen.')
            continue
        staging=configs/('.'+uuid.uuid4().hex+'.part')
        try:
            with staging.open('xb') as handle:handle.write(content);handle.flush();os.fsync(handle.fileno())
            if event.is_set():raise UserCancelled()
            if os.name=='nt':os.rename(staging,target)
            else:os.link(staging,target)
        finally:staging.unlink(missing_ok=True)
    return str(root)


def safe_path(path):
    """Reject all reparse points, including parent junctions, before local writes."""
    path=Path(path)
    from ..pdf_audit.engine import network_path
    if network_path(path):raise ConfigurationError('Ein lokaler Modell- oder Testordner ist erforderlich.')
    if not path.is_absolute():raise ConfigurationError('Der Modellpfad muss absolut sein.')
    for item in (path,*path.parents):
        if item.is_symlink() or item.exists() and getattr(item.lstat(),'st_file_attributes',0)&0x400:
            raise ConfigurationError('Modellpfade dürfen keine Verknüpfungen enthalten.')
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


def managed_models():
    from .languages import tesseract_catalog
    root=model_directory()
    return tuple(code for code in tesseract_catalog()
                 if verified_model(root/(code+'.traineddata'),code))


def remove_model(code,event):
    from .languages import tesseract_catalog
    from .tessdata import CODE,copied_model
    if not CODE.fullmatch(code):raise ConfigurationError('Unbekanntes Modell wird nicht entfernt.')
    target=safe_path(model_directory()/(code+'.traineddata'))
    if not (verified_model(target,code) or copied_model(target,code)):raise ConfigurationError('Herkunft oder Zuständigkeit des Modells nicht bestätigt. Keine Datei entfernt.')
    if event.is_set():raise UserCancelled()
    target.unlink()
    if target.exists():raise ConfigurationError('Das Sprachmodell wurde nicht entfernt.')
