"""Optional native OCR installs, explicit prerequisites and verified package ownership."""
from dataclasses import replace
import json
import os
from pathlib import Path
import re
import shutil
import threading
import urllib.request

from ..errors import ConfigurationError,SearchError,UserCancelled
from ..external_tools import ToolInfo,ToolPlan,stamp,version,latest_winget
from ..tool_processes import run
from ..tool_registry import installed_programs,refreshed_environment
from ..tool_usage import using,updating
from . import discovery
from .tool_models import install_models,needs_formats
from .tool_selftest import tesseract_test,ocr_test

TESS_ID='tesseract-ocr.tesseract'
UV_ID='astral-sh.uv'
PYPI='https://pypi.org/simple'


def standard_receipt(directory):
    """uv upgrade also inherits receipt options; require an ordinary PyPI tool."""
    try:
        import tomllib
        receipt=Path(directory)/'uv-receipt.toml'
        if receipt.is_symlink() or not receipt.is_file() or receipt.stat().st_size>65536:return False
        data=tomllib.loads(receipt.read_text(encoding='utf-8'))
        tool=data['tool']
        if set(data)!={'tool'} or not set(tool)<={'requirements','entrypoints','python','options'}:return False
        requirements=tool['requirements']
        if len(requirements)!=1:return False
        requirement=requirements[0]
        if isinstance(requirement,str):
            if not re.fullmatch(r'ocrmypdf(?:==\d+\.\d+\.\d+)?',requirement):return False
        elif (not isinstance(requirement,dict) or not set(requirement)<={'name','specifier'}
                or requirement.get('name')!='ocrmypdf'
                or not re.fullmatch(r'(?:==\d+\.\d+\.\d+)?',requirement.get('specifier',''))):return False
        options=tool.get('options',{})
        allowed={'index-url':PYPI,'default-index':PYPI,'python-preference':'only-managed'}
        for key,value in options.items():
            if key=='index':
                if not isinstance(value,list) or len(value)!=1:return False
                index=value[0]
                if (not isinstance(index,dict) or not set(index)<={'name','url','default','explicit','format','authenticate'}
                        or index.get('url','').rstrip('/')!=PYPI or index.get('default') is not True
                        or index.get('explicit',False) is not False or index.get('format','simple')!='simple'
                        or index.get('authenticate','auto') not in {'auto','never'}):return False
            elif key not in allowed or value!=allowed[key]:return False
        python=tool.get('python')
        if python and (not isinstance(python,str) or not re.fullmatch(r'(?:cpython@)?3\.\d+(?:\.\d+)?',python)):return False
        entries=tool['entrypoints']
        return len(entries)==1 and entries[0].get('name') in {'ocrmypdf','ocrmypdf.exe'}
    except (ImportError,OSError,ValueError,TypeError,KeyError,AttributeError):return False


def latest_ocr(event):
    from ..installer_updates import NoRedirect,_read_limited
    request=urllib.request.Request('https://pypi.org/pypi/ocrmypdf/json',headers={'User-Agent':'SynologyDocumentSearch'})
    try:
        with urllib.request.build_opener(NoRedirect()).open(request,timeout=8) as response:
            data=json.loads(_read_limited(response,2*1024*1024,cancelled=event))
        result=data['info']['version'];version(result)
        if not any(not item.get('yanked',False) for item in data.get('urls',[])):raise ValueError()
        return result
    except UserCancelled:raise
    except (SearchError,OSError,ValueError,KeyError,TypeError):
        raise ConfigurationError('Die offizielle OCRmyPDF-Versionsquelle ist nicht prüfbar.') from None


def winget_command(operation,package,available,*,scope='user'):
    from ..installation_scope import scope_arguments
    return ('winget',operation,'--id',package,'--exact','--source','winget','--version',available,
            '--interactive','--accept-source-agreements','--accept-package-agreements','--disable-interactivity')+scope_arguments(scope)


def uv_environment():
    env=refreshed_environment()
    # Keep only location selectors needed to identify the user's existing tool.
    for key in tuple(env):
        if key.startswith('UV_') and key not in {'UV_TOOL_DIR','UV_TOOL_BIN_DIR'}:env.pop(key)
    env['NO_COLOR']='1';env['UV_NO_PROGRESS']='1'
    return env


def tesseract_version(text):
    """Read the executable's version without confusing it with Leptonica."""
    for line in text.splitlines()[:8]:
        name = re.search(r'\btesseract\b', line, re.I)
        if name is None:
            continue
        # Banners include 'tesseract v5.5.0.20241111' and
        # 'Tesseract Open Source OCR Engine v5.5.0'.
        match = re.search(r'(?<![A-Za-z0-9])v?(\d+\.\d+\.\d+(?:\.\d+){0,2})(?!\d)',
                          line[name.end():], re.I)
        if match:
            return match[1]
    return ''


def registry_tesseract_path_matches(binary, row):
    """Bind a missing InstallLocation to Tesseract's actual NSIS uninstaller."""
    try:
        executable=Path(binary).resolve()
        directory=executable.parent
        location=row.get('InstallLocation','').strip()
        if location:
            return directory==Path(location).resolve()
        icon=row.get('DisplayIcon','').strip()
        uninstall=row.get('UninstallString','').strip()
        # The official Tesseract NSIS installer registers its uninstaller
        # as both DisplayIcon and UninstallString, not tesseract.exe.
        # Permit an icon index and NSIS silent /S, but no arbitrary commands.
        icon_match=re.fullmatch(r'"([^"]+\.exe)"(?:,\s*-?\d+)?|(.+?\.exe)(?:,\s*-?\d+)?',icon,re.I)
        uninstall_match=re.fullmatch(r'"([^"]+\.exe)"(?:\s+/S)?|(.+?\.exe)(?:\s+/S)?',uninstall,re.I)
        if not icon_match or not uninstall_match:
            return False
        icon_path=Path(icon_match[1] or icon_match[2])
        uninstaller=Path(uninstall_match[1] or uninstall_match[2])
        if (not icon_path.is_absolute() or not uninstaller.is_absolute()
                or uninstaller.name.casefold()!='tesseract-uninstall.exe'
                or not uninstaller.is_file()):
            return False
        resolved_uninstaller=uninstaller.resolve()
        return (icon_path.resolve()==resolved_uninstaller
                and resolved_uninstaller.parent==directory)
    except (OSError,ValueError,TypeError):
        return False


class NativeProvider:
    windows_only=True
    def __init__(self,config,*,runner=run,finder=discovery.find_tool,registry=installed_programs,
                 which=None,platform=None,latest=latest_winget,ocr_latest=latest_ocr,receipt_validator=standard_receipt):
        self.config=config;self.runner=runner;self.finder=finder;self.registry=registry
        self.which=which or (lambda name:shutil.which(name,path=refreshed_environment().get('PATH','')))
        self.platform=platform or os.name;self.latest=latest;self.ocr_latest=ocr_latest
        self.receipt_validator=receipt_validator

    def locate(self,name,configured=''):
        found=self.finder(name,configured)
        if found or configured:return found
        return self.which(name)

    def call(self,command,event,**options):
        options.setdefault('env',uv_environment())
        return self.runner(command,event,**options)

    def actual_version(self,path,event):
        with using(self.identifier):code,text=self.call([path,'--version'],event,timeout=15)
        if self.identifier=='tesseract':
            actual=tesseract_version(text)
        else:
            match=re.search(r'^\s*(\d+\.\d+\.\d+)\s*$',text,re.M)
            actual=match[1] if match else ''
        if code or not actual:raise ConfigurationError('Die Version des verwendeten Programms ist nicht lesbar.')
        return actual

    def unsupported(self):
        return ToolInfo(self.identifier,status='Update nicht prüfbar',message='Automatische Einrichtung wird unter Windows angeboten.',checked_at=stamp())


class TesseractProvider(NativeProvider):
    identifier='tesseract'

    def languages(self,path,event,config=None):
        config=config or self.config
        code,text=self.call([path,'--list-langs'],event,timeout=15,env=discovery.environment(path,config.ocr_tessdata))
        if code:raise ConfigurationError('Die Tesseract-Sprachmodelle sind nicht lesbar.')
        match=re.search(r'available languages in "([^"\r\n]+)"',text)
        self.model_path=match[1] if match else ''
        self.discovered_language_models=tuple(line.strip() for line in text.splitlines() if re.fullmatch(r'[A-Za-z_]{2,30}(?:/[A-Za-z_]{2,30})?',line.strip()))
        return tuple(line.strip() for line in text.splitlines() if re.fullmatch('[A-Za-z_]{2,20}',line.strip()))

    def managed_version(self,path,actual,event):
        candidates=[]
        for row in self.registry():
            package=row.get('DisplayVersion','')
            publisher=re.sub('[^a-z]','',row.get('Publisher','').casefold())
            if ('tesseract' not in row.get('DisplayName','').casefold()
                    or row.get('RegistryKey')!='Tesseract-OCR'
                    or publisher not in {'tesseractocrcommunity','tesseractocr','ubmannheim'}):continue
            try:
                if not registry_tesseract_path_matches(path,row) or version(package)[:3]!=version(actual)[:3]:continue
            except (OSError,ConfigurationError):continue
            candidates.append(package)
        if len(set(candidates))!=1 or not self.which('winget'):return ''
        code,text=self.call(['winget','list','--id',TESS_ID,'--exact','--source','winget','--disable-interactivity'],event,timeout=15)
        matches=re.findall(re.escape(TESS_ID)+r'\s+(\d+(?:\.\d+){1,4})(?:\s|$)',text)
        if code or len(matches)!=1:return ''
        listed=matches[0]
        # Official packages may map ARP 5.5.3.20260724 to PackageVersion 5.5.3.
        # Keep the package version for upgrades and the binary version for OCR.
        same=version(listed)==version(candidates[0]) or len(listed.split('.'))==3 and version(listed)[:3]==version(candidates[0])[:3]
        return listed if same else ''

    def probe(self,event,*,updates=True):
        if self.platform!='nt':return self.unsupported()
        info=ToolInfo(self.identifier,checked_at=stamp(),status='Update nicht prüfbar')
        stage='Programmpfad'
        try:
            path=self.locate('tesseract',self.config.tesseract_executable)
            if not path:
                registered=any('tesseract' in row.get('DisplayName','').casefold() for row in self.registry())
                if registered or self.config.tesseract_executable:
                    return replace(info,installed=True,path=self.config.tesseract_executable,status='Programmpfad nicht gefunden',
                        message='Registriertes oder konfiguriertes Tesseract zuerst zuordnen. Keine weitere Kopie wird installiert.')
                return replace(info,installed=False,source='WinGet',status='Optional, nicht installiert',
                    action='Installieren' if self.which('winget') else '',message='' if self.which('winget') else 'WinGet fehlt. Offizielle Tesseract-Einrichtung verwenden.')
            from ..installation_scope import tool_scope
            info=replace(info,installed=True,path=str(path),scope=tool_scope(str(path),self.registry()),status='Fehlerhafte Installation')
            info=replace(info,checks=(('Programmpfad','Gefunden'),))
            stage='Ausführbarkeit'
            with using(self.identifier):code,text=self.call([str(path),'--version'],event,timeout=15)
            if code:raise ConfigurationError('Die Versionsabfrage wurde nicht erfolgreich beendet.')
            info=replace(info,checks=info.checks+(('Ausführbarkeit','Bestätigt'),))
            stage='Version'
            actual=tesseract_version(text)
            if not actual:raise ConfigurationError('Versionsformat nicht erkannt.')
            info=replace(info,version=actual,validated=True,status='Update nicht prüfbar',source='Manuell oder benutzerdefiniert',checks=info.checks+(('Version','Vorhanden'),))
            stage='Sprachpakete'
            languages=self.languages(str(path),event)
            missing=({'deu','eng'}|set(self.config.ocr_languages.split('+')))-set(languages)
            info=replace(info,checks=info.checks+(('Modellordner',getattr(self,'model_path','') or self.config.ocr_tessdata or 'Nicht bestätigt'),),languages=languages,message='Sprachen: '+(', '.join(languages) or 'keine'))
            info=replace(info,checks=info.checks+(('Sprachpakete','Unvollständig' if missing else 'Deutsch und Englisch vorhanden'),))
            if version(actual)<version('4.1.1'):
                info=replace(info,status='Nicht unterstützte Version',message=info.message+'. Mindestens Tesseract 4.1.1 erforderlich.')
            if missing:
                from .languages import tesseract_catalog
                supported=missing<=set(tesseract_catalog()) and version(actual)>=version('4.1.1')
                info=replace(info,status='Sprachmodelle fehlen',action='Sprachen ergänzen' if supported else '',
                    message=info.message+'. Fehlend: '+', '.join(sorted(missing))+'. Offizielle tessdata_fast-Modelle verwenden; eigene Modelle bleiben erhalten.')
            repair_formats=needs_formats(self.config)
            if repair_formats and not missing:
                info=replace(info,status='Modellkonfiguration fehlt',action='Sprachen ergänzen',
                    message=info.message+'. Ausgabeprofile im eigenen App-Modellordner nach Bestätigung ergänzen.')
            stage='Installationsherkunft'
            package=self.managed_version(str(path),actual,event)
            if not package:return replace(info,checks=info.checks+(('Installationsherkunft','Nicht sicher zuordenbar'),))
            info=replace(info,package_version=package,source='WinGet-Zuordnung')
            info=replace(info,checks=info.checks+(('Installationsherkunft','WinGet-Zuordnung'),))
            stage='Updatequelle'
            if not updates:return info
            available=self.latest(TESS_ID,event)
            if version(available)>version(package):return replace(info,available=available,status='Update verfügbar',action='Aktualisieren')
            return replace(info,available=available,status=info.status if missing or repair_formats or version(actual)<version('4.1.1') else 'Aktuell')
        except UserCancelled:raise
        except (SearchError,OSError,ValueError):
            status=('Sprachprüfung fehlgeschlagen' if stage=='Sprachpakete' else 'Update nicht prüfbar' if info.validated
                    else 'Versionsformat nicht erkannt' if stage=='Version'
                    else 'Fehlerhafte Installation' if stage=='Ausführbarkeit' else 'Programmpfad nicht prüfbar')
            return replace(info,status=status,checks=info.checks+((stage,'Nicht bestätigt'),),
                message=(info.message+'. ' if info.message else '')+stage+' konnte nicht vollständig geprüft werden. Unbekannte Herkunft allein bedeutet keinen Programmdefekt.')

    def prepare(self,event):
        info=self.probe(event)
        if info.installed is False:
            if not self.which('winget'):raise ConfigurationError('WinGet fehlt.')
            info=replace(info,available=self.latest(TESS_ID,event));operation='install'
        elif info.action=='Aktualisieren':operation='upgrade'
        elif info.action=='Sprachen ergänzen':operation=''
        else:raise ConfigurationError(info.message or 'Keine bestätigte Tesseract-Aktion verfügbar.')
        from ..installation_scope import application_scope
        scope=info.scope if info.installed else application_scope()
        info=replace(info,scope=scope)
        command=winget_command(operation,TESS_ID,info.available,scope=scope) if operation else ()
        payload=None;explanation='Tesseract über die bestätigte WinGet-Zuordnung einrichten beziehungsweise aktualisieren. Systemmodelle bleiben unberührt. '
        if info.installed and info.validated and (not ({'deu','eng'}|set(self.config.ocr_languages.split('+')))<=set(info.languages) or needs_formats(self.config)):
            from .tessdata import prepare
            payload=prepare(self,event)
            explanation+=f'Vollständiger App-Modellordner: {len(payload.files)} bisher erreichbare Sprachen kopieren, Platzbedarf {payload.size:,} Bytes, anschließend bestätigte neue Modelle ergänzen. Umstellen erst nach vollständiger Erkennungsprüfung.'
        else:
            explanation+='Eine nötige Übernahme der danach verfügbaren Systemsprachen wird mit ihrem tatsächlichen Platzbedarf gesondert angeboten.'
        return ToolPlan(info,command,self.config,explanation,payload=payload)

    def execute(self,plan,event,progress=lambda text:None):
        with updating('tesseract','ocrmypdf'):
            current=self.probe(event,updates=False)
            if (current.path,current.version,current.package_version,current.installed)!=(plan.info.path,plan.info.version,plan.info.package_version,plan.info.installed):
                raise ConfigurationError('Die Tesseract-Installation hat sich geändert. Erneut prüfen.')
            if plan.command:
                if current.installed and current.source!='WinGet-Zuordnung':raise ConfigurationError('Die WinGet-Zuordnung ist nicht mehr bestätigt.')
                progress('Installiere oder aktualisiere Tesseract')
                code,_=self.call(plan.command,event,timeout=None,foreign_setup=True)
                fresh=replace(self.config,tesseract_executable='' if not current.installed else current.path)
                info=self.__class__(fresh,runner=self.runner,finder=self.finder,registry=self.registry,which=self.which,platform=self.platform,
                    latest=self.latest,ocr_latest=self.ocr_latest).probe(threading.Event(),updates=False)
                if code not in (0,3010) or not info.validated or info.source!='WinGet-Zuordnung' or not info.package_version or version(info.package_version)<version(plan.info.available):
                    return replace(info,status='Einrichtung nicht bestätigt',functional=False,message=f'WinGet-Ergebnis {code}; tatsächliche Version und Windows-Neustart prüfen.')
            else:info=current
            if event.is_set():return replace(info,status='Weitere Schritte gestoppt',functional=False)
            try:
                config=replace(self.config,tesseract_executable=info.path)
                missing=({'deu','eng'}|set(config.ocr_languages.split('+')))-set(info.languages)
                if missing or needs_formats(config):
                    if plan.payload is None:
                        return replace(info,functional=False,action='Sprachen ergänzen',status='Sprachübernahme bestätigen',message='Tesseract eingerichtet. Vollständigen Modellordner jetzt mit tatsächlichem Platzbedarf bestätigen.')
                    from .tessdata import copy_models,verify_complete
                    from .languages import tesseract_catalog
                    copied=copy_models(plan.payload,event,progress)
                    selected=({'deu','eng','osd'}|set(config.ocr_languages.split('+')))-set(plan.payload.previous)
                    if not selected<=set(tesseract_catalog()):raise ConfigurationError('Für eigene Sprachcodes fehlt eine bestätigte Quelle.')
                    install_models(event,directory=copied,languages=tuple(sorted(selected)),progress=progress)
                    candidate=replace(config,ocr_tessdata=copied)
                    verify_complete(self,plan.payload,event)
                    config=candidate
                progress('Prüfe Ergebnis und synthetische Texterkennung')
                languages=self.languages(info.path,event,config)
                if not {'deu','eng'}<=set(languages):raise ConfigurationError('Deutsch und Englisch sind nach der Einrichtung nicht verfügbar.')
                try:
                    tesseract_test(info.path,config,event,self.call)
                except UserCancelled:
                    return replace(info,status='Weitere Schritte gestoppt',functional=False)
                except (SearchError,OSError,ValueError):
                    return replace(info,status='Installiert, Funktionsprüfung fehlgeschlagen',message='Tatsächliche Version erkannt; synthetische OCR-Prüfung nicht bestätigt.',functional=False)
                message='Version, Deutsch und Englisch sowie synthetische Texterkennung geprüft.'
                status='Vorhanden'
                if self.locate('ocrmypdf',config.ocr_executable):
                    try:ocr_test(config,event)
                    except UserCancelled:
                        return replace(info,status='Weitere Schritte gestoppt',functional=False)
                    except (SearchError,OSError,ValueError):
                        status='Bereit'
                        message+=' Die kombinierte OCRmyPDF-Prüfung ist fehlgeschlagen. OCRmyPDF und weitere Voraussetzungen prüfen.'
                return replace(info,languages=languages,status=status,action='',functional=True,ready_languages=tuple(config.ocr_languages.split('+')),
                    settings=(('tesseract_executable',info.path),('ocr_tessdata',config.ocr_tessdata)),
                    message=message)
            except UserCancelled:
                return replace(info,status='Weitere Schritte gestoppt',functional=False)
            except (SearchError,OSError,ValueError):
                return replace(info,status='Installiert, Sprachprüfung offen',functional=False,
                    message='Die tatsächliche Version wurde erkannt. Sprachmodelle oder synthetische Prüfung konnten nicht abgeschlossen werden; keine eigenen Modelle wurden überschrieben.')


class OcrProvider(NativeProvider):
    identifier='ocrmypdf'

    def uv_path(self,event):
        path=self.locate('uv')
        if not path:return None
        code,text=self.call([path,'--version'],event,timeout=10)
        return path if not code and re.search(r'^uv \d+\.\d+\.\d+',text) else None

    def uv_state(self,uv,event):
        code,text=self.call([uv,'--no-config','tool','list','--show-paths','--show-version-specifiers','--show-with','--show-extras'],event,timeout=15)
        if code:raise ConfigurationError('Die isolierte uv-Installation konnte nicht geprüft werden.')
        lines=text.splitlines();entries=[];seen=False
        for index,line in enumerate(lines):
            match=re.fullmatch(r'ocrmypdf v(\d+\.\d+\.\d+)(?: \[required: ([^\]]+)\])? \((.+)\)',line.strip())
            if not match:
                if line.strip().startswith('ocrmypdf '):raise ConfigurationError('Die vorhandene uv-Installation hat eigene Vorgaben. Keine zweite Kopie wird angelegt.')
                continue
            seen=True
            if not self.receipt_validator(match[3]):raise ConfigurationError('Die uv-Installation hat eigene oder nicht lesbare Quellen und Vorgaben. Aktualisierung manuell prüfen.')
            for entry in lines[index+1:]:
                if not entry.startswith('- '):break
                executable=re.fullmatch(r'- ocrmypdf(?:\.exe)? \((.+)\)',entry)
                if executable:entries.append((match[1],match[2] or '',executable[1]))
        if len(entries)>1 or seen and not entries:raise ConfigurationError('Die vorhandenen uv-Programme sind nicht eindeutig zuordenbar.')
        return entries[0] if entries else None

    def installed(self,event):
        uv=self.uv_path(event);managed=self.uv_state(uv,event) if uv else None
        path=self.locate('ocrmypdf',self.config.ocr_executable)
        # A just-installed tool need not be on this process's old PATH yet.
        if not path and not self.config.ocr_executable and managed and Path(managed[2]).is_file():path=managed[2]
        return path,uv,managed

    def probe(self,event,*,updates=True):
        if self.platform!='nt':return self.unsupported()
        info=ToolInfo(self.identifier,checked_at=stamp(),status='Update nicht prüfbar')
        try:
            # Read the active binary before manager probes, preserving its version offline.
            path=self.locate('ocrmypdf',self.config.ocr_executable)
            if path:
                info=replace(info,installed=True,path=str(path),status='Fehlerhafte Installation')
                info=replace(info,version=self.actual_version(str(path),event),validated=True,status='Update nicht prüfbar',source='Manuell, pip oder pipx')
            path,uv,managed=self.installed(event)
            if not path:
                if self.config.ocr_executable or managed:
                    return replace(info,installed=True,status='Programmpfad nicht gefunden',message='Vorhandene oder konfigurierte Installation zuerst reparieren. Keine weitere Kopie wird installiert.')
                if not uv and (self.locate('uv') or any(row.get('DisplayName','').casefold() in {'uv','astral uv'} for row in self.registry())):
                    return replace(info,installed=False,status='uv-Installation prüfen',message='uv ist vorhanden oder registriert, aber nicht ausführbar. Die bestehende Installation zuerst reparieren; keine zweite Kopie wird angelegt.')
                return replace(info,installed=False,source='Isoliertes uv-Tool',status='Optional, nicht installiert',
                    action='Installieren' if uv else 'uv installieren' if self.which('winget') else '',
                    message='OCRmyPDF benötigt Tesseract mit Deutsch und Englisch. '+('uv vorhanden.' if uv else 'uv fehlt und wird als eigene Voraussetzung angeboten.'))
            if not info.validated:
                info=replace(info,installed=True,path=str(path),version=self.actual_version(str(path),event),validated=True,status='Update nicht prüfbar')
            tess=self.locate('tesseract',self.config.tesseract_executable)
            if tess:
                model=self.config.ocr_tessdata
                if not model:
                    code,text=self.call([tess,'--list-langs'],event,timeout=15,env=discovery.environment(tess,''))
                    match=re.search(r'available languages in "([^"\r\n]+)"',text) if not code else None
                    model=match[1] if match else ''
                info=replace(info,checks=info.checks+(('Tesseract',tess),('Modellordner',model)))
            if not managed or Path(managed[2]).resolve()!=Path(path).resolve() or version(managed[0])!=version(info.version):
                return replace(info,message='Keine sichere uv-Zuordnung zum verwendeten Programm. Benutzerdefinierte, pip- und pipx-Installationen bleiben erhalten.')
            pin=managed[1]
            # Only a simple equality pin may be explicitly migrated. Arbitrary custom
            # requirements, URL sources, extras and constraints stay manual.
            if pin and not re.fullmatch(r'==\d+\.\d+\.\d+',pin):
                return replace(info,source='uv mit eigenen Vorgaben',message='Benutzerdefinierte uv-Anforderungen nicht automatisch ersetzen.')
            info=replace(info,source='Isoliertes uv-Tool'+(' mit Versionspin' if pin else ''))
            chain=discovery.probe(replace(self.config,ocr_executable=str(path),ocr_engine="tesseract"),event)
            info=replace(info,languages=chain.languages,message=chain.message)
            if not updates:return info
            available=self.ocr_latest(event)
            newer=version(available)>version(info.version)
            return replace(info,available=available,status='Update verfügbar' if newer else 'Aktuell' if chain.ready else 'Voraussetzungen prüfen',
                action=('Pin lösen und aktualisieren' if pin else 'Aktualisieren') if newer else '')
        except UserCancelled:raise
        except (SearchError,OSError,ValueError):
            return replace(info,status='Update nicht prüfbar' if info.validated else 'Fehlerhafte Installation',
                message='Programm, uv-Zuordnung oder offizielle Versionsquelle konnten nicht vollständig geprüft werden.')

    def prepare(self,event):
        info=self.probe(event)
        if info.action=='uv installieren':
            available=self.latest(UV_ID,event)
            return ToolPlan(replace(info,available=available),winget_command('install',UV_ID,available),self.config,
                'Zuerst wird ausschließlich die Voraussetzung uv über das offizielle WinGet-Paket astral-sh.uv installiert. '
                'OCRmyPDF wird anschließend gesondert angeboten. uv kann für isolierte Werkzeuge ein eigenes Python bereitstellen.')
        if info.installed is False:operation='install'
        elif info.action in {'Aktualisieren','Pin lösen und aktualisieren'}:operation='upgrade'
        else:raise ConfigurationError(info.message or 'Keine bestätigte OCRmyPDF-Aktion verfügbar.')
        tess=self.locate('tesseract',self.config.tesseract_executable)
        if not tess:raise ConfigurationError('Zuerst Tesseract über die eigene Aktion installieren und Deutsch sowie Englisch prüfen.')
        code,text=self.call([tess,'--list-langs'],event,timeout=15,env=discovery.environment(tess,self.config.ocr_tessdata))
        languages=set(line.strip() for line in text.splitlines())
        if code or not {'deu','eng'}<=languages:raise ConfigurationError('Zuerst bei Tesseract die Sprachen Deutsch und Englisch ergänzen.')
        uv=self.uv_path(event)
        if not uv:raise ConfigurationError('uv fehlt oder seine Version konnte nicht gelesen werden.')
        available=info.available or self.ocr_latest(event)
        pin=info.action=='Pin lösen und aktualisieren'
        command=(uv,'--no-config','tool',('install' if pin else operation),'ocrmypdf',
                 *(('--upgrade',) if pin else ()), '--default-index',PYPI,'--python-preference','only-managed')
        explanation='OCRmyPDF wird als isoliertes uv-Tool aus PyPI eingerichtet. Die App-Umgebung und Conda bleiben unverändert.'
        if pin:explanation+=' Der bestätigte bisherige Versionspin wird dabei ausdrücklich gelöst; anschließend wird die tatsächlich aktive Version geprüft.'
        return ToolPlan(replace(info,available=available),command,self.config,explanation)

    def execute(self,plan,event,progress=lambda text:None):
        with updating('tesseract','ocrmypdf'):
            current=self.probe(event,updates=False)
            if plan.info.action=='uv installieren':
                if self.uv_path(event):return replace(current,status='uv bereits vorhanden',action='Installieren')
                progress('Installiere Voraussetzung uv')
                code,_=self.call(plan.command,event,timeout=None,foreign_setup=True)
                confirmed=self.uv_path(threading.Event())
                if confirmed:
                    probe_code,text=self.call([confirmed,'--version'],threading.Event(),timeout=10)
                    match=re.search(r'^uv (\d+\.\d+\.\d+)',text)
                    confirmed=confirmed if not probe_code and match and version(match[1])>=version(plan.info.available) else None
                return replace(current,status='Voraussetzung uv vorhanden' if code in (0,3010) and confirmed else 'uv-Einrichtung nicht bestätigt',
                    action='Installieren' if confirmed else 'uv installieren',functional=False,
                    message='OCRmyPDF wurde noch nicht installiert. Die eigene OCRmyPDF-Aktion startet den nächsten Schritt.' if confirmed else f'WinGet-Ergebnis {code}; Rechte, Windows-Setup und neue uv-Erkennung prüfen.')
            if (current.installed,current.path,current.version,current.source)!=(plan.info.installed,plan.info.path,plan.info.version,plan.info.source):
                raise ConfigurationError('Die OCRmyPDF-Installation hat sich geändert. Erneut prüfen.')
            uv=self.uv_path(event)
            if not uv or str(uv)!=str(plan.command[0]):raise ConfigurationError('Die aktive uv-Installation hat sich geändert.')
            progress('Installiere oder aktualisiere isoliertes OCRmyPDF')
            code,_=self.call(plan.command,event,timeout=None,foreign_setup=True)
            fresh_event=threading.Event()
            info=self.probe(fresh_event,updates=False)
            if code or not info.validated or not info.source.startswith('Isoliertes uv-Tool') or version(info.version)<version(plan.info.available):
                return replace(info,status='Einrichtung nicht bestätigt',functional=False,message=f'uv-Ergebnis {code}; aktive Version und Versionspin prüfen.')
            if plan.info.action=='Pin lösen und aktualisieren' and info.source.endswith('mit Versionspin'):
                return replace(info,status='Versionspin noch aktiv',functional=False,message='Die neue Version wurde erkannt, der bestätigte Versionspin wurde jedoch nicht gelöst.')
            if event.is_set():return replace(info,status='Weitere Schritte gestoppt',functional=False)
            progress('Prüfe Ergebnis und synthetische OCR-PDF')
            config=replace(self.config,ocr_executable=info.path)
            tess=self.locate('tesseract',config.tesseract_executable)
            if tess:config=replace(config,tesseract_executable=str(tess))
            try:chain=ocr_test(config,event)
            except UserCancelled:return replace(info,status='Weitere Schritte gestoppt',functional=False)
            except (SearchError,OSError,ValueError):
                return replace(info,status='Installiert, Funktionsprüfung fehlgeschlagen',functional=False,
                    message='Die aktive Version wurde erkannt; vollständige Programme- und synthetische OCR-Prüfung nicht bestätigt.')
            return replace(info,status='Vorhanden',action='',functional=True,languages=chain.languages,ready_languages=tuple(config.ocr_languages.split('+')),
                settings=(('ocr_executable',info.path),('tesseract_executable',config.tesseract_executable)),
                message='Aktive Version, Fähigkeiten, Sprachen und synthetische OCR-PDF geprüft.')


def ghostscript(event,*,runner=run,finder=discovery.find_tool,configured=''):
    path=finder('gswin64c',configured) if configured else finder('gswin64c') or finder('gs')
    if not path:return 'Ghostscript nicht erkannt. Für normale PDFs optional; PDF/A nicht verfügbar.'
    code,text=runner([path,'--version'],event,timeout=10)
    match=re.fullmatch(r'\s*(\d+\.\d+(?:\.\d+)?)\s*',text)
    if code or not match:return 'Ghostscript ist vorhanden, aber seine Version ist nicht prüfbar.'
    from .private_temp import private_directory
    from pypdf import PdfReader
    with private_directory(prefix='sds-gs-test-') as folder:
        root=Path(folder);source=root/'synthetisch.ps';output=root/'synthetisch.pdf'
        source.write_text('%!PS\n/Helvetica findfont 20 scalefont setfont 72 720 moveto (SDS 4826) show showpage\n',encoding='ascii')
        code,_=runner([path,'-dSAFER','-dBATCH','-dNOPAUSE','-sDEVICE=pdfwrite','-sOutputFile='+str(output),str(source)],event,timeout=30)
        try:
            checked=not code and output.is_file() and 0<output.stat().st_size<1024**2 and '4826' in (PdfReader(output,strict=True).pages[0].extract_text() or '')
        except (OSError,ValueError,IndexError):checked=False
    return 'Funktionsgeprüft · Ghostscript '+match[1] if checked else 'Ghostscript '+match[1]+' erkannt, Funktionsprüfung fehlgeschlagen. Für normale PDFs optional.'
