"""One OCR destination/name policy for native processing and external returns."""
from pathlib import Path
import os
from PySide6.QtCore import QObject
from ..errors import ConfigurationError

class OcrPlacementTexts(QObject):
 pass

VALUES=('replace','adjacent','subfolder','folder')

def modes():
 return ((OcrPlacementTexts.tr("Replace original"),'replace'),(OcrPlacementTexts.tr("Next to the original"),'adjacent'),
         (OcrPlacementTexts.tr("Subfolder next to the original"),'subfolder'),(OcrPlacementTexts.tr("Separate folder"),'folder'))

FIELDS=('ocr_placement','ocr_name_suffix','ocr_subfolder','ocr_destination_directory','ocr_preserve_structure')

def validate(config):
 if config.ocr_placement not in VALUES:raise ConfigurationError(OcrPlacementTexts.tr("Unknown destination."))
 if config.ocr_placement=='adjacent' and not config.ocr_name_suffix.strip():raise ConfigurationError(OcrPlacementTexts.tr("Next to the original, a name suffix is required; otherwise the original would be overwritten."))
 for value in (config.ocr_name_suffix,config.ocr_subfolder):
  if any(char in value for char in '/\\:*?"<>|') or value in ('.','..'):raise ConfigurationError(OcrPlacementTexts.tr("The name suffix and folder name must not contain path separators."))
 if config.ocr_placement=='subfolder' and not config.ocr_subfolder.strip():raise ConfigurationError(OcrPlacementTexts.tr("Please enter a subfolder."))
 if config.ocr_placement=='folder':
  from pathlib import PureWindowsPath
  if not config.ocr_destination_directory.strip() or not (Path(config.ocr_destination_directory).is_absolute() or PureWindowsPath(config.ocr_destination_directory).is_absolute()):raise ConfigurationError(OcrPlacementTexts.tr("Please choose an absolute destination folder."))

def names_in(folder):
 """Names that are taken in the folder; reads the drive, so windows call it on a worker."""
 return frozenset(path.name.casefold() for path in folder.iterdir()) if folder.is_dir() else frozenset()

def target_path(source,config,*,roots=(),collision=True,existing=None):
 """``existing`` holds the names already read with ``names_in``; without it the folder is read here."""
 validate(config);source=Path(source)
 if config.ocr_placement=='replace':return source
 folder=source.parent
 if config.ocr_placement=='subfolder':folder/=config.ocr_subfolder
 if config.ocr_placement=='folder':
  folder=Path(config.ocr_destination_directory)
  if config.ocr_preserve_structure:
   candidates=[Path(root) for root in roots if source.is_relative_to(Path(root))]
   if candidates:
    base=max(candidates,key=lambda root:len(root.parts));folder/=source.parent.relative_to(base)
 target=folder/(source.stem+config.ocr_name_suffix+'.pdf')
 if target==source:raise ConfigurationError(OcrPlacementTexts.tr("The same name in the same folder is only possible with “Replace original”."))
 if collision:
  existing=names_in(folder) if existing is None else existing;number=2
  while target.name.casefold() in existing:
   target=folder/(source.stem+config.ocr_name_suffix+f' ({number}).pdf');number+=1
 return target

def publish_result(output,source,config,maximum,cancelled,*,roots=(),before_publish=None,authorize_write=None):
 from .engine import publish
 from .exchange import safe_path
 from .long_paths import MAX_WIN32_PATH,native_path,path_length
 target=target_path(source,config,roots=roots,collision=False)
 try:
  safe_path(target.parent,allow_smb=True)
  if authorize_write is not None:authorize_write(target.parent)
  Path(native_path(target.parent)).mkdir(parents=True,exist_ok=True)
  return publish(output,target.parent,target.stem,maximum,cancelled,source_acl=Path(source),suffix='',before_publish=before_publish)
 except (OSError, ConfigurationError) as error:
  if path_length(target)>=MAX_WIN32_PATH:
   raise ConfigurationError(OcrPlacementTexts.tr("The OCR output could not be saved. The destination path has %1 characters.")
                            .replace('%1',str(path_length(target)))) from error
  raise
