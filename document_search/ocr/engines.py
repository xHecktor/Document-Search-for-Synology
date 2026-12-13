"""Typed OCR engines share the existing protected, cancellable PDF processor."""
from dataclasses import dataclass,replace
import threading
from typing import Protocol,Callable
from pathlib import Path
from ..config.settings import Config
from .engine import OcrResult
from .discovery import OcrToolchain,probe_tesseract
from ..errors import ConfigurationError,UserCancelled

from PySide6.QtCore import QObject


class OcrEngineChoiceTexts(QObject):
    pass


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
            raise ConfigurationError(OcrEngineChoiceTexts.tr("This engine is not approved for automatic processing."))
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
                #: %1 is the program state, %2 a longer explanation.
                if not info.functional:return OcrToolchain('paddle_unavailable',OcrEngineChoiceTexts.tr("PaddleOCR: %1. %2").replace('%2',info.message).replace('%1',info.status),engine=self.identifier)
                missing=set(config.ocr_languages.split('+'))-set(info.ready_languages)
                if missing:return OcrToolchain('language_missing',OcrEngineChoiceTexts.tr("PaddleOCR: ready language models are missing: %1").replace('%1',', '.join(sorted(missing))),engine=self.identifier)
                from .paddle_checks import ready_keys
                from .paddle_runtime import json_read,specs_from
                from .paddle_families import select
                root=provider.active_root();receipt=json_read(root/'installed.json')
                family=select(config.ocr_languages.split('+'),ready_keys(receipt,specs_from(receipt['models'])))
                if not family:return OcrToolchain('language_missing',OcrEngineChoiceTexts.tr("PaddleOCR: The selected languages belong to different model families."),engine=self.identifier)
                if config.ocr_engine == 'auto':
                    from .paddle_checks import check_family, family_binding
                    identity = root, family, family_binding(specs_from(receipt['models']), family)
                    if identity not in self.session_proofs:
                        try:
                            check_family(root, family, cancelled)
                        except ConfigurationError as error:
                            return OcrToolchain('selftest_failed', OcrEngineChoiceTexts.tr("PaddleOCR: session self-test failed. %1").replace('%1', str(error)), engine=self.identifier)
                        self.session_proofs.add(identity)
                #: %1 is a version number, %2 a model family key.
                result=chain(root,OcrEngineChoiceTexts.tr("Ready · PaddleOCR %1 · model family %2 · self-test confirmed").replace('%2',family).replace('%1',info.version),family=family,languages=tuple(config.ocr_languages.split('+')),ready_languages=info.ready_languages)
                if config.ocr_pdfa:
                    from .tools import ghostscript_check
                    from .discovery import find_tool
                    gs_path=find_tool('gswin64c',config.ghostscript_executable) or (None if config.ghostscript_executable else find_tool('gs'))
                    result=replace(result,ghostscript_ready=ghostscript_check(cancelled,configured=config.ghostscript_executable)[0],ghostscript=gs_path or '')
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
        #: %1 explains why PaddleOCR is not used, %2 is the Tesseract state.
        return replace(tess,message=OcrEngineChoiceTexts.tr("Automatic selection: Tesseract. %1 %2").replace('%2',tess.message).replace('%1',paddle.message))
    result=engines[choice].probe(config,event)
    if not result.ready and config.ocr_fallback and choice=='paddleocr':
        alternative=engines['tesseract'].probe(config,event)
        return replace(alternative,message=OcrEngineChoiceTexts.tr("Configured fallback to Tesseract. PaddleOCR is not available. %1").replace('%1',alternative.message))
    return result

def choices():
    return ((OcrEngineChoiceTexts.tr("Automatic (prefer checked PaddleOCR)"),"auto"),("PaddleOCR","paddleocr"),("Tesseract","tesseract"))


class _Choices:
    """(label, key) pairs, translated each time they are read."""
    def __iter__(self):return iter(choices())


CHOICES=_Choices()
