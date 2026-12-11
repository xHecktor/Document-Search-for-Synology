"""Read-only model inventory. Language defaults never live in this inventory."""
from dataclasses import dataclass,replace
from pathlib import Path
import re
from ..errors import ConfigurationError,UserCancelled
from .languages import tesseract_catalog
from . import tool_models


@dataclass(frozen=True)
class ModelLanguage:
    code:str
    name:str
    present:bool=False
    recognized:bool=False
    ready:bool=False
    managed:bool=False
    installable:bool=False
    origin:str='Nicht installiert'
    path:str=''
    error:str=''
    shared:bool=False
    family:str=''
    system_missing:bool=False
    languages:tuple=()
    version:str=""

    @property
    def installed(self):return self.present or self.recognized
    @property
    def status(self):
        if self.error:return self.error if self.error.startswith('Prüfung nicht möglich') else 'Fehler: '+self.error
        if self.ready:return 'Installiert und funktionsgeprüft'
        if self.recognized:return 'Vorhanden\nVorhanden'
        if self.present:return 'Datei vorhanden\nErkennung offen'
        return 'Nicht installiert'
    @property
    def action(self):
        if self.error and self.managed and self.installable and not self.shared:return 'Reparieren'
        if self.system_missing:return 'Übernehmen'
        if self.error and self.installed and not self.managed:return 'Nicht verwaltbar'
        if self.present and not self.recognized and self.managed:return 'Einrichten'
        if self.installed:return ('Paket entfernen' if self.shared else 'Entfernen') if self.managed else 'Extern verwaltet'
        return 'Installieren' if self.installable else 'Manuell einrichten'


def inventory(provider,event,previous=None):
    info=provider.probe(event,updates=False)
    if previous and previous.functional and (info.path,info.version,info.languages)==(previous.path,previous.version,previous.languages):
        info=replace(info,functional=True,ready_languages=previous.ready_languages,function_checked_at=previous.function_checked_at or previous.checked_at)
    if info.identifier=='paddleocr':return info,paddle_inventory(provider,info,event)
    rows=tesseract_inventory(provider,info,event)
    if any(row.error for row in rows):info=replace(info,functional=False,status='Modelldateien prüfen')
    return info,rows


def tesseract_inventory(provider,info,event):
    from .discovery import environment
    catalog=tesseract_catalog();recognized=set(info.languages)|set(getattr(provider,"discovered_language_models",()));roots=[]
    if provider.config.ocr_tessdata:roots.append(Path(provider.config.ocr_tessdata))
    elif info.path:
        code,text=provider.call([info.path,'--list-langs'],event,timeout=15,env=environment(info.path,''))
        if not code:
            match=re.search(r'available languages in "([^"\r\n]+)"',text)
            if match:roots.append(Path(match[1]))
            recognized.update(line.strip() for line in text.splitlines() if re.fullmatch(r'[A-Za-z_]{2,30}(?:/[A-Za-z_]{2,30})?',line.strip()))
    try:owned=tool_models.model_directory()
    except ConfigurationError:owned=None
    if owned and owned not in roots:roots.append(owned)
    system_root=None
    if owned and hasattr(provider,"locate") and provider.config.ocr_tessdata and Path(provider.config.ocr_tessdata).resolve()==owned.resolve():
        from .tessdata import listing
        try:system_root,system_codes=listing(provider,event,system=True)
        except (ConfigurationError,OSError,ValueError):system_codes=()
        if system_root and system_root not in roots:roots.append(system_root)
    found={}
    for root in roots:
        # No reads of model contents or traversal through external junctions.
        if root.is_symlink() or not root.is_dir():continue
        for parent in (root,root/'script'):
            if parent.is_symlink() or not parent.is_dir():continue
            for i,path in enumerate(parent.iterdir()):
                if event.is_set():raise UserCancelled()
                if i>=4096:raise ConfigurationError('Modellordner enthält zu viele Einträge für eine sichere Übersicht.')
                if path.suffix!='.traineddata' or not re.fullmatch('[A-Za-z_]{2,30}',path.stem):continue
                code=('script/' if parent!=root else '')+path.stem
                if path.is_file():found.setdefault(code,path)
    ready=set(info.ready_languages or ('deu','eng')) if info.functional else set()
    result=[]
    for code in set(catalog)|recognized|set(found):
        if event.is_set():raise UserCancelled()
        path=found.get(code);spec=catalog.get(code,{})
        own_candidate=bool(path and owned and path.parent.resolve()==owned.resolve() and code in catalog)
        from .tessdata import copied_model,provenance
        own_candidate=bool(path and owned and (path==owned/(code+'.traineddata')) and (code in catalog or code in provenance(owned)))
        copied=bool(own_candidate and copied_model(path,code))
        verified=bool(own_candidate and (tool_models.verified_model(path,code) or copied))
        origin_record=provenance(owned).get(code,{}) if own_candidate else {}
        tracked=isinstance(origin_record,dict) and origin_record.get('origin') in {'download','system'}
        managed=bool(verified or own_candidate and tracked and code in catalog)
        error='Eigene Modelldatei weicht von der gebundenen Quelle ab' if own_candidate and not verified else ''
        installed=path is not None or code in recognized
        origin=('Aus System kopiert; Original bleibt im Systemordner' if copied else 'Von der App geladen' if managed and not error else 'App-Modellordner, Herkunft nicht bestätigt' if own_candidate else 'Extern verwaltet, keine Entfernung durch die App' if installed else
            'Offizieller gebundener tessdata_fast-Katalog')
        result.append(ModelLanguage(code,spec.get('name','Eigenes Modell ('+code+')'),path is not None,code in recognized,
            code in ready and code in recognized and not error,managed,bool(spec and spec['size']<=tool_models.MAX_MODEL),origin,str(path or ''),error,system_missing=bool(path and system_root and path.is_relative_to(system_root) and code not in recognized)))
    return tuple(sorted(result,key=lambda row:row.name.casefold()))


def paddle_inventory(provider,info,event):
    from ..component_lifecycle import owned_paddle
    from .paddle_runtime import json_read,specs_from
    from .paddle_checks import installed_keys,ready_keys
    from .paddle_families import FAMILIES,LANGUAGE_NAMES
    from . import paddle_models
    root=provider.active_root();keys=();ready=();managed=False;error='';receipt={}
    if root and Path(root).is_dir():
        try:
            receipt=json_read(Path(root)/'installed.json');specs=specs_from(receipt['models'])
            keys=installed_keys(specs)
            paddle_models.verify(Path(root)/'models',specs,event)
            ready=ready_keys(receipt,specs)
            try:owned_paddle(provider,require_inventory=False);managed=True
            except (ConfigurationError,OSError,ValueError):pass
        except UserCancelled:raise
        except (OSError,ValueError,KeyError,ConfigurationError):error='Modellpaket nicht bestätigt'
    catalog=tesseract_catalog();result=[]
    for key,family in FAMILIES.items():
        present=key in keys
        for code,lang in family.languages:
            origin='Eigene Modellfamilie '+key if managed and present else 'Extern oder Herkunft nicht bestätigt' if present else 'Offizielle gebundene Modellfamilie '+key
            state=receipt.get('families',{}).get(key,{})
            problem=error if present else ''
            if present and key not in ready and state.get('message'):problem=state['message']
            result.append(ModelLanguage(code,catalog.get(code,{}).get('name',LANGUAGE_NAMES.get(code,code)),present,present,key in ready,managed and present,True,origin,error=problem,shared=True,family=key,
                path=str(Path(root)/'models'/family.model) if root else '',
                version=next((s.revision for s in specs if s.name==family.model),'') if receipt and not error else ''))
    return tuple(sorted(result,key=lambda r:(not r.installed,r.name.casefold(),r.family)))


PACKAGE_NAMES={
    'latin':'Lateinische Schrift','eslav':'Ostslawische Sprachen','cyrillic':'Kyrillische Schrift',
    'korean':'Koreanisch','arabic':'Arabische Schrift','devanagari':'Devanagari',
    'th':'Thailändisch','el':'Griechisch','ta':'Tamilisch','te':'Telugu',
    'en':'Englisch','standard':'Chinesisch und Japanisch',
}


def packages(rows):
    """Presentation only: one actionable row per shared recognition family."""
    groups={}
    for row in rows:
        groups.setdefault(row.family,[]).append(row)
    result=[]
    for family,members in groups.items():
        if not family:
            result.extend(members);continue
        members=sorted(members,key=lambda row:(row.code not in {'deu','eng','fra'},row.name.casefold()))
        first=members[0]
        names=', '.join(row.name for row in members[:3])+(' …' if len(members)>3 else '')
        title=PACKAGE_NAMES.get(family,family)+' · '+str(len(members))+' Sprachen'
        result.append(replace(first,code=family,name=title,
            present=all(row.present for row in members),recognized=all(row.recognized for row in members),
            ready=all(row.ready for row in members),managed=all(row.managed for row in members),
            languages=tuple((row.code,row.name) for row in members)))
    return tuple(sorted(result,key=lambda row:row.name.casefold()))
