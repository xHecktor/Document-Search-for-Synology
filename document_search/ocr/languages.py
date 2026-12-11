"""One language catalog; engine support is distinct from local functional proof."""
from dataclasses import dataclass
from .tesseract_languages import CATALOG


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
        if not self.supported:return 'Nicht unterstützt'
        if self.ready:return 'Bereit mit '+ ' / mit '.join(self.engines) if self.engines else 'Installiert und einsatzbereit'
        if self.installed:return 'Installiert, Vorhanden'
        return 'Modell fehlt'


def languages(engine, states=None, selected='deu+eng'):
    """Limit support and proofs to the requested engine, retaining saved codes."""
    from .paddle_families import FAMILIES,LANGUAGE_NAMES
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
        result.append(Language(code,catalog.get(code,{}).get('name',LANGUAGE_NAMES.get(code,'Eigene Sprache ('+code+')')),supported,installed,bool(providers),tuple(providers)))
    return tuple(sorted(result,key=lambda x:(x.code not in {'deu','eng'},x.name)))
