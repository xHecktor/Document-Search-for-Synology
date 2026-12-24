# UI kit `document_search/ui/kit/`

Every window is made of the same components. Deviations from the approved designs should be technically impossible
instead of being hunted afterwards.

The lead of the project owns this package. Windows use it; whoever misses a component reports it (see `AGENTS.md`)
instead of rebuilding it in the window.

## Rules

1. Outside `ui/kit/`: no hex colours, no `setStyleSheet`, no text symbols `● ○ ◀ ▶ ▲ ▼`, no `QTableWidget`/`QTableView`
   without the defaults, no Qt controls created directly (rule `widget`; the column "Replaces" below tells the
   component). Every module with its own `QDialog`/`QMainWindow` class imports the kit.
   `tests/test_ui_kit_guard.py` checks this. Existing places are listed in `tests/ui_kit_guard_baseline.json`; the
   list may only shrink: afterwards run `python -m tests.test_ui_kit_guard --update`.
2. Measures come from `tokens.py`: spacing 4/6/8/12/16, heights 28 (control), 32 (table row and header), 40 (pane
   header), radius 4, font 12/13/18.
3. Light/dark follows the window palette. `set_theme(widget, 'dark')` forces the mode for a subtree (gallery, tests).
   Every component calculates its own stylesheet again when the palette changes. The own stylesheet wins over the one
   of the window from `theme.py`, so components look right in windows that do not use the kit yet.
4. At most one primary button per button row (`ButtonRow` enforces it).
5. Every table names its fill column (`fill=`), otherwise `TypeError`.
6. No characters without a glyph in Segoe UI (`FALLBACK_GLYPHS`: ▾ ▸ ▴ ↳ ⋯ ✎ ⚠ ✓ ✕ ✖ ⌄) in visible texts: at the first
   use Windows needs about 400 ms in the GUI thread to find a substitute font. Use icons.

## Components

The docstring of each class has the full description.

| Component | Purpose | Replaces |
| --- | --- | --- |
| `tokens` | Colours for light/dark (also `mark`/`mark_text`, `danger`, `pdf_canvas`, `find_match`/`find_active`/`find_selection`, `file_line`/`file_paper`/`pdf_line`, `label_fallback`), measures, `qpalette(dark)` | values in `theme.colors`, `apply_theme` |
| `Button(text, primary=False, icon=None, danger=False)` | Primary or secondary button, 28 px; `danger` for deleting/removing | `QPushButton` + property `primary`, colour `destructive` |
| `Button.set_attention(bool)`, `is_attention()` | Primary button in the attention colour (`tokens.ATTENTION`), e.g. "Update search"; only for `primary=True` | `QPushButton#searchButton[dirty="true"]` |
| `SplitButton(icon, text, menu, primary=False)` | Main part runs the default action (signal `triggered`), the arrow opens the menu of all ways; `set_main_enabled(False, reason)`, `set_compact(True)` shows the icon only | two single buttons, `QToolButton` with `MenuButtonPopup` |
| `MenuButton(text)` | Button with a menu; the kit draws the arrow, an arrow in the text is refused | text with an arrow character |
| `StatusButton(state, text)` | Secondary button with state dot, word and arrow for a menu; `set_status(state, text)` | composed status buttons |
| `AccountButton(name, color, state)` | Account in status bar/header with a menu; `set_account(name, color)`, `set_status(state)` shows a second dot while not `ready` | account name as text, own colour dots |
| `AccountTag()` | Fixed account display without a choice, for dialogs; `set_account(name, color, nas='')` | account name as text |
| `ColorChoice(value, taken=())` | Choose an account colour from `tokens.ACCOUNT_COLORS`; the value is the key, `changed(str)`; `taken` mutes colours of other accounts | `QColorDialog`, free hex colours |
| `Link(text)` | Text link to another place of the app, signal `clicked`, keyboard | rich-text labels with `<a>`, buttons as links |
| `ChoiceLink(text, menu=None)` | Word with a menu of choices; `menu_requested` comes before opening | `Link` with an own context menu, rich-text words |
| `SearchField(text='')` | Search field with marks per word (`set_marks`, `set_highlights`, `set_changed_marks`), reports finished words (`word_finished`), menu per word (`word_menu_provider`), replacing with undo (`replace_word`), floating box with hint and list (`set_hint`, `set_completions`, `popup_state`), inserted placeholders (`mark_inserted`) | own underlines, pause timers and context menus in the search field |
| `CheckMenu()` | Menu with drawn check boxes (`add_check`) and round choice buttons (`add_choice`, exactly one per group) that stays open while checking; `addSection`, `add_caption`, `add_more`, `set_tail(anchor, fill)`; `committed(dict)` on closing, `choice_changed` at once, `choice_confirmed` on choosing the chosen one again | own menus with ticks, native `setCheckable` in menus (Windows 11 draws a tick without the box) |
| `WordLine(label)` | Line with clickable words and a muted rest: `set_words`, `set_scope`, `set_empty`; formulas (`kind` `syntax`, `function`, `notice`, `error`), `set_separator`, `set_max_lines`, `set_tooltip`; `scope_state()`, `elided()`, `visible_items()` for measurements | sentences with links, own lines of `Hint` and `ChoiceLink` |
| `IconButton(icon, label)` | Icon button 28 × 28, line icon 16 px, label required | `glyph_icon`, text symbols |
| `SegmentedGroup(options, icons=None, compact=False)` | Connected buttons, the active one filled, interface as `QComboBox`; icon segments with `icons={value: (icon, label)}`; `compact=True` for toolbars | `theme.Segmented` |
| `ToolGroup(items)` | Mixed group in one frame: `IconButton`, number and text field, `str` (muted label without a line), `QLabel` (counter with a line) | zoom, page and search of the preview toolbar |
| `TextField`, `NumberField` (90 px), `DecimalField`, `DateField`, `DateTimeField`, `Choice`, `CheckBox` | Inputs of 28 px. `NumberField(grouped=True)` with thousands separators of the region (amounts, not ports or years). `Choice(options, editable=True, placeholder=…)` for own input with suggestions, `set_option_enabled(value, False, reason)`. `CheckBox` with `setTristate(True)` shows the partial state as a filled square | own heights and stylesheets, `QDoubleSpinBox`, `QDateEdit`, `QDateTimeEdit` |
| `LimitField(value, maximum=100000, unlimited=False)` | Size limit in MB; `unlimited=True` allows "unlimited" (`limit()` → `None`); `cap_by(other)` never exceeds the other field (preview limit ≤ opening limit) | `NumberField` with a suffix and an own check |
| `SizeField(unit='MB')` | File size with unit KB/MB/GB (powers of ten); `bytes()`, `set_bytes()` without loss, `text()`, signal `changed` | `QSpinBox` with a fixed suffix "KiB" |
| `InfoMark(tooltip)` | Information icon, explanation as tooltip | explanations in brackets behind labels |
| `Swatch(color)` | Colour field for colours from data; invalid → `label_fallback` | `theme.badge_style` |
| `Rating(value, editable=False, maximum=5)` | Rating in stars, to show or to choose; `Rating.star_path(rect)` for delegates | star characters, own drawings |
| `StatusDot(state)`, `StatusLine(state, word, detail)` | Dot in the state colour; line with dot, bold word and muted detail (`set_detail_tone(tone)`; plain text, no HTML) | `state_label`, text with "● ", HTML in the detail |
| `icons.account_dot(color, widget)` | Dot in the account colour as `QIcon` for menus and table cells; `tokens.account_color`, `account_color_name`, `next_account_color` | own colour circles |
| `menu_row(menu, widget)` | Information row as a menu entry with minimum width; returns the `QWidgetAction` | own `QWidgetAction` with fixed widths |
| `web_css(widget)` | Kit values as CSS variables `:root{--kit-…}` for embedded web content; insert again when the theme changes | fixed colours in `map.css` |
| `Chip(text, removable, selected, tone='default'\|'warning')` | Pill of 20 px with a remove icon; `tone='warning'` for hints such as "probably" | style `nasChip`, coloured labels |
| `CheckRow(text, count=, icon=, expandable=, level=, tristate=)` | Row of a list of choices: always 28 px, counter on the right, space for the arrow always reserved; signals `toggled`, `expanded` | own rows of `CheckBox` + `Hint` + `IconButton` |
| `CodeLabel(text)`, `ExampleBox(text)` | Pattern or input as code; shaded example line | `PathLabel` for search patterns, `path_display.ExamplePath` |
| `HelpList()` | Dense help list: `add_section`, `add_row(pattern, meaning, hint, action=…, warning=…)`, `add_note`, `height_for_width(width)` before showing | own `QScrollArea` with a grid per row |
| `PathLabel(path, wrap=False)` | Path shortened in the middle with tooltip, or wrapped; copying gives the full path | `path_display.PathLabel` |
| `Heading(text, level=1)`, `Hint(text, wrap=True, tone='muted')` | Title 18 px; explanatory text 12 px, `tone` `muted`, `warning`, `error`, `info`, `ready`, `set_tone()` | `relative_font`, `role(..., 'muted')`, `QLabel[uiRole=…]` |
| `ElidedLabel(text, tone=None)` | One line, ends with "…" if space is short, full text in the tooltip; `shown_text()` | own shortening with `elidedText` |
| `Section(title, …)` | Section as high as its content: `collapsible`, `summary`, `fill`, `flat`, `grouped`, `sub`, `checkable`; `set_badge(text)`, `set_footer(buttons, note, warning)` | `theme.Section`, `QGroupBox` |
| `StepCard(number, title, subtitle)` | Number in a circle, title, subtitle, content, `set_footer([...])` | `StepCardHeader` |
| `Form` / `FormRow` | Grid "label 200 px \| field \| action", lines, help text below the field; `insert_row`, `take_row`, `move_row`, `row_of`, `row_count` | `theme.Form`, `QFormLayout` |
| `MatrixForm(columns)` | Form with value columns (e.g. home/away): `add_group(title)`, `add_row(label, [cells], tip=)`, `add_note` | several `Form` with the same rows |
| `ButtonRow(buttons, note, warning)` | Right-aligned button row, primary button last; `set_note`, `set_warning` | `theme.ButtonRow` |
| `CheckGroup(boxes, vertical=False)` | Several `CheckBox` as the value of one form row | `ButtonRow` with check boxes |
| `PaneHeader(title, detail, actions)` | Pane header of 40 px | own header rows |
| `DragFrame(content)` | Frame with a grip around a movable group; `set_active`, `set_lifted` | dragging without visible borders |
| `Splitter(orientation, key)` / `SplitterHandle` | Handle of 6 px, arrow keys, saved sizes limited to the space, `set_default_sizes` | `theme.Splitter`, `KeyboardSplitter` |
| `EmptyState(title, text, icon, action)` | Empty area; `set_followup(question, action, note)` for a follow-up offer | single hint labels |
| `Banner(kind, text, action, closable)` | Banner info/warning/error/ready | `connectionNotice`, coloured labels |
| `Table`, `TableWidget`, `configure_table(view, fill=...)` | Defaults of tables, see below | `interactive_table`, `ThemeItemDelegate` |
| `ActionDelegate(view, label, danger=False)` | Button in a cell, signal `triggered(index)`; `label` may return `(text, 'action'\|'danger'\|'plain')` per cell | cell widgets with `Button` |
| `ChipDelegate(view)` | Text with pills in a cell, optional title line (`CHIPS_ROLE`, `TITLE_ROLE`) | cell widgets with `Chip` |
| `RadioDelegate(view, label=…)` | Radio button per row (`CheckStateRole`), signal `chosen(index)` | `QRadioButton` as a cell widget |
| `KitDelegate(view)` | State dot and state colour through `STATE_ROLE`, also in trees: `tree.setItemDelegateForColumn(1, KitDelegate(tree))`; own delegates can use `frame()` | text without a dot, own delegates |
| `Tree`, `TreeWidget` | Tree with the defaults of tables, line icons as arrows | `QTreeView`, `QTreeWidget` |
| `icons.icon(name, widget)` / `icons.NAMES`, `file_icons` | Line icons; 16 file types (`file_kind`, `file_pixmap`, `file_icon`) | `glyph_icon` |
| `ProgressBar(busy=False, text=False)` | Progress of 6 px; `set_busy(True)` or `setRange(0, 0)` indeterminate; `text=True` shows `setFormat` | `QProgressBar` |
| `Tabs(frame=True)`, `TabStrip()` | Tabs of 32 px; `TabStrip` without a page area, with buttons per tab: `add(title, page=None, buttons=())`, `stack`, `trailing(widget)` | `QTabWidget`, `QTabBar` with an own button row |
| `List`, `ListWidget(row_height=28\|32, multi=False, dividers=False)` | Simple list, selection as in tables, `rows_height(n)` | `QListView`, `QListWidget` |
| `StartScreen(name, …)` | Start screen with flowing progress and a display for hangs; `set_step`, `beat`, `finish` | splash images |
| `StepList(steps)` | List of steps in assistants: `set_state(i, 'offen'\|'fertig'\|'warnung')`, `set_optional`, `set_step_enabled`, `select(i)`, signal `step_chosen(int)` | own step delegate in the window |
| `TextView(text, rich=True, mono=False, wrap=True, links=True, max_lines=None)` | Read-only text with links | `QTextBrowser` |
| `TextArea(text, placeholder=, read_only=False, mono=False, wrap=True, lines=4)` | Plain text: input, or large read-only texts | `QPlainTextEdit`, `QTextEdit` |
| `RadioButton(text)`, `RadioGroup(options, details_follow=True)` | Radio button; group with `value()`, `set_value()`, `changed(value)`, `add_detail(value, widget)` | `QRadioButton`, `QButtonGroup` |
| `Frame(tone='plain'\|'accent')`, `InsertionLine()` | Frame without an area; insertion line while dragging (`show_at(x, y, width)`) | `QFrame#conditionRow`, `#orGroup`, `#criteriaInsertionLine` |
| `ScrollPane(widget, surface='card'\|'window'\|'pdf_canvas', horizontal=False, resizable=True)` | Scrolling area | `QScrollArea` |
| `DecisionDialog(title, text, parent, accept=, reject=, width=640)` | One question with sections before an action: `section(title, text)` → `DecisionSection` with `choice`, `check`, `password`, `details`, `note`; `values()`, `set_accept_enabled(ok, reason)`. Create no sections without a reason; one question per action | several `MessageBox` in a row, an own `QDialog` per decision |
| `message_dialog.MessageBox` (outside `kit/`, made of components) | Question, hint, error with results as in Qt; `MessageDialog(..., checkbox_text=, captions=)` | `QMessageBox` |

## Tables

`Table(fill=0, align={3: 'right'}, key='pdf-check')`:

- no grid lines, a line below every row, rows and header 32 px
- alignment per column for header and cells
- selection bar of 3 px on the left
- group rows: set `GROUP_ROLE` on column 0; the row runs across all columns
- addition of a group row (count, "· Meaning 1"): `GROUP_DETAIL_ROLE` or
  `TableWidget.set_group_row(row, text, detail)`; the title stays semi-bold, the addition stands muted behind it
- if the model knows its group rows, it offers `group_rows(first, last)` (row numbers in the range, inclusive); the
  table then does not ask every row for `GROUP_ROLE` (large lists). No subclass of `Table` for that
- state cells: `STATE_ROLE` (same value as `theme.STATE_ROLE`) with a state from `tokens.STATES`; drawn as dot and text
- paths are shortened in the middle, other text on the right
- the header draws text and sort arrow itself; the text ends before the arrow

Column widths:

- The columns get the width of their content (header and longest value of the first 200 rows, at most 240 px), the
  fill column gets the rest.
- Dragging an edge changes only this column. If the space does not suffice, the horizontal scroll bar appears; no
  column gives up space.
- The fill column adapts only when the table changes its size and never gets narrower than its base width.
- A double click on an edge fits the column to its content without a limit.
- Context menu of the header: "Reset column widths".
- `key=` saves the widths of the user below `tables/<key>`.
- `caps={column: px}`: own limit per column.
- `widths={column: px}`: fixed start width without measuring (action columns, cell widgets;
  `ActionDelegate.width_for(view, 'Remove')`).
- `fill_min=px`: minimum width of the fill column.

`set_layout_settings(settings)` sets the store for widths and splitter sizes of all components without their own
`settings=`. Without it they lie in the Windows registry and survive a new installation.

## No cell widgets

`setIndexWidget`/`setCellWidget` only for inputs that are edited in the cell. Delegates draw displays and actions:
`ActionDelegate`, `ChipDelegate`, `RadioDelegate`, `KitDelegate` with `STATE_ROLE`. Cell widgets lie above the row,
cover lines and background and stay at the old place when rows are grouped or filtered.

## Painting

Use `with QPainter(self) as painter:`. A painter that only goes out of scope can outlive the paint event while another
thread looks at its frame, and Qt crashes (`tests/test_painters_end.py`).

## Windows without a design

1. Margin of the window 16 px, 12 px between sections.
2. Content in `Section` (simple dialogs) or `StepCard` (procedures with steps). No `QGroupBox`, no frames around
   single fields.
3. Inputs in `Form`; label column 200 px, help text below the field.
4. Exactly one `ButtonRow` at the bottom; primary button on the right, "Cancel" left of it.
5. States as `StatusLine` or `Banner`, never as coloured text.
6. Paths as `PathLabel`, tables as `Table`/`TableWidget`.
7. Empty lists show `EmptyState` instead of an empty table.
8. Matches in rich text with `tokens.palette(widget).mark`/`mark_text`; modules without a widget get the colours as
   parameters from the caller.

## Moving a window to the kit

1. Use components, remove own stylesheets, colours and text symbols.
2. Move tables to `Table`/`TableWidget` or `configure_table`. The defaults set `ownColumns` and `_header_actions`, so
   that `theme.apply_layouts` puts no second rule for columns on top.
3. Run `python -m tests.test_ui_kit_guard --update` and commit the shorter list too.
4. Compare light and dark with the design.

## Gallery and tests

```bash
python -m document_search.ui.kit.gallery
QT_QPA_PLATFORM=offscreen python -m document_search.ui.kit.gallery --out docs/screenshots/kit
QT_QPA_PLATFORM=offscreen python -m unittest tests.test_ui_kit tests.test_ui_kit_guard
```

The gallery shows all components in light and dark next to each other. With `--out` it saves `kit-light.png`,
`kit-dark.png` and `kit-gallery.png` (device pixel ratio 2). `test_ui_kit.py` also checks that the colours match
`theme.colors` as long as `theme.py` exists.

Rules for extensions: `docs/ui-regeln.md`.
