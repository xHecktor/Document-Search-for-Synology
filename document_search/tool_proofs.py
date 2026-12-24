"""Private local function proofs bound to actual program/model metadata."""
from dataclasses import asdict, fields, replace
import hashlib
import json
import os
import re
from pathlib import Path
import tempfile
import threading

from . import __version__
from .tool_states import check_value, state_key


def file_stamp(path):
    path=Path(path)
    if path.is_symlink():raise ValueError("A link is no file proof")
    stat=path.stat()
    return str(path.resolve()),stat.st_size,stat.st_mtime_ns


def fingerprint(info, config, *, receipt=True):
    """Metadata only. Never read document contents or hydrate a placeholder.

    ``receipt=False`` leaves out the receipt that the PaddleOCR self-test writes
    itself; only so can a check see whether anything else changed meanwhile.
    """
    try:
        if not info.path:return None
        files=[Path(info.path)]
        roots=[]
        if info.identifier in {'tesseract','ocrmypdf'}:
            model=config.ocr_tessdata or check_value(info,'model_folder')
            if not model or not Path(model).is_dir():return None
            if model and Path(model).is_dir():
                root=Path(model)
                files.extend(root.glob('*.traineddata'))
                files.extend((root/'script').glob('*.traineddata'))
            tess=config.tesseract_executable or dict(info.checks).get('Tesseract','')
            if info.identifier=='ocrmypdf' and tess:files.append(Path(tess))
        runtime=config.paddle_runtime or check_value(info,'runtime_folder')
        if info.identifier=='paddleocr' and runtime:
            root=Path(runtime)
            files.extend(root/name for name in (('installed.json',) if receipt else ())+('owned-files.json',) if (root/name).is_file())
            roots.append(root/'models')
        for root in roots:
            for path in root.rglob('*'):
                if path.is_file():files.append(path)
                if len(files)>4096:return None
        language_tool=info.identifier in {'tesseract','ocrmypdf','paddleocr'}
        signature={'app':__version__,'program':info.identifier,'version':info.version,
                   'languages':tuple(info.languages) if language_tool else (),
                   'selected':config.ocr_languages if language_tool else '',
                   'files':sorted(file_stamp(path) for path in set(files))}
        return hashlib.sha256(json.dumps(signature,sort_keys=True).encode()).hexdigest()
    except (OSError,ValueError):return None


def language_fingerprints(info,config,codes):
    if info.identifier not in {'tesseract','ocrmypdf'}:return {}
    root=config.ocr_tessdata or check_value(info,'model_folder')
    if not root:return {}
    result={}
    for code in codes:
        if not re.fullmatch(r'[A-Za-z_]{2,30}(?:/[A-Za-z_]{2,30})?',code):continue
        try:
            values=[__version__,info.identifier,info.version,file_stamp(info.path),file_stamp(Path(root)/(code+'.traineddata'))]
            tess=config.tesseract_executable or dict(info.checks).get('Tesseract','')
            if info.identifier=='ocrmypdf' and tess:values.append(file_stamp(tess))
            result[code]=hashlib.sha256(json.dumps(values).encode()).hexdigest()
        except (OSError,ValueError):continue
    return result


class ProofStore:
    def __init__(self, path):
        self.path=Path(path)
        self.lock=threading.RLock()

    def read(self):
        try:
            if self.path.is_symlink() or self.path.stat().st_size>1024**2:return {}
            data=json.loads(self.path.read_text(encoding='utf-8'))
            tools=data.get('tools',{}) if data.get('schema')==1 else {}
            return {key:value for key,value in tools.items() if isinstance(value,dict) and isinstance(value.get('info'),dict)} if isinstance(tools,dict) else {}
        except (OSError,ValueError,AttributeError):return {}

    def latest(self):
        result={}
        for key,entry in self.read().items():
            try:
                raw=entry['info']
                raw={field.name:raw[field.name] for field in fields(type_hint()) if field.name in raw}
                for name in ('settings','languages','checks','ready_languages'):
                    if name in raw:raw[name]=tuple(tuple(x) if isinstance(x,list) else x for x in raw[name])
                info=type_hint()(**raw)
                if info.identifier==key:result[key]=info
            except (ValueError,KeyError,TypeError):continue
        return result

    def proven(self, info, config):
        entry=self.read().get(info.identifier,{})
        current=fingerprint(info,config)
        previous=self.latest().get(info.identifier)
        if current and entry.get('fingerprint')==current and previous and previous.functional:
            return replace(info,functional=True,ready_languages=previous.ready_languages,
                           function_checked_at=previous.function_checked_at)
        valid=self.valid_languages(info,config)
        if previous and set(config.ocr_languages.split('+'))<=set(valid):
            return replace(info,functional=True,ready_languages=valid,function_checked_at=previous.function_checked_at)
        return None

    def valid_languages(self,info,config):
        entry=self.read().get(info.identifier,{})
        previous=self.latest().get(info.identifier)
        if previous is None or not previous.functional:return ()
        expected=entry.get('models',{})
        actual=language_fingerprints(info,config,previous.ready_languages)
        return tuple(code for code in previous.ready_languages if actual.get(code) and actual[code]==expected.get(code))

    def remember(self, info, config):
        with self.lock:
            values=self.read()
            values[info.identifier]={'fingerprint':fingerprint(info,config) if info.functional else None,
                                     'models':language_fingerprints(info,config,info.ready_languages) if info.functional else {},
                                     'info':asdict(info)}
            self.path.parent.mkdir(parents=True,exist_ok=True)
            descriptor,name=tempfile.mkstemp(prefix='tool-proof-',suffix='.tmp',dir=self.path.parent)
            try:
                with os.fdopen(descriptor,'w',encoding='utf-8') as out:
                    json.dump({'schema':1,'tools':values},out,ensure_ascii=False)
                os.replace(name,self.path)
            finally:
                Path(name).unlink(missing_ok=True)

    def invalidate(self, key, reason):
        info=self.latest().get(key)
        if info is not None:
            from .config.settings import Config
            self.remember(replace(info,functional=False,**state_key('error'),message=reason,ready_languages=()),Config())


def type_hint():
    # Avoid the external_tools -> provider -> proof import cycle.
    from .external_tools import ToolInfo
    return ToolInfo
