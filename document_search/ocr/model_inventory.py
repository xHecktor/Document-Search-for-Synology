"""Read-only model inventory. Language defaults never live in this inventory."""
from dataclasses import dataclass,replace
from pathlib import Path
import re

from PySide6.QtCore import QObject

from ..errors import ConfigurationError,UserCancelled
from ..config.legacy_names import LEGACY_STATUS
from ..tool_states import status
from .language_names import language_name
from .languages import tesseract_catalog
from . import tool_models


class ModelInventoryTexts(QObject):
    pass


def action_text(key):
    texts={'repair':lambda:ModelInventoryTexts.tr("Repair"),'adopt':lambda:ModelInventoryTexts.tr("Adopt"),'unmanageable':lambda:ModelInventoryTexts.tr("Not manageable"),
           'setup':lambda:ModelInventoryTexts.tr("Set up"),'remove_package':lambda:ModelInventoryTexts.tr("Remove package"),'remove':lambda:ModelInventoryTexts.tr("Remove"),
           'external':lambda:ModelInventoryTexts.tr("Managed externally"),'install':lambda:ModelInventoryTexts.tr("Install"),'manual':lambda:ModelInventoryTexts.tr("Set up manually")}
    return texts[key]()


def origin_text(key,family=''):
    if key=='copied':return ModelInventoryTexts.tr("Copied from the system; the original stays in the system folder")
    if key=='app':return ModelInventoryTexts.tr("Loaded by the app")
    if key=='unconfirmed':return ModelInventoryTexts.tr("App model folder, origin not confirmed")
    if key=='external':return ModelInventoryTexts.tr("Managed externally; the app does not remove it")
    if key=='catalog':return ModelInventoryTexts.tr("Official bound tessdata_fast catalog")
    if key=='family_own':return ModelInventoryTexts.tr("Own model family %1").replace('%1',family)
    if key=='family_external':return ModelInventoryTexts.tr("External or origin not confirmed")
    if key=='family_official':return ModelInventoryTexts.tr("Official bound model family %1").replace('%1',family)
    return ModelInventoryTexts.tr("Not installed")


def model_mismatch():
    return ModelInventoryTexts.tr("Own model file differs from the bound source")


def custom_model(code):
    #: %1 is the code of a model file the catalog does not know.
    return ModelInventoryTexts.tr("Custom model (%1)").replace('%1',code)


@dataclass(frozen=True)
class ModelLanguage:
    code:str
    name:str
    present:bool=False
    recognized:bool=False
    ready:bool=False
    managed:bool=False
    installable:bool=False
    origin:str=''
    path:str=''
    error:str=''
    shared:bool=False
    family:str=''
    system_missing:bool=False
    languages:tuple=()
    version:str=""
    # Stable facts for program logic; origin and error are display texts.
    copied:bool=False
    unchecked:bool=False

    def __post_init__(self):
        if not self.origin:object.__setattr__(self,'origin',origin_text(''))

    @property
    def installed(self):return self.present or self.recognized
    @property
    def check_unavailable(self):
        # Inventories of earlier releases marked this only by the German text.
        return self.unchecked or self.error.startswith(LEGACY_STATUS['check_impossible'])
    @property
    def status(self):
        if self.error:return self.error if self.check_unavailable else ModelInventoryTexts.tr("Error: %1").replace('%1',self.error)
        if self.ready:return ModelInventoryTexts.tr("Installed and function-checked")
        if self.recognized:return ModelInventoryTexts.tr("Present\npresent")
        if self.present:return ModelInventoryTexts.tr("File present\nrecognition pending")
        return ModelInventoryTexts.tr("Not installed")
    @property
    def action_key(self):
        if self.error and self.managed and self.installable and not self.shared:return 'repair'
        if self.system_missing:return 'adopt'
        if self.error and self.installed and not self.managed:return 'unmanageable'
        if self.present and not self.recognized and self.managed:return 'setup'
        if self.installed:return ('remove_package' if self.shared else 'remove') if self.managed else 'external'
        return 'install' if self.installable else 'manual'
    @property
    def action(self):return action_text(self.action_key)


def inventory(provider,event,previous=None):
    info=provider.probe(event,updates=False)
    if previous and previous.functional and (info.path,info.version,info.languages)==(previous.path,previous.version,previous.languages):
        info=replace(info,functional=True,ready_languages=previous.ready_languages,function_checked_at=previous.function_checked_at or previous.checked_at)
    if info.identifier=='paddleocr':return info,paddle_inventory(provider,info,event)
    rows=tesseract_inventory(provider,info,event)
    if any(row.error for row in rows):info=replace(info,functional=False,**status('check_model_files'))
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
                if i>=4096:raise ConfigurationError(ModelInventoryTexts.tr("The model folder contains too many entries for a safe overview."))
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
        error=model_mismatch() if own_candidate and not verified else ''
        installed=path is not None or code in recognized
        origin=origin_text('copied' if copied else 'app' if managed and not error else 'unconfirmed' if own_candidate else 'external' if installed else 'catalog')
        result.append(ModelLanguage(code,language_name(code,custom_model(code)) if spec else custom_model(code),path is not None,code in recognized,
            code in ready and code in recognized and not error,managed,bool(spec and spec['size']<=tool_models.MAX_MODEL),origin,str(path or ''),error,system_missing=bool(path and system_root and path.is_relative_to(system_root) and code not in recognized),
            copied=copied))
    return tuple(sorted(result,key=lambda row:row.name.casefold()))


def paddle_inventory(provider,info,event):
    from ..component_lifecycle import owned_paddle
    from .paddle_runtime import json_read,specs_from
    from .paddle_checks import installed_keys,ready_keys
    from .paddle_families import FAMILIES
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
        except (OSError,ValueError,KeyError,ConfigurationError):error=ModelInventoryTexts.tr("Model package not confirmed")
    result=[]
    for key,family in FAMILIES.items():
        present=key in keys
        for code,lang in family.languages:
            origin=origin_text('family_own' if managed and present else 'family_external' if present else 'family_official',key)
            state=receipt.get('families',{}).get(key,{})
            problem=error if present else ''
            unchecked=False
            if present and key not in ready and state.get('message'):problem=state['message'];unchecked=state.get('unavailable') is True
            result.append(ModelLanguage(code,language_name(code,code),present,present,key in ready,managed and present,True,origin,error=problem,shared=True,family=key,unchecked=unchecked,
                path=str(Path(root)/'models'/family.model) if root else '',
                version=next((s.revision for s in specs if s.name==family.model),'') if receipt and not error else ''))
    return tuple(sorted(result,key=lambda r:(not r.installed,r.name.casefold(),r.family)))


PACKAGE_NAMES={
    'latin':lambda:ModelInventoryTexts.tr("Latin script"),'eslav':lambda:ModelInventoryTexts.tr("East Slavic languages"),
    'cyrillic':lambda:ModelInventoryTexts.tr("Cyrillic script"),'korean':lambda:ModelInventoryTexts.tr("Korean"),
    'arabic':lambda:ModelInventoryTexts.tr("Arabic script"),'devanagari':lambda:ModelInventoryTexts.tr("Devanagari"),
    'th':lambda:ModelInventoryTexts.tr("Thai"),'el':lambda:ModelInventoryTexts.tr("Greek"),'ta':lambda:ModelInventoryTexts.tr("Tamil"),
    'te':lambda:ModelInventoryTexts.tr("Telugu"),'en':lambda:ModelInventoryTexts.tr("English"),
    'standard':lambda:ModelInventoryTexts.tr("Chinese and Japanese"),
}


def package_name(key):
    name=PACKAGE_NAMES.get(key)
    return name() if name else key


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
        #: %1 is the name of a recognition package.
        title=ModelInventoryTexts.tr("%1 · %n language(s)","",len(members)).replace('%1',package_name(family))
        result.append(replace(first,code=family,name=title,
            present=all(row.present for row in members),recognized=all(row.recognized for row in members),
            ready=all(row.ready for row in members),managed=all(row.managed for row in members),
            languages=tuple((row.code,row.name) for row in members)))
    return tuple(sorted(result,key=lambda row:row.name.casefold()))
