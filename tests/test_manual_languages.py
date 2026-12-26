"""Keep both manuals, the installer messages and the Help action in sync."""

from codecs import BOM_UTF8
from itertools import groupby
from pathlib import Path
import re
import unittest
from unittest.mock import patch
from urllib.parse import unquote, urlsplit


ROOT = Path(__file__).resolve().parents[1]
DE_MANUAL = ROOT / 'docs' / 'handbuch'
EN_MANUAL = ROOT / 'docs' / 'manual'
README_DE = ROOT / 'README.de.md'
README_EN = ROOT / 'README.md'
# German page (the published version 0.47.0 links to docs/handbuch/, so its names stay): English page.
MANUAL_FILES = {
    'README.md': 'README.md', 'einrichten.md': 'setup.md',
    'einstellungen.md': 'settings.md', 'fehlerbehebung.md': 'troubleshooting.md',
    'groessengrenzen.md': 'size-limits.md', 'mehrere-konten.md': 'multiple-accounts.md',
    'pdf-pruefung.md': 'pdf-check.md', 'suchen.md': 'searching.md', 'tastenkuerzel.md': 'shortcuts.md',
    'trefferfilter.md': 'result-filters.md', 'vorschau-und-oeffnen.md': 'preview-and-opening.md',
}
HEADING = re.compile(r'^(#{1,6})[ \t]+(.+?)\s*$', re.MULTILINE)
LINK = re.compile(r'\[[^\]\n]*\]\(([^)\s]+)\)')


def heading_levels(text):
    return [len(level) for level, _ in HEADING.findall(text)]


def table_row_counts(text):
    return [sum(1 for _ in rows)
            for is_table, rows in groupby(text.splitlines(), lambda line: line.startswith('|'))
            if is_table]


def heading_ids(text):
    ids = set()
    for _, title in HEADING.findall(text):
        slug = re.sub(r'[^\w -]', '', title.lower()).replace(' ', '-')
        anchor = slug
        suffix = 1
        while anchor in ids:
            anchor = f'{slug}-{suffix}'
            suffix += 1
        ids.add(anchor)
    return ids


class ManualTests(unittest.TestCase):
    def test_manuals_have_the_same_files(self):
        for folder, names in ((DE_MANUAL, MANUAL_FILES), (EN_MANUAL, MANUAL_FILES.values())):
            with self.subTest(folder=folder.name):
                self.assertEqual({path.name for path in folder.iterdir()}, set(names))

    def test_manual_page_structure_matches(self):
        for name, english_name in sorted(MANUAL_FILES.items()):
            with self.subTest(page=name):
                german = (DE_MANUAL / name).read_text(encoding='utf-8')
                english = (EN_MANUAL / english_name).read_text(encoding='utf-8')
                self.assertEqual(heading_levels(german), heading_levels(english))
                self.assertEqual(table_row_counts(german), table_row_counts(english))

    def test_manuals_link_to_the_other_language_at_the_top(self):
        pages = dict(MANUAL_FILES)
        for folder, other, names in ((DE_MANUAL, EN_MANUAL, pages),
                                     (EN_MANUAL, DE_MANUAL, {english: german for german, english in pages.items()})):
            for name, other_name in sorted(names.items()):
                path = folder / name
                with self.subTest(page=path.relative_to(ROOT)):
                    lines = path.read_text(encoding='utf-8').splitlines()
                    first_paragraph = next(line for line in lines[1:] if line.strip())
                    switch = f'../{other.name}/{other_name}'
                    self.assertEqual(LINK.findall(first_paragraph), [switch])
                    for target in LINK.findall('\n'.join(lines)):
                        if target != switch:
                            destination = (folder / unquote(urlsplit(target).path)).resolve()
                            self.assertNotIn(other, destination.parents, target)

    def test_relative_links_resolve(self):
        pages = [README_DE, README_EN]
        pages += sorted(DE_MANUAL.glob('*.md')) + sorted(EN_MANUAL.glob('*.md'))
        for page in pages:
            for target in LINK.findall(page.read_text(encoding='utf-8')):
                url = urlsplit(target)
                if url.scheme or url.netloc:
                    continue
                with self.subTest(page=page.relative_to(ROOT), target=target):
                    destination = page.parent / unquote(url.path) if url.path else page
                    self.assertTrue(destination.is_file(), destination)
                    if url.fragment:
                        self.assertIn(unquote(url.fragment),
                                      heading_ids(destination.read_text(encoding='utf-8')))

    def test_root_readmes_have_matching_headings_and_manual_links(self):
        german = README_DE.read_text(encoding='utf-8')
        english = README_EN.read_text(encoding='utf-8')
        self.assertEqual(heading_levels(german), heading_levels(english))
        # Table of the manual pages, then its table of contents.
        pages = ('einrichten.md', 'suchen.md', 'trefferfilter.md', 'vorschau-und-oeffnen.md',
                 'einstellungen.md', 'pdf-pruefung.md', 'README.md')
        for text, manual, names in ((german, DE_MANUAL, pages),
                                    (english, EN_MANUAL, [MANUAL_FILES[name] for name in pages])):
            manual_links = [link for link in LINK.findall(text)
                            if link.startswith(('docs/handbuch/', 'docs/manual/'))]
            self.assertEqual(manual_links, [(manual / name).relative_to(ROOT).as_posix() for name in names])


def installer_sections(raw):
    source = raw.decode('utf-8-sig').replace('\r\n', '\n')
    parts = re.split(r'^\[([^\]\n]+)\][ \t]*$', source, flags=re.MULTILINE)
    return dict(zip(parts[1::2], parts[2::2]))


class InstallerLanguageTests(unittest.TestCase):
    def setUp(self):
        self.raw_installer = (ROOT / 'packaging' / 'installer.iss').read_bytes()
        self.sections = installer_sections(self.raw_installer)

    def test_installer_sections_match_for_lf_and_crlf(self):
        lf = self.raw_installer.replace(b'\r\n', b'\n')
        crlf = lf.replace(b'\n', b'\r\n')
        self.assertEqual(installer_sections(lf), installer_sections(crlf))

    def test_windows_language_detection_with_english_fallback(self):
        self.assertTrue(self.raw_installer.startswith(BOM_UTF8))
        self.assertEqual(self.sections['Languages'].strip().splitlines(), [
            'Name: english; MessagesFile: compiler:Default.isl',
            r'Name: german; MessagesFile: compiler:Languages\German.isl',
        ])
        setup = self.sections['Setup'].splitlines()
        for directive in ('LanguageDetectionMethod=uilanguage', 'UsePreviousLanguage=no',
                          'ShowLanguageDialog=auto'):
            self.assertIn(directive, setup)

    def test_each_custom_message_has_both_languages(self):
        outside = '\n'.join(text for section, text in self.sections.items()
                            if section != 'CustomMessages')
        keys = set(re.findall(r"\{cm:(\w+)\}|CustomMessage\('(\w+)'\)", outside))
        referenced = {constant or pascal for constant, pascal in keys}
        self.assertTrue({'CreateDesktopIcon', 'Shortcuts', 'LaunchApplication',
                         'ExistingInstallation', 'OtherInstallMode',
                         'SaveInstallScopeFailed'} <= referenced)
        qualified_keys = []
        for line in self.sections['CustomMessages'].strip().splitlines():
            key, _, message = line.partition('=')
            self.assertTrue(message.strip(), line)
            qualified_keys.append(key)
        self.assertCountEqual(qualified_keys, [
            f'{language}.{key}' for language in ('english', 'german') for key in referenced
        ])

    def test_installer_display_text_uses_custom_messages(self):
        self.assertNotIn('Messages', self.sections)
        entries = self.sections['Tasks'] + self.sections['Run']
        labels = re.findall(r'\b(?:Description|GroupDescription|StatusMsg):[ \t]*([^;\n]+)', entries)
        self.assertCountEqual(labels, [
            '{cm:CreateDesktopIcon}', '{cm:Shortcuts}', '{cm:LaunchApplication}',
        ])

        # Pascal code can contain message keys and technical strings for the registry and JSON.
        code = re.sub(r"CustomMessage\('\w+'\)", '', self.sections['Code'])
        literals = set(re.findall(r"'((?:[^']|'')*)'", code))
        self.assertEqual(literals, {
            '',
            r'Software\Microsoft\Windows\CurrentVersion\Uninstall\{C370682C-27CD-4B9F-A625-BC0FB6EE7C72}_is1',
            'InstallLocation', 'machine', 'user', r'{app}\installation.json', '{"schema":1,"scope":"', '"}',
        })


class HandbookHelpTests(unittest.TestCase):
    def test_help_opens_the_manual_for_the_current_language(self):
        from document_search import external, i18n
        from document_search.ui.navigation import open_handbook

        docs = 'https://github.com/xHecktor/Document-Search-for-Synology/blob/main/docs'
        for language, folder in (('de', 'handbuch'), ('en', 'manual'),
                                 (None, 'manual'), ('pseudo', 'manual')):
            with self.subTest(language=language), \
                    patch.object(i18n, 'interface_language', return_value=language), \
                    patch.object(external, 'open_url') as browser:
                open_handbook()
                browser.assert_called_once_with(f'{docs}/{folder}/README.md')
