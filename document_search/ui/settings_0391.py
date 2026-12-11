"""Arrange preserved controls in the binding 0.39.1 settings sections."""
from .kit import Button, CheckBox, Choice, NumberField
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QWidget, QHBoxLayout, QLabel, QFileDialog
from .kit import Form,Heading,tokens,Section as KitSection
from .theme import Section, set_margins, relative_font
from .layout_items import clear_layout,take_form_widgets
from .settings_structure import move_field

def arrange(dialog):
 # Page headings are elements of the binding templates, including simple pages.
 for key,title in (('storage','Speicherorte'),('programs','Programme')):
  host=next(dialog.tabs.widget(i) for i in range(dialog.tabs.count()) if dialog.tabs.widget(i).property('pageKey')==key)
  heading=QLabel(title);relative_font(heading,bold=True);host.widget().layout().insertWidget(0,heading)
 # Move complete rows, retaining the original control bindings and validation.
 page=dialog.tabs.widget(dialog.tabs.index_for('processing')) if hasattr(dialog.tabs,'index_for') else None
 page=next(dialog.tabs.widget(i) for i in range(dialog.tabs.count()) if dialog.tabs.tabText(i)=='Dokumentenverarbeitung')
 layout=page.widget().layout()
 text=Section('Texterkennung');form=Form();text.content.addWidget(form)
 for control in (dialog.ocr_engine,dialog.ocr_languages,dialog.ocr_default_mode):move_field(control,form)
 def detach(control):
  for old_form in dialog.findChildren(Form):
   entry=old_form.row_of(control)
   if entry is not None:return old_form.take_row(entry)
  raise ValueError('Formularzeile fehlt')
 help_row=detach(dialog.ocr_mode_help);help_row.label.deleteLater()
 entry=form.take_row(form.row_of(dialog.ocr_default_mode));form.add_row(entry.label,entry.field,entry.action,help_text=dialog.ocr_mode_help)
 for label,control in (('Ausrichtung',dialog.ocr_rotate_pages),('Entzerren',dialog.ocr_deskew),('PDF/A',dialog.ocr_pdfa)):
  entry=move_field(control,form);entry.label.setText(label)
 status=detach(dialog.ocr_option_status);status.label.deleteLater()
 from .kit import Link
 programs=Link('Programme und Updates');programs.clicked.connect(lambda:dialog.tabs.set_page('programs'))
 entry=form.take_row(form.row_of(dialog.ocr_pdfa));form.add_row(entry.label,entry.field,programs,help_text=dialog.ocr_option_status)
 for label,control,suffix in (('Dateigröße höchstens',dialog.ocr_max_mb,' MB'),('Zeitlimit je Datei',dialog.ocr_timeout_seconds,' Sekunden')):
  entry=move_field(control,form);entry.label.setText(label);control.setSuffix(suffix);control.setFixedWidth(120)
 move_field(dialog.ocr_fallback,form)
 layout.insertWidget(0,text)
 dialog.processing_advanced.hide();dialog.processing_advanced.setParent(dialog)
 for button in page.widget().findChildren(Button):
  if button.text()=='Programme und Updates öffnen …':button.hide()
 note=QLabel('Gilt für „In dieser App“, ABBYY und andere Programme. Im OCR-Fenster lässt sich die Ablage je Auftrag ändern und auf diesen Standard zurücksetzen.');note.setWordWrap(True);dialog.placement.layout().insertWidget(0,note)
 # Empty old OCR-standard sections are removed after their controls move.
 for section in page.widget().findChildren(Section):
  if section.title=='Standard für OCR-Aufträge':layout.removeWidget(section);section.hide()
 # Tasks belong to the external OCR section, before the other-program fields.
 from PySide6.QtWidgets import QFormLayout
 for old_form in dialog.findChildren(Form):
  if old_form.row_of(dialog.abbyy_page_reserve) is not None:take_form_widgets(old_form,dialog.abbyy_page_reserve,discard_label=True);break
 dialog.processing_tasks.form.reserve_control=dialog.abbyy_page_reserve;dialog.processing_tasks.form.rows=();dialog.processing_tasks.show_task(max(0,dialog.processing_tasks.table.currentRow()))
 external=next(section for section in page.widget().findChildren(Section) if section.title=='Externe OCR')
 layout.removeWidget(dialog.processing_tasks);external.content.insertWidget(0,dialog.processing_tasks)
 other=KitSection('Andere Programme',flat=True);external.content.addWidget(other)
 handoff=Form();other.content.addWidget(handoff)
 for control in (dialog.external_ocr_directory,dialog.external_ocr_structure):move_field(control,handoff)
 handoff.row_of(dialog.external_ocr_directory).label.setText('Übergabeordner')
 external.content.addWidget(Heading('So erkennt die App fertige PDFs',level=2))
 recognition=Form();external.content.addWidget(recognition)
 move_field(dialog.external_ocr_result_directory,recognition)
 label,field=take_form_widgets(recognition,0);label.setText('Rückgabeordner')
 host=QWidget();row=QHBoxLayout(host);set_margins(row,'flat');row.addWidget(field,1);dialog.external_ocr_result_directory.setPlaceholderText('Wie Übergabeordner')
 choose=Button('Ordner wählen …');row.addWidget(choose);choose.clicked.connect(lambda:dialog.external_ocr_result_directory.setText(QFileDialog.getExistingDirectory(dialog,'Rückgabeordner',dialog.external_ocr_result_directory.text()) or dialog.external_ocr_result_directory.text()));recognition.add_row(label, host)
 move_field(dialog.external_ocr_patterns,recognition)
 for label in external.findChildren(QLabel):
  if label.text()=='Export und sichere Rückführung liegen in der PDF-Prüfung unter Schritt 3.':
   for form in external.findChildren(Form):
    entry=form.row_of(label)
    if entry is not None:
     form.take_row(entry);entry.label.deleteLater();label.deleteLater();break
   else:label.hide()
 # Put external OCR before the cache section.
 layout.removeWidget(external);cache=next(section for section in page.widget().findChildren(Section) if section.title=='Gespeicherte PDF-Prüfungen');layout.insertWidget(layout.indexOf(cache),external)
 
 dialog.external_ocr_recursive=CheckBox('Unterordner der Rückgabe mit durchsuchen');dialog.external_ocr_recursive.setChecked(dialog.config.external_ocr_recursive);external.content.addWidget(dialog.external_ocr_recursive);dialog.external_ocr_recursive.toggled.connect(dialog.update_dirty)
 note=QLabel('Standard für neue Aufträge; in der PDF-Prüfung, Schritt 3, je Auftrag änderbar.');note.setWordWrap(True);external.content.addWidget(note)
 for control,title in ((dialog.external_ocr_directory,'Übergabeordner'),(dialog.external_ocr_result_directory,'Rückgabeordner')):
  parent=control
  while parent is not None:
   forms=parent.parentWidget().findChildren(Form) if parent.parentWidget() else ()
   found=next((form for form in forms if form.row_of(parent) is not None),None)
   if found:
    label=found.row_of(parent).label
    if label:label.setText(title)
    break
   parent=parent.parentWidget()
 for spin in dialog.findChildren(NumberField):
  if spin not in (dialog.ocr_max_mb,dialog.ocr_timeout_seconds):spin.setFixedWidth(90)
 for combo in dialog.findChildren(Choice):combo.setMaximumWidth(420)
 # Disclosure state is scoped to these settings pages, not every app section.
 from PySide6.QtCore import QSettings
 settings=getattr(dialog.parentWidget(),'layout_settings',None) or QSettings('SynologyDocumentSearch','Layout')
 for index in range(dialog.tabs.count()):
  host=dialog.tabs.widget(index)
  for section in host.findChildren(Section):
   if section.collapsible and section.title in {'Erweitert','Leistung','Entwicklung'}:
    key='settings/disclosure/'+str(index)+'/'+section.title
    section.set_expanded(settings.value(key,False,type=bool));section.toggle.toggled.connect(lambda checked,key=key:settings.setValue(key,checked))

 # The storage table and its actions belong to the same kit card.
 storage=next(dialog.tabs.widget(i).widget() for i in range(dialog.tabs.count()) if dialog.tabs.widget(i).property('pageKey')=='storage')
 storage_layout=storage.layout();card=Section('Zuordnungen')
 from PySide6.QtWidgets import QSizePolicy
 card.setSizePolicy(QSizePolicy.Policy.Expanding,QSizePolicy.Policy.Expanding)
 while storage_layout.count()>1:
  stretch=storage_layout.stretch(1);item=storage_layout.takeAt(1)
  if item.widget() is not None:card.content.addWidget(item.widget(),stretch)
  elif item.layout() is not None:item.layout().setParent(None);card.content.addLayout(item.layout())
  else:card.content.addItem(item)
 storage_layout.addWidget(card,1)
 # Keep the cache field next to its standard 200-pixel label on wide windows.
 cache_row=next(form.row_of(dialog.pdf_audit_cache_limit) for form in page.widget().findChildren(Form) if form.row_of(dialog.pdf_audit_cache_limit))
 cache_row.label.setAlignment(Qt.AlignmentFlag.AlignLeft|Qt.AlignmentFlag.AlignVCenter)
 dialog.pdf_audit_cache_limit.setFixedWidth(tokens.NUMBER_FIELD)
