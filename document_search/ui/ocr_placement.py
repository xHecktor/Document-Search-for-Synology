"""The same complete placement form in settings and each OCR job."""
from .kit import Button, CheckBox, RadioGroup, TextField, Hint
from dataclasses import replace
from pathlib import Path
from PySide6.QtCore import QObject, Signal
from PySide6.QtWidgets import QWidget, QVBoxLayout, QHBoxLayout, QLabel, QFileDialog
from .theme import set_margins
from .settings_storage_accounts import HeightForWidthFloor
from .kit import Form, ExampleBox as ExamplePath
from ..ocr.placement import FIELDS,modes,names_in,target_path
from ..errors import ConfigurationError

class PlacementTexts(QObject):
 pass

class PlacementForm(QWidget):
 changed=Signal()
 def __init__(self,config,parent=None,*,job=False,deferred=False):
  super().__init__(parent);self.defaults=config;self.source=Path(PlacementTexts.tr("Invoice", "example file name")+'.pdf');self.roots=();self.job=job;self.syncing=False;self.names={};self.reading=set();self.wanted_folder=None
  layout=QVBoxLayout(self);set_margins(layout,'flat');self.choices=RadioGroup(modes(),details_follow=True);layout.addWidget(self.choices);self.group=self.choices.group;self.buttons=self.choices.buttons;self.forms={};self.suffixes=[]
  self._steps=self._build()
  if not deferred:
   for _ in self.build_steps():pass
 def build_steps(self):
  return self._steps
 def _build(self):
  config=self.defaults;job=self.job;layout=self.layout()
  for label,value in modes():
   button=self.buttons[value]
   host=QWidget();fields=QVBoxLayout(host);set_margins(fields,'flat');self.forms[value]=host;self.choices.add_detail(value,host)
   form=Form(label_width=120,dividers=False);fields.addWidget(form)
   def field_row(label,editor):
    container=QWidget();row=QHBoxLayout(container);row.setContentsMargins(0,0,0,0);row.addWidget(editor);row.addStretch(1);return form.add_row(label,container)
   if value=='replace':
    self.backup=QLabel(PlacementTexts.tr("Backup: recycle bin, otherwise a backup file next to the original"));self.backup.setWordWrap(True);self.backup_floor=HeightForWidthFloor(self.backup);form.add_row(PlacementTexts.tr("Backup"),self.backup)
   else:
    if value=='subfolder':
     self.subfolder=TextField(config.ocr_subfolder);self.subfolder.setMaximumWidth(240);field_row(PlacementTexts.tr("Folder name"),self.subfolder);self.subfolder.textChanged.connect(self.edited)
    if value=='folder':
     self.folder=TextField(config.ocr_destination_directory)
     choose=Button(PlacementTexts.tr("Choose folder …"));choose.clicked.connect(self.choose)
     form.add_row(PlacementTexts.tr("Folder"),self.folder,choose)
     self.preserve=CheckBox(PlacementTexts.tr("Keep folder structure"));self.preserve.setChecked(config.ocr_preserve_structure);form.add_row('',self.preserve);self.preserve.toggled.connect(self.edited);self.folder.textChanged.connect(self.edited)
    edit=TextField(config.ocr_name_suffix);edit.setMaximumWidth(240);self.suffixes.append(edit);field_row(PlacementTexts.tr("Name suffix (required)") if value=='adjacent' else PlacementTexts.tr("Name suffix (optional)"),edit);edit.textEdited.connect(lambda text,editor=edit:self.suffix_changed(editor,text))
   button.toggled.connect(lambda checked:self.edited() if checked else None)
   yield
  self.example=ExamplePath(prefix=PlacementTexts.tr("Example:"));layout.addWidget(self.example)
  self.error=Hint(tone='error');layout.addWidget(self.error)
  self.standard=QLabel();self.reset=Button(PlacementTexts.tr("Restore default"));self.reset.clicked.connect(self.restore)
  if job:
   status=QHBoxLayout();status.addWidget(self.standard,1);status.addWidget(self.reset);layout.addLayout(status)
  layout.setAlignment(__import__('PySide6.QtCore',fromlist=['Qt']).Qt.AlignmentFlag.AlignTop)
  self.buttons[config.ocr_placement].setChecked(True);self.edited()
  yield
 def suffix_changed(self,editor,text):
  for other in self.suffixes:
   if other is not editor:other.setText(text)
  self.edited()
 def values(self):
  return dict(ocr_placement=next((value for value,button in self.buttons.items() if button.isChecked()),'adjacent'),ocr_name_suffix=self.suffixes[0].text(),ocr_subfolder=self.subfolder.text(),ocr_destination_directory=self.folder.text(),ocr_preserve_structure=self.preserve.isChecked())
 def config(self):return replace(self.defaults,**self.values())
 def edited(self,*args):
  mode=self.values()['ocr_placement']
  for value,host in self.forms.items():host.setVisible(value==mode)
  target=self.show_target()
  if target is not None and mode!='replace' and target.parent.is_absolute():self.read_names(target.parent)
  if self.job:
   changed=any(getattr(self.defaults,key)!=value for key,value in self.values().items());self.standard.setText(PlacementTexts.tr("Changed for this job") if changed else PlacementTexts.tr("Default from the settings"));self.reset.setEnabled(changed)
  self.changed.emit()
 def show_target(self):
  """Show the example with the names known so far; never reads the drive in the interface thread."""
  replacing=self.values()['ocr_placement']=='replace'
  try:
   target=target_path(self.source,self.config(),roots=self.roots,collision=False);folder=target.parent
   if not replacing and self.names.get(folder):target=target_path(self.source,self.config(),roots=self.roots,existing=self.names[folder])
  except (ConfigurationError,OSError) as error:self.error.setText(str(error));return None
  example=str(self.source)+' → '+str(target)+(' '+PlacementTexts.tr("(original replaced)") if replacing else '')
  self.example.set_text(example);self.example.setToolTip(example);self.error.clear()
  return target
 def read_names(self,folder):
  """A folder on the NAS can answer late; the example follows when its names are known."""
  self.wanted_folder=folder
  if folder in self.reading:return
  self.reading.add(folder)
  def read(cancelled):
   try:return names_in(folder)
   except OSError as error:return error
  def ready(names):
   self.reading.discard(folder)
   if isinstance(names,OSError):
    if self.wanted_folder==folder:self.error.setText(str(names));self.changed.emit()
    return
   if self.names.get(folder,frozenset())!=names:
    self.names={folder:names}
    if self.wanted_folder==folder:self.show_target()
  from .deferred import submit
  submit(self,'placement_names',read,ready,lambda text:self.reading.discard(folder))
 def set_source(self,path,roots=()):self.source=Path(path);self.roots=tuple(roots);self.edited()
 def choose(self):
  folder=QFileDialog.getExistingDirectory(self,PlacementTexts.tr("Destination folder"),self.folder.text())
  if folder:self.folder.setText(folder)
 def apply_values(self,values):
  self.blockSignals(True)
  try:
   for edit in self.suffixes:edit.setText(values['ocr_name_suffix'])
   self.subfolder.setText(values['ocr_subfolder']);self.folder.setText(values['ocr_destination_directory']);self.preserve.setChecked(values['ocr_preserve_structure']);self.buttons[values['ocr_placement']].setChecked(True);self.edited()
  finally:self.blockSignals(False)
  self.changed.emit()
 def restore(self):
  for edit in self.suffixes:edit.setText(self.defaults.ocr_name_suffix)
  self.subfolder.setText(self.defaults.ocr_subfolder);self.folder.setText(self.defaults.ocr_destination_directory);self.preserve.setChecked(self.defaults.ocr_preserve_structure);self.buttons[self.defaults.ocr_placement].setChecked(True);self.edited()
