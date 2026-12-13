"""Shared localized values for main-window filters and saved/history chips."""
CHOICES={
 'kind':{'all':'Alle Treffer','files':'Dateien','directories':'Ordner'},
 'match_source':{'all':'Alle Quellen','name':'Dateiname','content':'Volltext','both':'Name und Inhalt','unknown':'Nicht zugeordnet'},
}
def filter_value(key,value):
 if key in CHOICES:return CHOICES[key].get(value,str(value))
 if key=='availability':
  from ..storage_status import availability_labels
  labels = availability_labels()
  return ", ".join(labels.get(item,str(item)) for item in value) if isinstance(value,(tuple,list)) else labels.get(value,str(value))
 if key=='categories':
  from .filters import CATEGORIES
  return ', '.join(CATEGORIES[item][0] for item in value)
 if type(value)is bool:return 'Ja' if value else 'Nein'
 if isinstance(value,(tuple,list)):return ', '.join(map(str,value))
 return str(value)
