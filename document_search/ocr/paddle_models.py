"""Fixed official model families, immutable commit/file manifests per confirmation."""
from dataclasses import dataclass
import hashlib
import json
import os
from pathlib import Path
import re
import time
import urllib.error
import urllib.parse
import urllib.request
from ..errors import ConfigurationError,UserCancelled,SearchError
from ..installer_updates import NoRedirect,_read_limited

from PySide6.QtCore import QObject


class PaddleModelTexts(QObject):
    pass


MODELS=('PP-OCRv5_mobile_det','latin_PP-OCRv5_mobile_rec')
FILES=frozenset({'inference.json','inference.pdiparams','inference.yml'})
MAX_FILE=64*1024**2
MAX_TOTAL=192*1024**2


@dataclass(frozen=True)
class ModelFile:
    name:str
    size:int
    digest:str
    algorithm:str


@dataclass(frozen=True)
class ModelSpec:
    name:str
    revision:str
    files:tuple[ModelFile,...]


def _manifest_file(item):
    """One model file as the source lists it; ValueError if size or checksum is unusable."""
    size=item['size'];lfs=item.get('lfs') or {}
    algorithm='sha256' if lfs.get('sha256') else 'git-sha1'
    digest=lfs.get('sha256') or item.get('blobId','')
    if type(size) is not int or not 0<size<=MAX_FILE or not re.fullmatch('[a-f0-9]{'+('64' if algorithm=='sha256' else '40')+'}',digest):raise ValueError()
    if item['rfilename']=='inference.pdiparams' and algorithm!='sha256':raise ValueError()
    return ModelFile(item['rfilename'],size,digest,algorithm)


def manifest(event,*,opener=None):
    opener=opener or urllib.request.build_opener(NoRedirect())
    result=[];total=0
    try:
        for name in MODELS:
            if event.is_set():raise UserCancelled()
            url=f'https://huggingface.co/api/models/PaddlePaddle/{name}?blobs=true'
            with opener.open(url,timeout=8) as response:
                data=json.loads(_read_limited(response,1024**2,cancelled=event))
            revision=data['sha']
            if not re.fullmatch('[a-f0-9]{40}',revision):raise ValueError()
            files=[_manifest_file(item) for item in data['siblings'] if item.get('rfilename') in FILES]
            total+=sum(file.size for file in files)
            if {file.name for file in files}!=FILES or len(files)!=len(FILES) or total>MAX_TOTAL:raise ValueError()
            result.append(ModelSpec(name,revision,tuple(sorted(files,key=lambda item:item.name))))
        return tuple(result)
    except UserCancelled:raise
    except (OSError,SearchError,ValueError,TypeError,KeyError):
        raise ConfigurationError(PaddleModelTexts.tr("The official Paddle model manifest could not be checked completely. No setup started.")) from None


def validate(specs):
    limits=bound_models()
    names=tuple(spec.name for spec in specs)
    if not names or len(set(names))!=len(names) or any(name not in limits for name in names):raise ConfigurationError(PaddleModelTexts.tr("Unknown Paddle models."))
    total=0
    for spec in specs:
        if not re.fullmatch('[a-f0-9]{40}',spec.revision) or {f.name for f in spec.files}!=FILES or len(spec.files)!=len(FILES):raise ConfigurationError(PaddleModelTexts.tr("Invalid model manifest."))
        for file in spec.files:
            if type(file.size) is not int or not 0<file.size<=next(f['size'] for f in limits[spec.name]['files'] if f['name']==file.name):raise ConfigurationError(PaddleModelTexts.tr("Invalid model size."))
            if file.algorithm not in {'sha256','git-sha1'} or not re.fullmatch('[a-f0-9]{'+('64' if file.algorithm=='sha256' else '40')+'}',file.digest):raise ConfigurationError(PaddleModelTexts.tr("Invalid model checksum."))
            if file.name=='inference.pdiparams' and file.algorithm!='sha256':raise ConfigurationError(PaddleModelTexts.tr("SHA-256 for model weights is missing."))
            total+=file.size
    if total>sum(f['size'] for name in names for f in limits[name]['files']):raise ConfigurationError(PaddleModelTexts.tr("Paddle models exceed their bound total limit."))
    return total


def fetch(url,event,opener):
    for _ in range(4):
        if event.is_set():raise UserCancelled()
        parsed=urllib.parse.urlsplit(url);host=parsed.hostname or ''
        if (parsed.scheme!='https' or parsed.username or parsed.password or parsed.port not in (None,443)
                or not (host=='huggingface.co' or host=='cas-bridge.xethub.hf.co' or host.endswith('.hf.co') or host=='cdn-lfs.huggingface.co')):
            raise ConfigurationError(PaddleModelTexts.tr("The model source is not approved."))
        try:return opener.open(urllib.request.Request(url,headers={'User-Agent':'SynologyDocumentSearch'}),timeout=15)
        except urllib.error.HTTPError as error:
            if error.code not in (301,302,303,307,308):raise ConfigurationError(PaddleModelTexts.tr("The official model source is not available.")) from None
            location=error.headers.get('Location','');error.close();url=urllib.parse.urljoin(url,location)
    raise ConfigurationError(PaddleModelTexts.tr("Too many model redirects."))


def digest(path,file):
    hasher=hashlib.sha256() if file.algorithm=='sha256' else hashlib.sha1()
    if file.algorithm=='git-sha1':hasher.update(f'blob {file.size}\0'.encode())
    with Path(path).open('rb') as source:
        for block in iter(lambda:source.read(65536),b''):hasher.update(block)
    return hasher.hexdigest()


def verify(root,specs,event):
    validate(specs)
    root=Path(root)
    for folder in (root,*(root/spec.name for spec in specs)):
        if folder.is_symlink() or getattr(folder.stat(),"st_file_attributes",0)&0x400:
            raise ConfigurationError(PaddleModelTexts.tr("The model folder must not be a link."))
    for spec in specs:
        for file in spec.files:
            if event.is_set():raise UserCancelled()
            path=Path(root)/spec.name/file.name
            if path.is_symlink() or not path.is_file() or path.stat().st_size!=file.size or digest(path,file)!=file.digest:
                raise ConfigurationError(PaddleModelTexts.tr("A Paddle model is missing or its checksum does not match."))


def install(root,specs,event,progress=lambda text:None,*,opener=None):
    total=validate(specs);root=Path(root);opener=opener or urllib.request.build_opener(NoRedirect())
    deadline=time.monotonic()+900;written=0;last=0
    try:
        for spec in specs:
            folder=root/spec.name;folder.mkdir(parents=True,exist_ok=False)
            for file in spec.files:
                target=folder/file.name;part=folder/(file.name+'.part')
                try:
                    url=f'https://huggingface.co/PaddlePaddle/{spec.name}/resolve/{spec.revision}/{file.name}'
                    count=0
                    with fetch(url,event,opener) as incoming,part.open('xb') as outgoing:
                        read=getattr(incoming,'read1',incoming.read)
                        while True:
                            if event.is_set():raise UserCancelled()
                            if time.monotonic()>deadline:raise ConfigurationError(PaddleModelTexts.tr("The model transfer reached its time limit."))
                            block=read(65536)
                            if not block:break
                            count+=len(block);written+=len(block)
                            if count>file.size:raise ConfigurationError(PaddleModelTexts.tr("The model size does not match."))
                            outgoing.write(block)
                            if time.monotonic()-last>=.25:
                                progress(PaddleModelTexts.tr("Models: %1 / %2 bytes").replace('%2',str(total)).replace('%1',str(written)));last=time.monotonic()
                        outgoing.flush();os.fsync(outgoing.fileno())
                    if count!=file.size or digest(part,file)!=file.digest:raise ConfigurationError(PaddleModelTexts.tr("The model checksum does not match."))
                    if event.is_set():raise UserCancelled()
                    if os.name=='nt':os.rename(part,target)
                    else:os.link(part,target)
                finally:part.unlink(missing_ok=True)
        verify(root,specs,event)
    except (UserCancelled,ConfigurationError):raise
    except OSError:raise ConfigurationError(PaddleModelTexts.tr("The models could not be transferred or saved safely.")) from None


def bound_models():
    return json.loads(Path(__file__).with_name('paddle-family-models.json').read_text(encoding='utf-8'))['models']


def family_manifest(event, keys, *, orientation=True):
    from .paddle_families import model_names
    data=bound_models();result=[]
    for name in model_names(keys,orientation=orientation):
        if event.is_set():raise UserCancelled()
        item=data[name]
        result.append(ModelSpec(name,item['revision'],tuple(ModelFile(**f) for f in item['files'])))
    validate(result)
    return tuple(result)
