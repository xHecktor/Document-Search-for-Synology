"""Typed OCR engines share the existing protected, cancellable PDF processor."""
from dataclasses import dataclass,replace
import threading
from typing import Protocol,Callable
from pathlib import Path
from ..config.settings import Config
from .engine import OcrResult
from .discovery import OcrToolchain,probe_tesseract
from ..errors import ConfigurationError,UserCancelled

@dataclass(frozen=True)
class Capabilities:
    automatic:bool=True
    searchable_pdf:bool=True
    cpu:bool=True
    page_progress:bool=False
    cancellable:bool=True

class Engine(Protocol):
    identifier:str
    capabilities:Capabilities
    def probe(self,config:Config,cancelled:threading.Event)->OcrToolchain:...
    def process(self,source:Path,destination:Path,config:Config,tools:OcrToolchain,cancelled:threading.Event,*,progress:Callable[[str],None],**options)->OcrResult:...

class LocalEngine:
    def process(self,source,destination,config,tools,cancelled,*,progress=lambda text:None,**options):
        from .engine import process_pdf
        from .progress import observe
        if tools.engine!=self.identifier or not self.capabilities.automatic:
            raise ConfigurationError("Diese Engine ist nicht für automatische Verarbeitung freigegeben.")
        with observe(progress):return process_pdf(source,destination,config,tools,cancelled,**options)

class Tesseract(LocalEngine):
    identifier='tesseract'
    capabilities=Capabilities()
    def probe(self,config,cancelled):
        return probe_tesseract(replace(config,ocr_engine=self.identifier),cancelled)

class Paddle(LocalEngine):
    identifier='paddleocr'
    capabilities=Capabilities(page_progress=True)

    def __init__(self):
        self.session_proofs = set()

    def probe(self,config,cancelled):
        from .paddle_runtime import PaddleProvider,chain
        from ..tool_usage import using
        try:
            with using(self.identifier):
                provider=PaddleProvider(config)
                info=provider.probe(cancelled,updates=False)
                if not info.functional:return OcrToolchain('paddle_unavailable','PaddleOCR: '+info.status+'. '+info.message,engine=self.identifier)
                missing=set(config.ocr_languages.split('+'))-set(info.ready_languages)
                if missing:return OcrToolchain('language_missing','PaddleOCR: einsatzbereite Sprachmodelle fehlen: '+', '.join(sorted(missing)),engine=self.identifier)
                from .paddle_checks import ready_keys
                from .paddle_runtime import json_read,specs_from
                from .paddle_families import select
                root=provider.active_root();receipt=json_read(root/'installed.json')
                family=select(config.ocr_languages.split('+'),ready_keys(receipt,specs_from(receipt['models'])))
                if not family:return OcrToolchain('language_missing','PaddleOCR: Die gewählten Sprachen gehören zu verschiedenen Modellfamilien.',engine=self.identifier)
                if config.ocr_engine == 'auto':
                    from .paddle_checks import check_family, family_binding
                    identity = root, family, family_binding(specs_from(receipt['models']), family)
                    if identity not in self.session_proofs:
                        try:
                            check_family(root, family, cancelled)
                        except ConfigurationError as error:
                            return OcrToolchain('selftest_failed', 'PaddleOCR: Sitzungsselbsttest fehlgeschlagen. '
                                                + str(error), engine=self.identifier)
                        self.session_proofs.add(identity)
                result=chain(root,'Bereit · PaddleOCR '+info.version+' · Modellfamilie '+family+' · Selbsttest bestätigt',family=family,languages=tuple(config.ocr_languages.split('+')),ready_languages=info.ready_languages)
                if config.ocr_pdfa:
                    from .tools import ghostscript
                    from .discovery import find_tool
                    gs_path=find_tool('gswin64c',config.ghostscript_executable) or (None if config.ghostscript_executable else find_tool('gs'))
                    result=replace(result,ghostscript_ready=ghostscript(cancelled,configured=config.ghostscript_executable).startswith('Funktionsgeprüft'),ghostscript=gs_path or '')
                return result
        except ConfigurationError as error:return OcrToolchain('busy',str(error),engine=self.identifier)

ENGINES={'paddleocr':Paddle(),'tesseract':Tesseract()}

def resolve(config,cancelled=None,*,engines=None):
    event=cancelled if cancelled is not None else threading.Event()
    engines=engines if engines is not None else ENGINES
    choice='auto' if config.ocr_engine=='abbyy' else config.ocr_engine
    if choice=='auto':
        paddle=engines['paddleocr'].probe(config,event)
        if paddle.ready:return paddle
        tess=engines['tesseract'].probe(config,event)
        return replace(tess,message='Automatische Auswahl: Tesseract. '+paddle.message+' '+tess.message)
    result=engines[choice].probe(config,event)
    if not result.ready and config.ocr_fallback and choice=='paddleocr':
        alternative=engines['tesseract'].probe(config,event)
        return replace(alternative,message='Eingestellter Rückfall auf Tesseract. PaddleOCR ist nicht verfügbar. '+alternative.message)
    return result

CHOICES=(("Automatisch (geprüftes PaddleOCR bevorzugen)","auto"),("PaddleOCR","paddleocr"),("Tesseract","tesseract"))
