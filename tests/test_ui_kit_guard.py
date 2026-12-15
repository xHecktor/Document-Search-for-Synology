"""Wächter: Aussehen entsteht nur in ``document_search/ui/kit/``.

Außerhalb des Baukastens verboten:

- ``hex``: Hex-Farben in Zeichenketten (``#1d6a8a``)
- ``stylesheet``: Aufrufe von ``setStyleSheet``
- ``glyph``: Textsymbole ``● ○ ◀ ▶ ▲ ▼`` (Liniensymbole aus ``kit.icons``) und Zeichen
  ohne Glyphe in Segoe UI (``kit.widgets.FALLBACK_GLYPHS``, dazu ``◌``; unter Windows
  rund 400 ms beim ersten Gebrauch); Docstrings zählen nicht
- ``table``: ``QTableWidget``/``QTableView`` direkt erzeugt oder abgeleitet
  (stattdessen ``kit.Table``/``kit.TableWidget`` oder ``kit.configure_table``)
- ``native``: ``QTreeView``/``QTreeWidget``/``QDateEdit``/``QDateTimeEdit``/
  ``QDoubleSpinBox`` direkt (stattdessen ``kit.Tree``/``TreeWidget``,
  ``DateField``, ``DateTimeField``, ``DecimalField``)
- ``window``: Modul mit eigener ``QDialog``/``QMainWindow``-Klasse, das den
  Baukasten nicht importiert (Auftrag 21d)
- ``widget``: Qt-Bedienelemente direkt erzeugt oder abgeleitet
  (``QPushButton``, ``QToolButton``, ``QCheckBox``, ``QRadioButton``,
  ``QComboBox``, ``QLineEdit``, ``QSpinBox``, ``QProgressBar``, ``QTabWidget``,
  ``QListWidget``, ``QListView``, ``QTextEdit``, ``QTextBrowser``,
  ``QPlainTextEdit``, ``QScrollArea``, ``QGroupBox``, ``QMessageBox`` samt
  ``QMessageBox.question``/``information``/``warning``/``critical``/``about``);
  stattdessen die Bausteine (Zuordnung in ``kit/README.md``) und
  ``ui/message_dialog.MessageBox``. Aliasimporte aus dem Baukasten oder aus
  ``message_dialog`` (``from .kit import CheckBox as QCheckBox``) zählen nicht;
  maßgeblich ist die letzte Bindung des Namens im Modul (Baukasten Schritt 1,
  14.11.2026). Wer eine Datei ändert, stellt ihre Bedienelemente mit um und
  senkt die Liste.

Ausnahmen mit Begründung stehen in ``ALLOWED`` (Daten, keine Darstellung).

Bestehende Stellen stehen in ``tests/ui_kit_guard_baseline.json`` (Datei →
Anzahl je Regel). Die Liste darf nur schrumpfen: mehr Funde als erlaubt
schlagen fehl, weniger Funde ebenfalls, bis die Liste gesenkt ist.

Liste neu schreiben (nur nach Abbau, nie zum Erlauben neuer Stellen):

    python -m tests.test_ui_kit_guard --update
"""

import ast
import io
import json
import re
import sys
import tokenize
import unittest
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PACKAGE = ROOT / 'document_search'
KIT = PACKAGE / 'ui' / 'kit'
BASELINE = Path(__file__).with_name('ui_kit_guard_baseline.json')
RULES = ('hex', 'stylesheet', 'glyph', 'table', 'window', 'native', 'widget')
WIDGETS = {'QPushButton', 'QToolButton', 'QCheckBox', 'QRadioButton', 'QComboBox', 'QLineEdit', 'QSpinBox',
           'QProgressBar', 'QTabWidget', 'QListWidget', 'QListView', 'QTextEdit', 'QTextBrowser', 'QPlainTextEdit',
           'QScrollArea', 'QGroupBox', 'QMessageBox'}
MESSAGE_CALLS = {'question', 'information', 'warning', 'critical', 'about'}
NATIVE = {'QTreeView', 'QTreeWidget', 'QDateEdit', 'QDateTimeEdit', 'QDoubleSpinBox'}
WINDOWS = {'QDialog', 'QMainWindow'}
# Fundstellen, die keine Darstellung sind (Datei -> Regel -> Anzahl).
ALLOWED = {
    'document_search/drive/api.py': {'hex': 1},  # Ersatzfarbe eines Synology-Labels (Datenwert)
    # Erfundene Farben der Drive-Kennzeichnungen im Textabzug (Datenwerte, Auftrag 43 D1).
    'document_search/testlauf_search_condition_texts.py': {'hex': 2},
    # Meldung im Testlauf-Bericht, nennt den Knopf der Karte (Webseite); kein Qt-Text.
    'document_search/testlauf_photo_map.py': {'glyph': 1},
}

HEX = re.compile(r'(?<![&\w])#(?:[0-9a-fA-F]{8}|[0-9a-fA-F]{6}|[0-9a-fA-F]{3})(?![0-9a-zA-Z])')
GLYPHS = re.compile('[●○◀▶▲▼▾▸▴↳⋯✎⚠✓✕✖⌄◌]')
MENU_ARROW = re.compile(r'(?:setText|MenuButton|Button)\([^\n]*[▾▼]')
TABLES = {'QTableWidget', 'QTableView'}


def _name(node):
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        return node.attr
    return None


def _docstring_lines(source):
    """Zeilen der Docstrings (Modul, Klasse, Funktion); dort zählt ``glyph`` nicht."""
    lines = set()
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)) and node.body:
            first = node.body[0]
            if (isinstance(first, ast.Expr) and isinstance(first.value, ast.Constant)
                    and isinstance(first.value.value, str)):
                lines.update(range(first.lineno, first.end_lineno + 1))
    return lines


def scan_source(source):
    """Funde je Regel für einen Quelltext."""
    found = Counter()
    docstrings = _docstring_lines(source)
    for token in tokenize.generate_tokens(io.StringIO(source).readline):
        if token.type == tokenize.STRING or getattr(tokenize, 'FSTRING_MIDDLE', -1) == token.type:
            found['hex'] += len(HEX.findall(token.string))
            if token.start[0] not in docstrings:
                found['glyph'] += len(GLYPHS.findall(token.string))
        elif token.type == tokenize.NAME and token.string == 'setStyleSheet':
            found['stylesheet'] += 1
    tree = ast.parse(source)
    for node in ast.walk(tree):
        if isinstance(node, ast.Call) and _name(node.func) in TABLES:
            found['table'] += 1
        elif isinstance(node, ast.Call) and _name(node.func) in NATIVE:
            found['native'] += 1
        elif isinstance(node, ast.ClassDef):
            found['table'] += sum(1 for base in node.bases if _name(base) in TABLES)
            found['native'] += sum(1 for base in node.bases if _name(base) in NATIVE)
    if any(isinstance(node, ast.ClassDef) and any(_name(base) in WINDOWS for base in node.bases)
           for node in ast.walk(tree)) and not _imports_kit(tree):
        found['window'] = 1
    found['widget'] = _count_widgets(tree)
    return found


def _kit_module(module):
    return (module == 'kit' or module.endswith('.kit') or '.kit.' in module or module.startswith('kit.')
            or module == 'message_dialog' or module.endswith('.message_dialog'))


FUNCTIONS = (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda)


def _walk_scope(scope):
    """Knoten eines Gültigkeitsbereichs; verschachtelte Funktionen werden
    geliefert, aber nicht betreten."""
    pending = list(ast.iter_child_nodes(scope))
    while pending:
        node = pending.pop(0)
        yield node
        if not isinstance(node, FUNCTIONS):
            pending.extend(ast.iter_child_nodes(node))


def _bindings(scope, outer=None):
    """Lokaler Name -> Qt-Bedienelement oder ``None`` (Baukasten, anderes).
    Je Gültigkeitsbereich gilt die letzte Bindung im Quelltext
    (``from PySide6… import QMessageBox`` gefolgt von
    ``from .message_dialog import MessageBox as QMessageBox``); Importe in
    einer Funktion gelten nur dort."""
    imports = sorted((node for node in _walk_scope(scope) if isinstance(node, (ast.Import, ast.ImportFrom))),
                     key=lambda node: (node.lineno, node.col_offset))
    bound = dict(outer or {})
    for node in imports:
        if isinstance(node, ast.Import):
            for alias in node.names:
                bound[(alias.asname or alias.name).split('.')[0]] = None
            continue
        kit = _kit_module(node.module or '') or any(alias.name == 'kit' for alias in node.names)
        for alias in node.names:
            bound[alias.asname or alias.name] = None if kit or alias.name not in WIDGETS else alias.name
    return bound


def _widget_of(node, bound):
    if isinstance(node, ast.Name):
        return bound[node.id] if node.id in bound else node.id if node.id in WIDGETS else None
    if isinstance(node, ast.Attribute) and node.attr in WIDGETS:
        owner = node.value
        if isinstance(owner, ast.Name) and owner.id == 'kit':
            return None
        return node.attr
    return None


def _count_widgets(scope, outer=None):
    bound = _bindings(scope, outer)
    count = 0
    for node in _walk_scope(scope):
        if isinstance(node, FUNCTIONS):
            count += _count_widgets(node, bound)
        elif isinstance(node, ast.Call):
            func = node.func
            if _widget_of(func, bound):
                count += 1
            elif (isinstance(func, ast.Attribute) and func.attr in MESSAGE_CALLS
                  and _widget_of(func.value, bound) == 'QMessageBox'):
                count += 1
        elif isinstance(node, ast.ClassDef):
            count += sum(1 for base in node.bases if _widget_of(base, bound))
    return count

def _imports_kit(tree):
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom):
            module = node.module or ''
            if module == 'kit' or module.endswith('.kit') or '.kit.' in module or module.startswith('kit.'):
                return True
            if any(alias.name == 'kit' for alias in node.names):
                return True
        elif isinstance(node, ast.Import) and any('.ui.kit' in alias.name for alias in node.names):
            return True
    return False


def scan():
    result = {rule: {} for rule in RULES}
    for path in sorted(PACKAGE.rglob('*.py')):
        if KIT in path.parents:
            continue
        found = scan_source(path.read_text(encoding='utf-8'))
        relative = path.relative_to(ROOT).as_posix()
        for rule, count in ALLOWED.get(relative, {}).items():
            found[rule] = max(0, found[rule] - count)
        for rule in RULES:
            if found[rule]:
                result[rule][relative] = found[rule]
    return result


def load_baseline():
    if not BASELINE.exists():
        return {rule: {} for rule in RULES}
    data = json.loads(BASELINE.read_text(encoding='utf-8'))
    return {rule: data.get(rule, {}) for rule in RULES}


class UiKitGuardTests(unittest.TestCase):
    def test_no_new_style_outside_kit(self):
        actual, allowed = scan(), load_baseline()
        problems = []
        for rule in RULES:
            for path, count in sorted(actual[rule].items()):
                limit = allowed[rule].get(path, 0)
                if count > limit:
                    problems.append(f'{rule}: {path} hat {count} Fundstellen, erlaubt {limit}')
        self.assertFalse(problems, 'Neue Stilstellen außerhalb ui/kit (Baukasten verwenden):\n' + '\n'.join(problems))

    def test_baseline_only_shrinks(self):
        actual, allowed = scan(), load_baseline()
        stale = []
        for rule in RULES:
            for path, limit in sorted(allowed[rule].items()):
                count = actual[rule].get(path, 0)
                if count < limit:
                    stale.append(f'{rule}: {path} erlaubt {limit}, gefunden {count}')
        self.assertFalse(stale, 'Altstellen abgebaut; tests/ui_kit_guard_baseline.json senken '
                                '(python -m tests.test_ui_kit_guard --update):\n' + '\n'.join(stale))

    def test_0394_exceptions_are_confined_and_reported(self):
        baseline=load_baseline()
        for rule in ('glyph','hex','native','table','window'):
            self.assertEqual(baseline[rule],{},rule)
        self.assertEqual(baseline['stylesheet'],{'document_search/ui/theme.py':1})

    def test_no_display_cell_widgets(self):
        import ast
        found=[]
        for path in PACKAGE.rglob('*.py'):
            if KIT in path.parents:continue
            for node in ast.walk(ast.parse(path.read_text(encoding='utf-8'))):
                if not isinstance(node,ast.Call) or not isinstance(node.func,ast.Attribute) or node.func.attr not in ('setCellWidget','setIndexWidget'):continue
                editable=(path.name=='dialogs.py' and node.func.attr=='setCellWidget' and isinstance(node.func.value,ast.Attribute) and node.func.value.attr=='mappings' and len(node.args)>1 and isinstance(node.args[1],ast.Constant) and node.args[1].value==2)
                if not editable:found.append(f'{path.relative_to(ROOT)}:{node.lineno}')
        self.assertEqual(found,[])

    def test_menu_button_text_has_no_embedded_arrow(self):
        targets=('search_bar.py','batch_actions.py','chip_bar.py','main/query_view.py','main/query_bar.py')
        for name in targets:
            self.assertIsNone(MENU_ARROW.search((PACKAGE/'ui'/name).read_text(encoding='utf-8')),name)

    def test_scanner_rules(self):
        sample = (
            "label.setStyleSheet('color:#1d6a8a')\n"
            "text = '● Bereit'\n"
            "table = QTableWidget(3, 2)\n"
            "class Own(QtWidgets.QTableView):\n    pass\n"
            "isinstance(widget, QTableView)\n"
            "entity = 'Pfeil &#9656;'\n"
        )
        found = scan_source(sample)
        self.assertEqual(found['stylesheet'], 1)
        self.assertEqual(found['hex'], 1)
        self.assertEqual(found['glyph'], 1)
        self.assertEqual(found['table'], 2)
        fallback = scan_source('"""Pfeil ▾ im Docstring zählt nicht."""\nlabel = "Fehler ✖"\nnote = "◌"\n')
        self.assertEqual(fallback['glyph'], 2)
        self.assertEqual(found['window'], 0)

    def test_widget_rule(self):
        native = (
            "from PySide6.QtWidgets import QPushButton, QMessageBox, QScrollArea as NativeScroll\n"
            "from PySide6 import QtWidgets\n"
            "a = QPushButton('OK')\n"
            "b = QtWidgets.QProgressBar()\n"
            "class Area(NativeScroll):\n    pass\n"
            "QMessageBox.question(None, 't', 'x')\n"
            "box = QMessageBox()\n"
            "QMessageBox.StandardButton.Yes\n"
            "isinstance(a, QPushButton)\n"
        )
        self.assertEqual(scan_source(native)['widget'], 5)
        aliased = (
            "from PySide6.QtWidgets import QMessageBox, QCheckBox\n"
            "from .kit import CheckBox as QCheckBox, Button as QPushButton\n"
            "from document_search.ui.message_dialog import MessageBox as QMessageBox\n"
            "from . import kit\n"
            "QCheckBox('a'); QPushButton('b'); kit.Tabs()\n"
            "QMessageBox.question(None, 't', 'x')\n"
            "class Own(QCheckBox):\n    pass\n"
        )
        self.assertEqual(scan_source(aliased)['widget'], 0)
        rebound = "from .kit import TextField as QLineEdit\nfrom PySide6.QtWidgets import QLineEdit\nQLineEdit()\n"
        self.assertEqual(scan_source(rebound)['widget'], 1)
        scoped = ("from .kit import CheckBox as QCheckBox\n"
                  "def native():\n    from PySide6.QtWidgets import QCheckBox\n    return QCheckBox()\n"
                  "def own():\n    return QCheckBox()\n")
        self.assertEqual(scan_source(scoped)['widget'], 1)

    def test_window_stylesheet_only_styles_windows_menus_splitters_tooltips(self):
        source=(PACKAGE/'ui/theme.py').read_text(encoding='utf-8')
        function=next(n for n in ast.parse(source).body if isinstance(n,ast.FunctionDef) and n.name=='apply_theme')
        calls=[n for n in ast.walk(function) if isinstance(n,ast.Call) and isinstance(n.func,ast.Attribute) and n.func.attr=='setStyleSheet']
        self.assertEqual(len(calls),1)
        sheet=calls[0].args[0]
        self.assertIsInstance(sheet,ast.JoinedStr)
        text=''.join(n.value if isinstance(n,ast.Constant) else 'VALUE' for n in sheet.values)
        selectors=[selector.strip() for group in re.findall(r'(?:^|})([^{}]+){',text) for selector in group.split(',')]
        allowed={'QWidget','QMainWindow','QDialog','QMenu','QMenu::item','QMenu::item:disabled',
                 'QMenu::item:selected','QMenu::separator','QMenuBar','QMenuBar::item',
                 'QMenuBar::item:selected','QMenuBar::item:pressed','QSplitter::handle',
                 'QSplitter::handle:focus','QToolTip'}
        self.assertTrue(selectors)
        self.assertEqual(set(selectors)-allowed,set())

    def test_widget_rule_baseline_covers_all_existing_files(self):
        baseline = load_baseline()['widget']
        self.assertEqual(baseline, {}, 'Die Umstellung muss alle widget-Altstellen abbauen')
        self.assertNotIn('document_search/ui/message_dialog.py', baseline)

    def test_window_rule(self):
        plain = "from PySide6.QtWidgets import QDialog\nclass A(QDialog):\n    pass\n"
        self.assertEqual(scan_source(plain)['window'], 1)
        self.assertEqual(scan_source('from .kit import Section\n' + plain)['window'], 0)
        self.assertEqual(scan_source('from document_search.ui import kit\n' + plain)['window'], 0)
        self.assertEqual(scan_source('from ..kit.layout import Section\n' + plain)['window'], 0)

    def test_window_inventory_detects_aliases_inheritance_and_factories(self):
        from tests.ui_window_inventory import inventory,acceptance_problems
        sources={'parent.py':'from PySide6.QtWidgets import QDialog as NativeDialog\nclass Parent(NativeDialog): pass',
                 'child.py':'from .parent import Parent as Base\nclass Child(Base): pass',
                 'factory.py':'from PySide6.QtWidgets import QDialog\ndef build():return QDialog()',
                 'popup.py':'from PySide6.QtWidgets import QWidget\nclass Popup(QWidget):\n def __init__(self):super().__init__(None,Qt.WindowType.Popup)'}
        self.assertEqual(inventory(sources),set(sources))
        self.assertTrue(acceptance_problems({'schema':1,'windows':{}},{'new.py'},ROOT))
        self.assertTrue(acceptance_problems({'schema':1,'windows':{'new.py':{'existing_before_21f':True}}},{'new.py'},ROOT))

    def test_kit_is_excluded(self):
        self.assertTrue(KIT.is_dir())
        listed = {path for rule in scan().values() for path in rule}
        self.assertFalse([path for path in listed if path.startswith('document_search/ui/kit/')])


def update():
    data = scan()
    BASELINE.write_text(json.dumps(data, indent=1, ensure_ascii=False, sort_keys=True) + '\n', encoding='utf-8')
    totals = {rule: sum(data[rule].values()) for rule in RULES}
    print(BASELINE, totals)


if __name__ == '__main__':
    if '--update' in sys.argv:
        update()
    else:
        unittest.main()
