"""UI-Baukasten: alle Fenster aus denselben Bausteinen.

Zuständigkeit: Dieses Paket gehört Claude (Übergabe 05.11.2026). Fenster
nutzen es; Änderungen hier nur mit Auftrag. Regeln und Bausteine:
``document_search/ui/kit/README.md``. Galerie:
``python -m document_search.ui.kit.gallery``.
"""

from . import icons, tokens
from .layout import (Banner, ButtonRow, CheckGroup, CodeLabel, DragFrame, EmptyState, Form, FormRow, Frame, HelpList, InsertionLine, MatrixForm, PaneHeader, ScrollPane, Section,
                     Splitter, SplitterHandle, StepCard)
from .style import layout_settings, refresh, refresh_tree, set_layout_settings, set_theme, web_css
from .table import (CHIPS_ROLE, GROUP_DETAIL_ROLE, GROUP_ROLE, STATE_ROLE, TITLE_ROLE, ActionDelegate, KitDelegate, ChipDelegate, RadioDelegate, ColumnLayout, Table, TableWidget, Tree, TreeWidget,
                    configure as configure_table)
from .widgets import (AccountButton, ColorChoice, Rating, Button, CheckBox, CheckRow, Chip, Choice, DateField, DateTimeField, DecimalField, NumberField, TextField,
                      ExampleBox, Heading, Hint, IconButton, InfoMark, LimitField, Link, ChoiceLink, PathLabel, SegmentedGroup, SizeField, StatusButton, MenuButton, SplitButton, StatusDot,
                      StatusLine, Swatch, menu_row, CheckMenu, AccountTag, ToolGroup, middle_path, ElidedLabel, SearchField, WordLine)
from .views import List, ListWidget, StepList, ProgressBar, StartScreen, RadioButton, RadioGroup, Tabs, TabStrip, TextArea, TextView
from .decision import DecisionDialog, DecisionSection

__all__ = [
    'AccountButton', 'ColorChoice', 'Rating',
    'ActionDelegate', 'KitDelegate', 'StatusButton', 'MenuButton', 'SplitButton', 'ChipDelegate', 'RadioDelegate', 'CHIPS_ROLE', 'TITLE_ROLE', 'Link', 'DateField', 'DateTimeField', 'DecimalField', 'Swatch', 'ToolGroup', 'Tree', 'TreeWidget',
    'Banner', 'Button', 'DragFrame', 'CheckBox', 'CheckGroup', 'CheckRow', 'Choice', 'NumberField', 'TextField', 'ButtonRow', 'Chip', 'ColumnLayout', 'EmptyState', 'ExampleBox', 'Form',
    'FormRow', 'GROUP_DETAIL_ROLE', 'GROUP_ROLE', 'Heading', 'Hint', 'IconButton', 'PaneHeader', 'PathLabel',
    'STATE_ROLE', 'CodeLabel', 'HelpList', 'ScrollPane', 'Section', 'SegmentedGroup', 'SizeField', 'Splitter', 'SplitterHandle', 'StatusDot',
    'ElidedLabel', 'StatusLine', 'menu_row', 'CheckMenu', 'AccountTag', 'ChoiceLink', 'SearchField', 'WordLine', 'web_css', 'StepCard', 'Table', 'TableWidget', 'configure_table', 'icons', 'middle_path',
    'Frame', 'InsertionLine', 'InfoMark', 'LimitField', 'MatrixForm',
    'List', 'ListWidget', 'StepList', 'ProgressBar', 'StartScreen', 'RadioButton', 'RadioGroup', 'Tabs', 'TabStrip', 'DecisionDialog', 'DecisionSection', 'TextArea', 'TextView',
    'refresh', 'refresh_tree', 'set_theme', 'set_layout_settings', 'layout_settings', 'tokens',
]
