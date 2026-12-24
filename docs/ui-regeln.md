# UI rules (binding for every agent and every chat)

They apply to every change to the windows of the app, whoever makes it
(Codex, Claude, others). Goal: a uniform appearance,
even when the work continues in new chats or with other tools.

## Responsibility

- `document_search/ui/kit/` (the kit) belongs to the lead. Other agents
  change it only when a task says so explicitly.
- All other windows are built only from the kit. If a component is
  missing, describe it in the PR under "Missing components" and work with the
  closest existing one; do not build your own copy.

## Technical locks (run in every test run)

Outside the kit, `tests/test_ui_kit_guard.py` forbids:
hex colors, `setStyleSheet`, text symbols as controls, tables and
trees without the presets, native date/decimal fields, windows without the
kit, cell widgets for display and actions, Qt controls created directly or
subclassed (rule `widget`: buttons,
inputs, selection lists, progress, tabs, lists, text areas,
scroll areas, `QGroupBox`, `QMessageBox`; the matching component is in
`kit/README.md`). The list of allowed old places
(`tests/ui_kit_guard_baseline.json`) must never grow.

**Switching while passing by:** whoever changes a file for a
task switches its controls to the kit in the same task
and lowers the list (`python -m tests.test_ui_kit_guard
--update`). Alias imports (`from .kit import CheckBox as QCheckBox`) are
resolved along the way. Exceptions only with a reason in the PR (the file is deleted in the same
task, or a component is missing; then "Missing components").

## Extending the kit

1. Use only tokens from `kit/tokens.py` (colors light and dark, sizes).
2. Every new component: docstring, entry in `kit/README.md` (table
   of components), test in `tests/test_ui_kit.py`, display in
   `kit/gallery.py`; create the gallery images under `docs/screenshots/kit/` again.
3. Existing interfaces stay backward compatible (new parameters with
   a default value).
4. Entry in the section on changes in `kit/README.md`.

## Texts and translation

- English is the source language in the code. The German translation is in `translations/de.ts`.
- Every converted module has an empty `QObject` class for the area, for example
  `class AboutTexts(QObject): pass`. Calls use `AboutTexts.tr("English text")`.
  Ambiguous words get a second parameter such as `AboutTexts.tr("Open", "verb")`.
- For plurals the source text holds `%n` and the third positional argument holds the count,
  for example `AboutTexts.tr("%n file(s)", "", n)`. Qt chooses the form that fits the count.
  Every source text with a count is listed with singular and plural in `translations/de.ts` and
  `translations/en.ts`; the English catalog contains only these texts. If the count can reach
  1,000, use `%Ln` instead of `%n` (number in the format of the Windows region).
  A fixed plural after `%1` is allowed only with a reason in `tests/test_mehrzahl.py`.
- Source texts are single string literals. F-strings, concatenations, keyword arguments
  such as `n=` and your own helper functions with their own translation context are forbidden.
  `%1`, `%2` and further placeholders are replaced only after translating.
- Notes for translators go into the line before, with `#:`. Keys in `#~` have no colon.
- `QLocale.system()` applies to date and number formats. The language of the interface
  and the languages of the documents are chosen independently of it.
  Date fields come from `ui/date_input.py` (order and separators of the region,
  placeholder letters of the interface language, ISO date always accepted).
  Dates, times, numbers and sizes are formatted for display only
  through `document_search/formatting.py`. Stored values, logs,
  exports, search requests and sort keys keep their data formats.
- `tests/test_translation_guard.py` checks the form of the calls and records untranslated
  literals in UI calls. After converting an area,
  `python -m tests.test_translation_guard --update` lowers the matching numbers.
  A second count (`tests/translation_guard_german_baseline.json`) records German literals
  in arguments of `raise` and in all strings of the report modules (`GERMAN_MODULES`).
- Error texts that users see are translated only when they are shown:
  `ConfigurationError(lambda: XTexts.tr("English text."))`, with placeholders
  `ConfigurationError(deferred(lambda: XTexts.tr("Setting %1 …"), key))` from `errors.py`;
  the values are captured when the error is raised, `#:` before it names each placeholder.
  Internal exceptions and developer tools are written in English only.
  `tests/test_i18n.py` checks the German catalog against the Qt extraction.

## Templates

The maintainer provides approved designs as a kit demo or as a test plan. A window
with a template is built exactly like it; it is accepted through image pairs with the line
"no deviation" or the list of deviations.

## Forms that unfold

Forms that unfold below an option of a `RadioGroup` use
`Form(..., dividers=False)`. Buttons that belong to a field are placed as
an action in the same row (`form.add_row(label, field, action)`).

## Checkable through the test run

Goal: the lead checks every version on Windows through
`start.cmd --testlauf` (see `docs/testlauf.md`); the user only starts the plan
and confirms the question on the screen.

1. Every new or changed function with a user interface can be reached and measured through the
   test run in the **same task**. If an action is missing, add
   it: `testlauf_steps.py`, plan validation in `testlauf_validation.py`,
   documentation in `docs/testlauf.md`, a test like the existing ones.
2. Measurements cover whatever would make an error visible: state and texts,
   geometry (overlap, cut-off, scrolling), duration, image. Exceptions
   and error messages go into the report, not only into `diagnostics.log`.
3. Effects outside the app are excluded (creating or disconnecting Windows
   connections, changes on the NAS, external programs). There,
   a record in the test run and a diagnostic event with code and
   duration are enough; the task lists them under "Manual check".
4. The confirmation on the screen stays; no plan and no action
   answers it. Test-run actions stay read-only.
5. Every task names, per part, the test-run action that checks the
   effect; the PR names the plan steps. The lead maintains the plans in
   `tests/fixtures/pruefplaene/` and evaluates the reports.
6. Real route: if an error lies on the route
   through the interface (which window with which account, which order
   of typing, Enter and searching, a click on a checkbox), the step takes
   exactly this route: buttons, key presses and clicks like a user, not a
   direct call of the function. Where this needs real data of the user, the step belongs
   in plan 0460 (read-only, image of the window concerned).
7. Fix equal errors equally: whoever fixes a cause looks for all places
   of the same kind (for example every window that takes over a service or an
   account) and names them in the PR, also the unchanged ones with a reason.

## Checking effort for Codex

Goal: fewer tokens for Codex without a loss of quality. The lead checks the interface
through the test run on real Windows; Codex secures the logic.

1. **No image pairs** if the effect can be checked by a test-run step.
   Codex names the missing step for the plan under
   `tests/fixtures/pruefplaene/` (a step with `pruefe` or `screenshot`)
   in the PR instead. Image pairs only for windows that no plan
   reaches yet.
2. **Targeted tests during the work:** only the modules concerned
   (`python scripts/run_test_modules.py test_x.py test_ui_kit*`; file name,
   path or pattern; unknown names are an error).
3. **The full run is mandatory** before the commit that finishes the task, with
   `python scripts/run_test_modules.py --jobs auto` (cores, at most 4;
   modules from `tests/seriell.txt` run one by one afterwards).
   `--slowest 15` names the slowest modules.
4. **Quiet output:** successful modules appear as one line;
   failures with full output.
5. **No long logs or reports in the context.** The lead puts
   the relevant excerpts into the task. Raw logs of test runs (`.txt`,
   `.log`) do not go into the repository (`.gitignore`); `docs/test-results/`
   gets only a summary (modules, duration, failures with output) and
   JSON measurements. Reason: otherwise, searches of the whole repository return hundreds of hits
   from logs.
6. **Rework instead of self-checking:** if the test run finds a
   deviation, a short addition to the task follows. The user's share stays one
   test run per version: start the plan, confirm the question on the screen.
7. **Loop protection:** the lead keeps a record of every finding.
   After more than two
   unsuccessful reworks, a finding that returns twice or three rounds
   without a falling number of findings there is no further addition; the lead
   analyzes the cause and presents a proposal.
