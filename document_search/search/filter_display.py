"""Shared localized values for main-window filters and saved/history chips."""
from PySide6.QtCore import QObject


class FilterDisplayTexts(QObject):
 pass


# Values of choice filters; called when shown.
CHOICES={
 'kind':{'all':lambda:FilterDisplayTexts.tr('All results'),'files':lambda:FilterDisplayTexts.tr('Files'),'directories':lambda:FilterDisplayTexts.tr('Folders')},
 'match_source':{'all':lambda:FilterDisplayTexts.tr('All sources'),'name':lambda:FilterDisplayTexts.tr('Filename'),'content':lambda:FilterDisplayTexts.tr('Full text'),'both':lambda:FilterDisplayTexts.tr('Name and content'),'unknown':lambda:FilterDisplayTexts.tr('Not assigned')},
}
# Names of the file categories of the hit filters; called when shown.
CATEGORY_NAMES={
 'documents':lambda:FilterDisplayTexts.tr('Documents'),'tables':lambda:FilterDisplayTexts.tr('Spreadsheets'),'presentations':lambda:FilterDisplayTexts.tr('Presentations'),
 'images':lambda:FilterDisplayTexts.tr('Images'),'audio':lambda:FilterDisplayTexts.tr('Audio'),'video':lambda:FilterDisplayTexts.tr('Video'),
 'other':lambda:FilterDisplayTexts.tr('Other files'),'directories':lambda:FilterDisplayTexts.tr('Folders'),
}
def filter_value(key,value):
 if key in CHOICES:
  label=CHOICES[key].get(value)
  return label() if label else str(value)
 if key=='availability':
  from ..storage_status import availability_labels
  labels = availability_labels()
  return ", ".join(labels.get(item,str(item)) for item in value) if isinstance(value,(tuple,list)) else labels.get(value,str(value))
 if key=='categories':
  return ', '.join(CATEGORY_NAMES[item]() if item in CATEGORY_NAMES else str(item) for item in value)
 if type(value)is bool:return FilterDisplayTexts.tr('Yes') if value else FilterDisplayTexts.tr('No')
 if isinstance(value,(tuple,list)):return ', '.join(map(str,value))
 return str(value)
