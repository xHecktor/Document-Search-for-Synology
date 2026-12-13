"""One language catalog; engine support is distinct from local functional proof."""
from dataclasses import dataclass

from PySide6.QtCore import QObject

from .language_names import language_name
from .tesseract_languages import CATALOG


class OcrLanguageTexts(QObject):
    pass


def tesseract_catalog():
    return CATALOG.copy()


@dataclass(frozen=True)
class Language:
    code: str
    name: str
    supported: bool
    installed: bool
    ready: bool
    engines: tuple = ()

    @property
    def status(self):
        if not self.supported:return OcrLanguageTexts.tr("Not supported")
        if self.ready and len(self.engines)==1:return OcrLanguageTexts.tr("Ready with %1").replace('%1',self.engines[0])
        if self.ready and self.engines:
            #: %1 and %2 are OCR engines, for example Paddle and Tesseract.
            return OcrLanguageTexts.tr("Ready with %1 / with %2").replace('%1',self.engines[0]).replace('%2',' / '.join(self.engines[1:]))
        if self.ready:return OcrLanguageTexts.tr("Installed and ready to use")
        if self.installed:return OcrLanguageTexts.tr("Installed, present")
        return OcrLanguageTexts.tr("Model missing")


def languages(engine, states=None, selected='deu+eng'):
    """Limit support and proofs to the requested engine, retaining saved codes."""
    from .paddle_families import FAMILIES
    states=states or {};catalog=tesseract_catalog()
    paddle_codes={code for family in FAMILIES.values() for code,lang in family.languages}
    keys=('paddleocr','tesseract') if engine=='auto' else (engine,)
    supported_codes=(set(catalog) if 'tesseract' in keys else set()) | (paddle_codes if 'paddleocr' in keys else set())
    relevant={key:states[key] for key in keys if key in states}
    codes=supported_codes|set(filter(None,selected.split('+')))
    for info in relevant.values():codes.update(info.languages)
    result=[]
    for code in codes-{'osd'}:
        supported=code in supported_codes or any(code in info.languages for info in relevant.values())
        providers=[];installed=False
        for key,label in (('paddleocr','Paddle'),('tesseract','Tesseract')):
            info=relevant.get(key)
            if info:
                installed|=code in info.languages
                if info.functional and code in (info.ready_languages or (('deu','eng') if key=='tesseract' or set(info.languages)=={'deu','eng'} else ())):providers.append(label)
        result.append(Language(code,language_name(code),supported,installed,bool(providers),tuple(providers)))
    return tuple(sorted(result,key=lambda x:(x.code not in {'deu','eng'},x.name)))
