"""Per-family synthetic OCR proof, with explicit glyph coverage."""
from dataclasses import replace
from pathlib import Path
import hashlib

from PySide6.QtCore import QObject

from ..errors import ConfigurationError, UserCancelled
from .paddle_families import FAMILIES, DETECTOR, ORIENTATION, SCHEMA


class PaddleCheckTexts(QObject):
    pass


def check_unavailable(detail):
    return PaddleCheckTexts.tr("Check not possible: %1").replace('%1', detail)


class CheckUnavailable(ConfigurationError):
    """The check could not run here; this is no defect of the model."""

    def __init__(self, detail):
        super().__init__(check_unavailable(detail))


def installed_keys(specs):
    names={spec.name for spec in specs}
    return tuple(key for key,family in FAMILIES.items() if family.model in names and DETECTOR in names)


def family_binding(specs, key):
    from .paddle_runtime import binding
    names={DETECTOR,ORIENTATION,FAMILIES[key].model}
    return binding(tuple(s for s in specs if s.name in names))


def ready_keys(receipt,specs):
    from .paddle_runtime import binding
    if receipt.get('selftest') is not True or receipt.get('proof')!=binding(specs):return ()
    proofs=receipt.get('families')
    if proofs is None:
        # Earlier generations only ever proved the Latin bundle.
        from .paddle_runtime import binding
        return ('latin',) if receipt.get('selftest') is True and receipt.get('proof')==binding(specs) and 'latin' in installed_keys(specs) else ()
    return tuple(key for key in installed_keys(specs) if proofs.get(key,{}).get('proof')==family_binding(specs,key)
                 and proofs[key].get('ready') is True)


def font_for(family):
    from PySide6.QtGui import QFont,QRawFont,QFontDatabase
    available=set(QFontDatabase.families())
    for name in family.fonts:
        if name not in available:continue
        font=QFont(name,48);raw=QRawFont.fromFont(font)
        if raw.isValid() and all(ch.isspace() or raw.supportsCharacter(ord(ch)) for ch in family.text):return font
    raise CheckUnavailable(PaddleCheckTexts.tr("A suitable font for %1 is missing.").replace('%1',family.key))


def check_family(root,key,event):
    from .tool_selftest import ocr_test,synthetic_image
    from .paddle_runtime import chain
    from ..config.settings import Config
    family=FAMILIES[key];font=font_for(family)
    code=next(code for code,lang in family.languages if code!='eng') if key!='en' else 'eng'
    tools=chain(root,family=key,languages=(code,))
    config=Config(ocr_engine='paddleocr',ocr_languages=code,ocr_rotate_pages=False)
    return ocr_test(config,event,probe=lambda config,event:tools,
                    image_factory=lambda:synthetic_image(family.text,font=font),expected=family.text)


def check_families(root,specs,event,progress=lambda text:None):
    result={}
    for key in installed_keys(specs):
        if event.is_set():raise UserCancelled()
        progress(PaddleCheckTexts.tr("Synthetic PDF check: %1").replace('%1',key))
        try:
            check_family(root,key,event)
            result[key]={'ready':True,'proof':family_binding(specs,key),'message':PaddleCheckTexts.tr("Function-checked")}
        except UserCancelled:raise
        except CheckUnavailable as error:result[key]={'ready':False,'message':str(error),'unavailable':True}
        except ConfigurationError as error:result[key]={'ready':False,'message':str(error)}
    return result


def orientation_image():
    from PySide6.QtGui import QImage,QPainter,QFont,QColor
    image=QImage(1500,2000,QImage.Format.Format_RGB888);image.fill(QColor('white'))
    painter=QPainter(image)
    try:
        base=font_for(FAMILIES['latin']);base.setPointSize(50)
        painter.setPen(QColor('black'));painter.setFont(base)
        painter.drawText(100,130,'SYNTHETISCHES DOKUMENT')
        base.setPointSize(30);painter.setFont(base);painter.drawText(100,230,'Dokumentnummer 4826')
        painter.drawText(100,300,'Prüfung der automatischen Seitenausrichtung')
        lines=('Dies ist ein vollständig erfundener Prüftext.','Alle Angaben dienen nur dem lokalen Funktionstest.',
               'Eine Erkennung muss die richtige Richtung verwenden.','The quick brown fox jumps over the lazy dog.',
               'Documents contain readable lines and numbers.','Deutsch und Englisch werden zusammen verarbeitet.')
        for i in range(12):painter.drawText(100,440+80*i,lines[i%len(lines)])
        painter.drawLine(100,1500,1300,1500);painter.drawText(100,1600,'Anzahl     Beschreibung             Ergebnis')
        painter.drawText(100,1690,'1          OCR Test 4826            Bestanden');painter.drawText(100,1860,'Seite 1 von 1')
    finally:painter.end()
    return image


def orientation_binding(specs):
    from .paddle_runtime import binding
    return binding(tuple(s for s in specs if s.name==ORIENTATION))


def orientation_ready(root):
    from .paddle_runtime import json_read,specs_from
    try:
        receipt=json_read(Path(root)/'installed.json');state=receipt.get('orientation',{})
        specs=specs_from(receipt['models'])
        return any(s.name==ORIENTATION for s in specs) and state.get('ready') is True and state.get('proof')==orientation_binding(specs)
    except (OSError,ValueError,KeyError,ConfigurationError):return False


def check_orientation(root,event,runner,*,models_root=None):
    from PySide6.QtGui import QTransform
    from .paddle_runtime import python_file,plugin_file
    from .private_temp import private_directory
    models_root=Path(models_root) if models_root is not None else Path(root)/'models'
    code="""import importlib.util,os,sys,json
from pathlib import Path
spec=importlib.util.spec_from_file_location('sds_orientation',sys.argv[1])
plugin=importlib.util.module_from_spec(spec);spec.loader.exec_module(plugin)
os.environ['SDS_PADDLE_MODELS']=sys.argv[2]
os.chdir(sys.argv[3])
result=[]
for angle in (0,90,180):
 value=plugin.PaddleEngine.get_orientation(Path('synthetic-'+str(angle)+'.png'),None)
 result.append(value.angle==(-angle)%360 and value.confidence>=15)
print('SDS_ORIENTATION_PROOF='+json.dumps(result))
"""
    with private_directory(prefix='sds-orientation-') as folder:
        image=orientation_image()
        for angle in (0,90,180):
            if not image.transformed(QTransform().rotate(angle)).save(str(Path(folder)/f'synthetic-{angle}.png')):raise ConfigurationError(PaddleCheckTexts.tr("The test image for orientation is missing."))
        status,text=runner([str(python_file(root)),'-I','-c',code,str(plugin_file()),str(models_root),folder],event,timeout=120)
        if status or 'SDS_ORIENTATION_PROOF=[true, true, true]' not in text:
            raise ConfigurationError(PaddleCheckTexts.tr("The page orientation check at 0°, 90° and 180° failed."))
