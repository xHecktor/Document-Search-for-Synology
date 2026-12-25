"""UI kit: every window is made of the same components.

The lead of the project owns this package; windows only use it. Rules and
components: ``document_search/ui/kit/README.md``. Gallery:
``python -m document_search.ui.kit.gallery``.
"""

from . import icons, tokens
from .layout import (Banner, ButtonRow, CheckGroup, CodeLabel, DragFrame, EmptyState, Form, FormRow, Frame, HelpList, InsertionLine, MatrixForm, PaneHeader, ScrollPane, Section,
                     Splitter, SplitterHandle, StepCard)
from .style import layout_settings, refresh, refresh_tree, set_layout_settings, set_theme, web_css
from .table import (CHIPS_ROLE, GROUP_DETAIL_ROLE, GROUP_ROLE, STATE_ROLE, TITLE_ROLE, ActionDelegate, KitDelegate, ChipDelegate, RadioDelegate, ColumnLayout, Table, TableWidget, Tree, TreeWidget,
                    configure as configure_table)
from .buttons import (
    Button, IconButton, Link, ChoiceLink, SegmentedGroup, StatusButton, MenuButton, SplitButton, ToolGroup)
from .fields import (
    CheckBox, CheckRow, Choice, DateField, DateTimeField, DecimalField, NumberField, TextField, LimitField,
    SizeField)
from .marks import AccountButton, ColorChoice, Rating, Chip, Swatch, AccountTag
from .menus import menu_row, CheckMenu
from .search_field import SearchField
from .texts import ExampleBox, Heading, Hint, InfoMark, PathLabel, StatusDot, StatusLine, middle_path, ElidedLabel
from .word_line import WordLine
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
