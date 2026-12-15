"""The application vocabulary is checked at the source, including search help."""
import ast
from pathlib import Path
import re
import tokenize
import unittest

ROOT=Path(__file__).resolve().parents[1]
FORBIDDEN=re.compile(r'\b(?:Synonym\w*|Erweiterung\w*|Variante[n]?|Feste Begriffe|NAS-Filter\w*|NAS-Bedingung\w*|Ansicht eingrenzen|Weitere Eingrenzungen|Zusatzprogramm\w*|(?:OCR-)?Komponenten|Zugang(?:seintr[aä]g\w*|sdaten|sübersicht)?|Zugänge|Gerätetoken\w*|Gerätekennung|Mapping|geladene Dateien|Prüfung offen|Einsatzbereit|Erkannt|Kopie daneben)\b')

class GlossaryTests(unittest.TestCase):
 def test_surface_vocabulary(self):
  failures=[]
  for path in (ROOT/'document_search/ui').rglob('*.py'):
   if 'kit' in path.relative_to(ROOT/'document_search/ui').parts:continue # separately owned gallery examples

   with tokenize.open(path) as source:
    tree = ast.parse(source.read(), filename=str(path))
   for node in ast.walk(tree):
    if not isinstance(node,ast.Constant) or not isinstance(node.value,str):continue
    value=node.value
    if value=='Aus dem Protokoll der letzten 7 Tage. Kopieren übernimmt Zeit, Bereich, Meldung und App-Version, keine Zugangsdaten.':continue # binding template wording
    if value in {'Synonyme','Synonyme aus LibreOffice','Synonyme weiterer Sprachen','Sprachen für Synonyme und Rechtschreibung','Synonyms','Synonyms from LibreOffice'} and path.name in {'settings_dictionaries.py','component_table.py'}:continue # dictionary capability labels
    if re.fullmatch(r'[a-z_][a-z0-9_./-]*',value):continue
    if FORBIDDEN.search(value):failures.append(f'{path.relative_to(ROOT)}:{node.lineno}: {value}')
  self.assertEqual([],failures,'\n'.join(failures))
