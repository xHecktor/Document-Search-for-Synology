# Changelog

All notable changes are listed here, newest first. Earlier development happened in a private
repository; its history is not published. Changes not yet collected for a release are in `changes/`.

## 0.49.0

- The interface language can also be chosen in the menu **Help → Language / Sprache**. The menu name shows both languages, so the entry can be found in an interface you cannot read.
- External OCR: every handed off file has a button "Cancel". It deletes the unchanged copy in the handoff folder and forgets the order; the original stays unchanged.
- External OCR: the app shows whether ABBYY Hot Folder is running and warns if a PDF is not picked up for three minutes.
- "Open ABBYY Hot Folder" under Settings › Processing opens Hot Folder; before, it opened FineReader.
- Opening the handoff or return folder no longer stops the interface for up to a second.
- The menu of a search word is no longer cut off when similar terms arrive while it is open. This happened to menus wider or higher than two thirds of the screen.
- If an export to another OCR program is canceled or a file cannot be read, no incomplete PDF stays in the exchange folder.
- Photos: a place that Photos does not know now also counts together with stars, favorites, topics or albums; the estimated place decides. Before, stars alone decided.
- Links to the saved sign-ins also work while the settings are open.
- Damaged progress files of the text recognition and damaged answers in the filter check no longer end the task.
- When restoring an original, trying OCR on one page or taking over an ABBYY result fails, the log now names the reason.
- The button "Check current PDF …" under Settings › Diagnosis is gone. It was a tool for development and has not worked since 0.45.
- For developers: the code of logic and interface is cleaned up and easier to check (tasks 51 and 52). Windows, texts, requests, files and log entries are unchanged.
- For developers: the controls of the kit are split by kind (`texts`, `buttons`, `menus`, `fields`, `marks`, `search_field`, `word_line`) instead of one file `widgets.py`. The interface is unchanged.
- For developers: code that only tests still called is removed, among it the first ABBYY hand-over from 0.35.0. The hand-over to a Hot Folder under "External program" is unchanged.
- For developers: leftovers of ABBYY as a program of the direct text recognition are removed. It could not be chosen there since the Hot Folder tasks moved to "External program"; that way, its tasks and its settings are unchanged. Old settings with ABBYY as the program still change to "Automatic".
- Test run: reports write the made-up words of the plans with an underscore, so that a report backed up on the NAS is no longer found by the next run. Invented results no longer load a preview. New step `language_menu` (Help → Language / Sprache). Actions and their checks are tables instead of two long functions. Three steps no longer report errors that the app does not have (`terms_real`, `search_button_load_more`, `real_spellings`).

## 0.48.0

- Closing a window right after opening it no longer logs an error of the dividers.
- Comments, documentation, developer messages and names in the code are now in English; the behavior and both languages of the app are unchanged (task 49).
- The documentation and the comments of the UI kit are in English. The application is unchanged.
- The test run is now in English: options (`--test-run`, `--report`; the old ones keep working), plans, report (`report.json`), modules and documentation. Old plans are converted with `scripts/convert_test_plan.py`; account colors in existing settings are taken over (task 49).
- Forms and button rows ask each control only once for its width; opening the settings does less layout work.
- Fix a rare crash while drawing: painters now end before the paint event returns, also when the watchdog for stalls looks at the same moment.
- The "PDF check" window is prepared without noticeable pauses: open jobs, folder names and modules are read in the background, and the sections are laid out in small steps. On Windows the installed fonts are read bit by bit; right after a start of the computer this stopped the interface for several seconds (task 50).
- A settings page that is opened for the first time shows its frame at once; the contents follow in small steps. Large dictionaries no longer slow down the interface while their languages are read (task 50).
- The main window appears faster. The hidden sections of the result filters are built after the first picture (task 50).
- Sorted result lists take further pages much faster (task 50).
- The log names what the interface was doing when Qt itself paused it: event type, kind of control and running timers, without texts or paths (task 50).
- The window for a storage location keeps its height while its contents load (task 50).
- With many dictionaries installed, the search first gets the word indexes for the languages of your documents; the others follow (task 50).
- The map view gets more time for its first start on slow drives before the app reports that it could not be loaded (task 50).
- Fixed a rare crash when a window with a table is closed.

## 0.47.0

- The interface is available in English and German. Settings → General → Language is visible; "Automatic" follows the Windows display language, any language other than German gets English (task 43).
- Translate the remaining German texts of the English interface: preview notices, Synology Drive and Photos messages, metadata names, transfers, update messages, program installation errors and recorded reasons in the error list. The German interface is unchanged.
- The start screen follows the language chosen in the settings.
- Fix places that compared German display texts and therefore did not work in English: label names in the preview, the size tooltip and the detection of connection errors.
- `tests/test_german_index.py` lists every German text in the app outside the translation calls; a new one fails the test.
- Use the same words throughout the English interface: "result" instead of "hit", "filename", "canceled".
- Error messages use English source texts and the German catalog (task 43 B7): errors of `SearchError` and its subclasses (settings, downloads, cache, DSM, Drive, Photos, preview, updates and installer, search filters, sign-in) are translated when they are shown, not when they are raised; placeholders `%1`, `%2` are filled in afterwards (`errors.deferred`). Connection failures, the restart message and the missing share mapping as well. The German interface is unchanged (`tests/fixtures/texte_de/fehlertexte.json`, `tests/test_fehlertexte_texts.py`).
- Developer texts are English only: reasons, states and errors of the API diagnosis report, internal exceptions and the file proof of tool checks. Stored values of saved diagnosis reports stay readable (`api_diagnostics/values.py`).
- Disabled reasons of controls (`ui/theme.py`) compare captions and hints in the interface language and use the German catalog.
- The error code 1600 of the Universal Search is recognized in German and English messages.
- The translation guard also counts German literals in `raise` arguments and in the report and developer modules (`tests/translation_guard_german_baseline.json`); the list is empty.
- Preview and isolated tool workers report failures in the interface language. The startup message for unreadable settings also uses the interface language.
- Prevent a crash when native windows are destroyed while input filters are active.
- Languages of the documents are a separate setting (task 43 C): Settings → Search → "Languages of your documents" (`document_languages`). Spell checking, spellings, word forms, synonyms and translations follow this choice, independent of the interface language and of text recognition (OCR). German is one language among others and can be switched off; the last selected language cannot.
- Existing settings files behave as before until the selection is changed and saved. On first start, the app selects the Windows display language, plus English if that language is German, or English if the language is unknown.
- Without German, OpenThesaurus, the supplied German terms and the WikDict translations (always pairs with German) are not used. Files, saved terms and the choice of translations are kept.
- Changes apply after saving without a restart; running checks for the previous selection are discarded.
- The settings dialog shows the saved languages again after closing it without saving.
- Test run: the step `rechtschreibung_sprachen` can also switch off `de`.
- Display dates, times, numbers and file sizes in the Windows regional format independently of the interface language (task 43 C).
- Keep search condition values editable with either decimal separator and accept ISO dates in every region.
- Show search functions in the interface language and accept both English and German operator names (task 43 C).
- Add an English manual alongside the German manual, link matching pages, and open the manual in the active interface language.
- Offer the Windows installer in English and German, select the language from Windows, and use English as the fallback.
- Show the right singular and plural for every count in German and English, for example “1 Seite” and “2 Seiten”, “1 page” and “2 pages” (task 43). English gets its own small catalog for these forms.
- Correct two typing errors in the German interface (lab sign-ins, device trust).
- Translate "Last error" in the result of a batch job; it was always German before. Testlauf plan `0530-laden-speicher-en.json`: plan 0530 with the English interface (task 43).
- The size limit field shows and accepts "unlimited" in the interface language; it was always German before. The German interface is unchanged. Developer errors of the UI kit are in English (task 43).
- Testlauf plan `0600-operatoren-funktion-en.json`: plan 0600 with the English interface. The queries stay as typed in the German plan, so it also covers German operator names in the English interface.
- Fix the PaddleOCR self-test, which ran again at every start for about ten seconds after an app update; a passed test now holds until the program, its models or the app version change.
- Saving another interface language restarts the app by itself and restores the search; before, only the button "Restart now" did.
- Fix small empty windows that flashed up when filter rows, dialogs with a text, notes about disabled buttons or the demo window were built.
- Fix two steps of the Testlauf that failed since the settings start with "General" (plan 0440).
- Testlauf plans without NAS run on Windows in CI (task 48): `document_search/testlauf_inprocess.py` (`run_plan`) runs a plan with `DemoService` through the same runner as `start.cmd --testlauf`, in an isolated temporary profile, and writes `bericht.json` and `diagnostics.log`. It is for tests only; the consent of `run_cli` is unchanged.
- `tests/test_pruefplaene_ci.py` runs every plan of `tests/fixtures/pruefplaene/ci-plaene.txt` at the display scales 1, 1.25 and 1.5 with the `windows` platform plugin and fails on any step with an error; the new CI job `testlauf-windows` keeps the reports as artifact `testlauf-berichte`.

## 0.46.11 (not released yet)

- Use English source texts and the German catalog for the last places of the guard list (task 43 B6): file actions and the open confirmation, the photo map with its web page (`texts.js` from the app instead of German texts in `map.js`), photo filters and places, keyboard help, license information, close and deferred dialogs, availability choices, splitter, start screen and the migration error. The German interface is unchanged; the guard list is empty.
- Compare the German texts of these windows and check pseudo-language layout in Testlauf (window `rest_b`).
- The start screen channel carries step and text keys; the start screen shows them in the interface language and still shows texts sent by earlier versions unchanged. Its state reports the step keys, which Testlauf compares instead of German step texts.
- Session states of the sign-in manager are keys; German states of earlier versions are still read. Share inventory states, API diagnosis states and the error state of tool proofs are keys as well.
- Error texts of the remembered terms (TermsStore) and the rejected password are translated when they are shown, not in worker threads.
- The developer tools for API diagnosis, the filter test package and the search benchmark write English messages.
- Testlauf and tests compare keys and translated texts instead of German captions (photo groups, start screen steps, map notice).

## 0.46.10 (not released yet)

- Text snapshots of the Testlauf no longer depend on the running application:
  - The search-filter bar hides removed chips at once. Inside a Testlauf step (a slot of the running event loop) their deferred deletion waited until the step ended, and the snapshot captured the chips of earlier states again.
  - `isolated()` writes numbers in the region of the references ("C") instead of the computer's region ("1,02 KB" on a German Windows), keeps the load report of the running search apart from the searches of a snapshot, and does not announce snapshot tasks to the Testlauf runner, so the synthetic search error of the main-window snapshot no longer reaches `ausnahmen`.
  - The pseudo-language measurement waits until the layout is stable and reports the measuring branch and the needed size in `text_geometrie`.
- `tests/test_snapshot_desktop.py` measures the filter bar, search-condition and main-window snapshots on the real Windows desktop (`windows` platform plugin) in a used application; `tests/test_snapshot_isolation.py` runs every snapshot next to a used main window with a runner stand-in and is split into three modules (`_2`, `_3`).

## 0.46.9 (not released yet)

- Text snapshots of the test run no longer depend on the computer or the user profile: they run in the shared frame `isolated()` (`document_search/snapshot_isolation.py`) with empty profile folders, an empty program search path, unreadable program folders and invented Windows program paths, empty layout stores, no network or registry and a temporary diagnosis log. Before, a used Windows profile added saved layout values, the size of a real LibreOffice installation and its dictionaries to the snapshots.
- Views that still read the layout store of earlier versions (registry under Windows) get it from `ui/layout_store.py`; the search-condition snapshot no longer reads or changes the real store.
- The synthetic search error of the main-window snapshot stays out of the real diagnostics until the snapshot window is closed; a follow-up fetch could report it in the next Testlauf step.
- The consent and About dialogs of the Testlauf window step have capture functions (`consent_texts`, `about_texts`) like the other snapshots.
- `ui/theme.py`: the step badge name and the column-width menu use English source texts with the German catalog (guard list 68 → 66).
- `tests/test_snapshot_isolation.py` captures every snapshot with an empty and an invented full profile (`tests/snapshot_profile.py`).

## 0.46.8 (not released yet)

- Use English source texts and the German catalog for the settings window, its navigation and the search, processing, program, dictionary and diagnosis pages (task 43 D2b). The German interface is unchanged.
- Compare the settings window's German text and check pseudo-language layout in Testlauf (window `einstellungen`).
- Dictionary dates are kept as ISO dates and shown as "As of …" in the interface language; dates saved as "Stand dd.mm.yyyy" by earlier versions are still read. Dictionary states and the diagnosis states are keys.
- The diagnosis error list shows areas by key; areas written in German by earlier versions are still read. The shared diagnosis report is written in the interface language.
- The session keep-alive state is a key with its interval instead of a German text.
- Dictionary, WikDict and map tile errors are translated when they are shown, not in worker threads.
- In the diagnosis the "Programs and updates" buttons share the field of their state, so the other states keep the full width; in the settings program table the reason for a disabled action stands on its own line above the buttons.
- Remove the unused module `ui/settings_0391.py`.
- Testlauf and tests compare keys, ISO dates and translated texts instead of German captions; the steps of plan 0530 that expect German settings texts run with the German catalog in the tests.

## 0.46.7 (not released yet)

- Use English source texts and the German catalog for the account, sign-in and storage settings (task 43 D2a). The German interface is unchanged.
- Compare the German texts of the NAS, account, sign-in and storage settings and check pseudo-language layout in Testlauf (window `einstellungen_konten`).
- Keep keys instead of German display texts for share check reasons, share inventory states, notes and sources, saved sign-in kinds and the check status of storage mappings; the storage page translates them when it shows them.
- The automatic connection events store `no_drive` for a connection without a drive letter; events written by earlier versions with "ohne Laufwerk" are still read and shown in the interface language.
- Translate Windows Credential Manager messages and the DSM address check when they are shown, not in worker threads.
- `access_buttons_for` reports the Windows sign-in buttons as keys (`connect`, `connect_for`, `logout`, `manage`).
- Remove unused methods of the storage table (`select_location`, `choose_smb`, `choose_folder`).
- Testlauf and tests compare states, keys and translated texts instead of German captions for these pages.
- The Testlauf text snapshots measure rich-text labels such as choice links by their rendered text, and the snapshot of the account pages no longer runs the delayed address check.
- `test_sortierung_34` collects its tables in the GUI thread, so a later garbage collection in a worker thread no longer destroys them (Windows access violation from the second run on).

## 0.46.6 (not released yet)

- The search-condition text snapshot no longer depends on the date: keys of the technical view are formed after epoch seconds become `[epoch]`; a test compares the snapshot on two dates.

## 0.46.5 (not released yet)

- Use English source texts and the German catalog for the setup assistant, the setup overview, the general dialogs, programs and tools with their updates, the download history and the processing tasks (task 43 D5). The German interface is unchanged.
- Compare the setup and program windows' German text and check pseudo-language layout in Testlauf (window `einrichtung`).
- Store keys instead of German display texts for program states, actions, sources, check labels and provider messages; worker threads no longer produce display text. Tool checks saved by earlier versions with German texts are still read and shown.
- Translate the buttons of message dialogs and the "not connected" configuration message in the interface language.
- The PDF check exchange reads the program state by key instead of comparing it with "Fehler".
- Remove unused methods of the settings dialog left over from earlier pages.
- Testlauf and tests compare states, keys and translated texts instead of German captions; the program table's group rows use the keys `group:programs` and `group:dictionaries`.

## 0.46.4 (not released yet)

- Use English source texts and the German catalog for the network share, mapping, NAS folder and NAS check windows (task 43 D3). The German interface is unchanged.
- Compare the German texts of these windows and check pseudo-language layout in Testlauf (window `netzdialoge`).
- Translate Windows share, automatic connection and NAS check messages when they are shown, not in worker threads; worker errors reach the window through the GUI thread.
- Keep keys instead of display texts for occupied drive letters, failed automatic connections and NAS check job errors.
- Read the chosen NAS address from the list entry's data, not from its shown text.
- Testlauf compares states, keys or texts in the interface language for these windows instead of German captions.
- Wrap the sign-in hint of the mapping dialog, and keep the "In Windows" line of the network shares window in its own module.

## 0.46.3 (not released yet)

- Use English source texts and the German catalog for the PDF check and its exchange folder (task 43 D4). The German interface is unchanged.
- Compare the PDF check's German text and check pseudo-language layout in Testlauf (window `pdfpruefung`).
- Store keys instead of display texts for check reasons and comparison notes; results saved by earlier versions with German texts are still read.
- Write the CSV report of the PDF check in the interface language, translated from the stored keys when the window writes it; in German it is unchanged.
- Translate messages of the PDF check and OCR workers in the window, not in the worker threads.
- Keep the whole trial row in the PDF check preview, and give the wrapped ABBYY status words and the backup note of the placement form their full height.
- Testlauf compares states and keys of the PDF check instead of German captions.

## 0.46.2 (not released yet)

- Use English source texts and the German catalog for the search conditions, similar terms, saved searches and the search help (task 43 D1). The German interface is unchanged.
- Store ids instead of German display texts for the collapsed history groups of "My searches" and the operator status file; values written by 0.46.1 are still read.
- Compare the search conditions' German text and check pseudo-language layout in Testlauf (window `suchbedingungen`).
- Find search filters by their German names and synonyms in every interface language; field names and groups of the filter picker come from the converted field catalog.
- Date fields of the filter bar and the search conditions, and dates in condition sentences, follow the system region for order and separators; the placeholder letters follow the interface language (German keeps TT.MM.JJJJ). Every date field also takes an ISO date such as 2026-03-05. The tooltip of "Add search filter" takes its shortcut from the key sequence.
- Use English source texts and the German catalog for the "Spelling" section of the filter bar; its rows show their names, not internal keys, as tooltip. Testlauf compares the section by row keys, and the filter bar snapshot records it in two new states instead of depending on timing.
- Category check boxes of the filter bar no longer show their internal id as tooltip.
- Test runs and tests compare term states, language codes, group ids and dictionary keys instead of German captions.

## 0.46.1 (not released yet)

- Use English source texts and the German catalog for the result filter sidebar, its facets, the active filter chips, the search filter chips and the filter picker (task 43 B4). The German interface is unchanged.
- Compare the filter bar's German text and check pseudo-language layout in Testlauf (window `filterleiste`).
- Show why a marked search filter cannot form an OR group yet; the reason next to the button no longer collapses to zero width.
- Give active filter chips a filter key, so Testlauf and tests no longer compare their captions.
- Keep the synthetic search error of the main window snapshot out of the diagnostics, so Testlauf no longer reports it as a surface error.

## 0.46.0 (not released yet)

- Use English source texts and the German catalog for the main window, its menus and the controls that supply their text.
- Compare the main window's German text and check pseudo-language layout in Testlauf. Preview and main-window snapshot keys are independent of widget order.
- Report scrollable content outside the window separately from layout defects.

## 0.45.12 (not released yet)

- Register the windows of the OCR text snapshot with the current Testlauf step, so the Testlauf dialog watcher no longer rejects them as unexpected dialogs.

## 0.45.11 (not released yet)

- Keep the synthetic error cases of the OCR text snapshot out of the diagnostics, so Testlauf no longer reports them as surface errors.

## 0.45.10 (not released yet)

- Use English source texts and a German catalog for the OCR windows and the OCR messages (task 43 B5). The German interface is unchanged.
- Return messages from OCR worker processes as keys with values; they are translated in the app.
- Give external tools stable state, action and source keys, so program logic no longer compares displayed texts.
- Add OCR text comparisons and pseudo-language checks to Testlauf.
- Rebuild the OCR language list only after a check box change has finished, so the clicked item is not destroyed while Qt still uses it.

## 0.45.9 (not released yet)

- Use English source texts and a German catalog for the document preview, shared metadata and storage descriptions.
- Add preview text comparisons and pseudo-language checks to Testlauf.

## 0.45.8 (not released yet)

- Use English source texts with a German catalog for the UI kit (task 43 B1). The German interface is unchanged.
- Load the German catalog in the start screen process without compiling it.

## 0.45.7 (not released yet)

- Close an unresponsive start screen before reporting a data migration error.
- Submit the latest search text when typing continues during the spelling wait.
- Keep the Connection settings page lazy when a background status update arrives.

## 0.45.6 (not released yet)

- Use the same spelling wait for the Search button, Enter and the Search shortcut.
- Open the data migration dialog only after the start screen has closed.

## 0.45.5 (not released yet)

- Record whether the Windows OCR worker joined its process job and how many processes remain after cleanup.
- Wait for Windows OCR processes to release their handles when a job is terminated.
- Cancel deferred section scrolling when the PDF audit dialog is destroyed.

## 0.45.4 (not released yet)

- Check settings height after the scroll area and its layout settle.
- Wait for Windows OCR subprocesses to exit before releasing temporary files.

## 0.45.3 (not released yet)

- Isolate word-menu choices between spelling test-run steps and report checkbox states when a search does not restart.

## 0.45.2 (not released yet)

- Give the staged spelling test run more time to finish and report the remaining search state on timeout.

## 0.45.1 (not released yet)

- First public version.
- Privacy check before every push (Git hook activated by `start.cmd`) and on GitHub after every push.
