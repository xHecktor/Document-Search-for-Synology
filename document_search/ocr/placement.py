"""One OCR destination/name policy for native processing and external returns."""
from pathlib import Path
import os
from ..errors import ConfigurationError

MODES=(('Original ersetzen','replace'),('Neben dem Original','adjacent'),('Unterordner neben dem Original','subfolder'),('Eigener Ordner','folder'))
FIELDS=('ocr_placement','ocr_name_suffix','ocr_subfolder','ocr_destination_directory','ocr_preserve_structure')

def validate(config):
 if config.ocr_placement not in dict((value,label) for label,value in MODES):raise ConfigurationError('Unbekannte Ablage.')
 if config.ocr_placement=='adjacent' and not config.ocr_name_suffix.strip():raise ConfigurationError('Neben dem Original ist ein Namenszusatz nötig, sonst würde das Original überschrieben.')
 for value in (config.ocr_name_suffix,config.ocr_subfolder):
  if any(char in value for char in '/\\:*?"<>|') or value in ('.','..'):raise ConfigurationError('Namenszusatz und Ordnername dürfen keine Pfadtrenner enthalten.')
 if config.ocr_placement=='subfolder' and not config.ocr_subfolder.strip():raise ConfigurationError('Bitte einen Unterordner angeben.')
 if config.ocr_placement=='folder':
  from pathlib import PureWindowsPath
  if not config.ocr_destination_directory.strip() or not (Path(config.ocr_destination_directory).is_absolute() or PureWindowsPath(config.ocr_destination_directory).is_absolute()):raise ConfigurationError('Bitte einen absoluten Ablageordner wählen.')

def target_path(source,config,*,roots=(),collision=True):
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
 if target==source:raise ConfigurationError('Gleicher Name im gleichen Ordner ist nur mit Original ersetzen möglich.')
 if collision:
  existing={path.name.casefold() for path in folder.iterdir()} if folder.is_dir() else set();number=2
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
   raise ConfigurationError(f'Die OCR-Ausgabe konnte nicht abgelegt werden. Der Zielpfad hat {path_length(target)} Zeichen.') from error
  raise
