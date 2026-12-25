"""Rules at the edges of reading a file: previews, thumbnails, tables, sign-in entries and answers of the NAS."""
import io
import json
import os
from pathlib import Path
import re
import tempfile
import threading
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch
import zipfile

from PySide6.QtCore import QBuffer, QIODevice
from PySide6.QtGui import QColor, QImage

from document_search.api.client import DsmClient
from document_search.auth.credential_metadata import describe
from document_search.auth.credentials import legacy_namespace, namespace
from document_search.auth.session import Session
from document_search.drive.metadata import ONLINE_ATTRIBUTES
from document_search.errors import (ApiError, ConfigurationError, ProtocolError, SessionExpired, TransportError,
                                    UserCancelled)
from document_search.preview import reader
from document_search.preview.reader import read_document_bytes, read_preview, text_prefix_preview
from document_search.preview.tabular import parse_table
from document_search.search.models import SearchHit
from document_search.thumbnails.source import load_thumbnail

ONLINE = 'Online file: request the full preview explicitly.'
NOW_ONLINE = 'The file is now only available online. Request the preview explicitly.'
CHANGED = 'The file was changed. Request the preview again.'
CHANGED_LATER = 'The file was changed while it was provided. Select it again.'
UNREADABLE = 'The file cannot be read, is encrypted or contains no supported document.'

STAT = os.stat


def message(call, *arguments, **values):
    try:
        call(*arguments, **values)
    except ConfigurationError as error:
        return str(error)
    return None


class CancelAfter:
    """An event that is set from the given question on."""

    def __init__(self, questions):
        self.left = questions

    def is_set(self):
        self.left -= 1
        return self.left < 0


class FolderTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.folder = Path(directory.name)
        self.event = threading.Event()

    def file(self, name, content=b'example'):
        path = self.folder / name
        path.write_bytes(content)
        return path


class ReadBytesTests(FolderTests):
    def info(self, path, **changes):
        info = STAT(path)
        fields = ('st_size', 'st_mtime_ns', 'st_dev', 'st_ino', 'st_mode')
        return SimpleNamespace(**{**{field: getattr(info, field) for field in fields}, **changes})

    def test_state_of_the_file_before_while_and_after_reading(self):
        path = self.file('example.pdf')
        same, online, other = self.info(path), dict(st_file_attributes=ONLINE_ATTRIBUTES), dict(st_mtime_ns=1)
        real = os.fstat
        for before, answers, expected in (
            (online, (), ONLINE),
            ({}, (online,), NOW_ONLINE),
            ({}, (other,), CHANGED),
            ({}, ({}, other), CHANGED_LATER),
            ({}, ({}, {}), None),
        ):
            with self.subTest(expected):
                rest = [self.info(path, **answer) for answer in answers]
                with patch.object(reader.os, 'stat', lambda _: self.info(path, **before)), \
                        patch.object(reader.os, 'fstat', lambda number: rest.pop(0) if rest else real(number)):
                    self.assertEqual(message(read_document_bytes, path, self.event), expected)
                self.assertEqual(rest, [])
        self.assertEqual(self.info(path), same)

    def test_size_limits(self):
        path = self.file('example.pdf', b'x' * 10)
        self.assertEqual(read_document_bytes(path, self.event, max_bytes=10), b'x' * 10)
        self.assertEqual(message(read_document_bytes, path, self.event, max_bytes=9),
                         'The file exceeds the technical preview limit of 500 MB.')
        # The file grows while it is read.
        small = self.info(path, st_size=5)
        with patch.object(reader.os, 'stat', lambda _: small), patch.object(reader.os, 'fstat', lambda _: small):
            self.assertEqual(message(read_document_bytes, path, self.event, max_bytes=9),
                             'The file is too large for the preview.')

    def test_missing_forbidden_and_failing_files(self):
        path = self.folder / 'missing.pdf'
        self.assertEqual(message(read_document_bytes, path, self.event),
                         'The file was not found. Check the Synology Drive synchronization.')
        with self.assertRaises(FileNotFoundError):
            read_document_bytes(path, self.event, allow_missing=True)
        for error, expected in ((PermissionError, 'No permission to read the file. Check Windows and Synology Drive access.'),
                                (OSError, 'The file could not be provided. Check that Synology Drive is running, '
                                          'the NAS is reachable and synchronization works.')):
            with patch.object(reader.os, 'stat', side_effect=error):
                self.assertEqual(message(read_document_bytes, path, self.event), expected)
        self.assertEqual(message(read_document_bytes, self.folder / 'missing.mp4', self.event),
                         'No preview is available for this file type. The file can be opened externally.')

    def test_every_step_can_be_cancelled(self):
        path = self.file('example.pdf')
        for questions in range(5):
            with self.subTest(questions), self.assertRaises(UserCancelled):
                read_document_bytes(path, CancelAfter(questions))
        self.assertEqual(read_document_bytes(path, CancelAfter(5)), b'example')

    def test_a_permission_replaces_the_check_for_online_files_and_is_checked_again(self):
        path = self.file('example.pdf')
        online = self.info(path, st_file_attributes=ONLINE_ATTRIBUTES)
        permission = Mock()
        permission.consume.return_value = online
        with patch.object(reader.os, 'fstat', lambda _: online):
            self.assertEqual(read_document_bytes(path, self.event, online_permission=permission), b'example')
        permission.consume.assert_called_once_with(path)
        permission.request.check.assert_called_once_with(path)

    def test_start_of_a_file_stops_early_for_unknown_binary_content(self):
        block = reader.TEXT_PROBE_BYTES
        for name, content, length in (
            ('example.dat', b'\0' * (block + 5), block), ('example.txt', b'\0' * (block + 5), block + 5),
            ('example.dat', b'a' * (block + 5), block + 5), ('example.dat', b'a' * (reader.MAX_TEXT + 5), reader.MAX_TEXT),
        ):
            with self.subTest(name=name, length=length):
                data, total = read_document_bytes(self.file(name, content), self.event, prefix=True)
                self.assertEqual((len(data), total), (length, len(content)))


class ReadPreviewTests(FolderTests):
    def office(self, name, member, content, **values):
        output = io.BytesIO()
        with zipfile.ZipFile(output, 'w') as archive:
            archive.writestr(member, content)
        with patch.object(reader, 'find_office', lambda _: ''):
            return read_preview(self.file(name, output.getvalue()), self.event, **values)

    def test_document_text_without_office(self):
        for name, member in (('example.docx', 'word/document.xml'), ('example.odt', 'content.xml')):
            text = '<a xmlns:w="x"><w:p><b>First</b> line</w:p><w:h>Second</w:h><w:x>other</w:x></a>'
            preview = self.office(name, member, text)
            self.assertEqual((preview.kind, preview.content), ('text', '\n\n'.join(('First line', 'Second'))))
            self.assertEqual(preview.notice,
                             'Text preview · Install LibreOffice in the settings for the full Office layout.')
            early = []
            self.office(name, member, text, text_ready=early.append)
            self.assertEqual([(item.content, item.awaiting_pages) for item in early], [('\n\n'.join(('First line', 'Second')), True)])

    def test_documents_that_are_not_shown(self):
        unsafe = 'The document text cannot be shown safely.'
        for name, member, content, expected in (
            ('example.docx', 'word/document.xml', '<!DOCTYPE a><a/>', unsafe),
            ('example.docx', 'word/document.xml', '<a><!-- <!entity --></a>', unsafe),
            ('example.docx', 'word/document.xml', 'x' * (reader.MAX_TEXT + 1), 'The document text is too large or encrypted.'),
            ('example.docx', 'word/document.xml', '<a>', UNREADABLE),
            ('example.docx', 'other.xml', '<a/>', UNREADABLE),
            ('example.xlsx', 'xl/sharedStrings.xml', '<a/>',
             'For the Office layout preview, install LibreOffice under Settings → Program and updates.'),
        ):
            with self.subTest(expected=expected, content=content[:20]):
                self.assertEqual(message(self.office, name, member, content), expected)
        self.assertEqual(message(read_preview, self.file('example.pdf'), self.event),
                         'The file contains no valid PDF document.')

    def test_other_kinds(self):
        self.assertEqual(read_preview(self.file('example.pdf', b'%PDF-1'), self.event).content, b'%PDF-1')
        with patch.object(reader, 'find_office', lambda _: 'office'), \
                patch.object(reader, 'convert_pdf', lambda *values: values[1:3]):
            self.assertEqual(read_preview(self.file('example.xlsx'), self.event).content, ('.xlsx', 'office'))
        preview = read_preview(self.file('example.txt', b'text'), self.event, original_size=4_000_000)
        self.assertEqual((preview.kind, preview.content), ('text', 'text'))
        self.assertTrue(preview.notice.startswith('Start of the file'))
        for questions in (0, 6):
            with self.assertRaises(UserCancelled):
                read_preview(self.file('example.pdf', b'%PDF-1'), CancelAfter(questions))

    def test_start_of_a_text(self):
        binary = 'The file contains binary data and cannot be shown as text.'
        for data, total, name, expected in (
            ('text'.encode('utf-16'), 10, 'example.txt', 'text'), (b'\xe4', 1, 'example.txt', 'ä'),
            (b'a\xc3', 5, 'example.txt', 'a'), (b'a\0', 2, 'example.dat', None), (b'\x81\x81', 2, 'example.txt', None),
            (b'a' * reader.TEXT_PROBE_BYTES + b'\xe4', reader.TEXT_PROBE_BYTES + 1, 'example.txt',
             'a' * reader.TEXT_PROBE_BYTES + 'ä'),
        ):
            with self.subTest(name=name, data=data[:5]):
                preview = text_prefix_preview(data, total, name)
                self.assertEqual(preview.content, 'No preview for this file type' if expected is None else expected)
        for data in (b'a\0', 'a\0'.encode('utf-16')):
            self.assertEqual(message(text_prefix_preview, data, len(data), 'example.txt'), binary)
        self.assertEqual(text_prefix_preview(b'1;2\n3;4\n', 8, 'example.tsv').content.rows, (('1;2',), ('3;4',)))


def lines(*rows):
    return ''.join(row + '\n' for row in rows).encode()


class TableTests(unittest.TestCase):
    def test_headings_and_columns(self):
        for content, headers, rows, generated in (
            (b'', (), (), ()),
            (lines('name;count', 'first;1', 'second;2,5'), ('name', 'count'), 2, ()),
            (lines('name', '1'), ('name',), 1, ()),
            (b'1;2\n3;4\n', ('Column 1', 'Column 2'), 2, (0, 1)),
            (lines('name;count', *['first;1'] * 30, 'last;2;more'), ('name', 'count', 'Column 3'), 31, (2,)),
            (lines('name;count', '', 'first;1', '', 'second;2'), ('name', 'count'), 2, ()),
            # An empty first line hides the headings.
            (lines('', 'name;count', 'first;1', 'second;2'), ('Column 1', 'Column 2'), 3, (0, 1)),
            (b'\xe4;1\n\xf6;2\n', ('Column 1', 'Column 2'), 2, (0, 1)),
        ):
            with self.subTest(content):
                table = parse_table(content)
                self.assertEqual((table.headers, table.generated_columns), (headers, frozenset(generated)))
                self.assertEqual((len(table.rows), table.total), (rows or 0, rows or 0))
        self.assertEqual(parse_table(b'1;2\t3\n4;5\t6\n', delimiter='\t').rows, (('1;2', '3'), ('4;5', '6')))
        many = parse_table(b'1;2\n' * 10_005)
        self.assertEqual((len(many.rows), many.total, re.sub(r'(?<=\d)\D(?=\d)', '', many.notice)),
                         (10_000, 10_005, 'First 10000 of 10005 rows'))


def png():
    image = QImage(8, 8, QImage.Format.Format_RGB32)
    image.fill(QColor('red'))
    buffer = QBuffer()
    buffer.open(QIODevice.OpenModeFlag.WriteOnly)
    image.save(buffer, 'PNG')
    return bytes(buffer.data())


def hit(source='universal', **values):
    values = dict(dict(extension='jpg', doc_id='example', source=source), **values)
    return SearchHit('example.jpg', '/example/example.jpg', '/volume1/example/example.jpg', False, **values)


class ThumbnailSourceTests(unittest.TestCase):
    def setUp(self):
        self.event = threading.Event()
        self.client = Mock(session='old')
        self.client.thumbnail.return_value = png()
        self.vault = Mock()
        self.vault.session.return_value = 'old'
        self.sessions = Mock()
        self.sessions.recover.return_value = 'new'
        self.service = SimpleNamespace(vault=lambda: self.vault, client=lambda session: self.client,
                                       sessions=lambda: self.sessions)

    def load(self, item=None, event=None):
        return load_thumbnail(self.service, item or hit(), None, 'large', event or self.event)

    def test_photos_answer_first_and_other_sources_after_a_failure(self):
        for answer, asked in ((png(), 0), (b'', 1), (b'other', 1), (OSError(), 1), (ApiError(105), 1)):
            with self.subTest(answer):
                self.client.thumbnail.reset_mock()
                self.service.photos_thumbnail = Mock(side_effect=[answer])
                self.assertFalse(self.load().isNull())
                self.assertEqual(self.client.thumbnail.call_count, asked)
        self.service.photos_thumbnail = Mock(side_effect=UserCancelled)
        with self.assertRaises(UserCancelled):
            self.load()
        self.service.photos_thumbnail = Mock(return_value=b'')
        self.assertIsNone(self.load(hit('photos')))

    def test_nothing_to_show(self):
        self.assertIsNone(self.load(SearchHit('example', '/example', '/volume1/example', True)))
        self.assertIsNone(self.load(hit(readable=False)))
        self.assertEqual(message(self.load, hit('drive')), 'Invalid Drive file ID.')
        with self.assertRaises(UserCancelled):
            self.load(event=CancelAfter(0))
        with self.assertRaises(UserCancelled):
            self.load(event=CancelAfter(1))

    def test_the_session_is_renewed_once(self):
        self.client.thumbnail.side_effect = [SessionExpired(), png()]
        self.assertFalse(self.load().isNull())
        self.sessions.recover.assert_called_once_with('old', self.event)
        self.assertEqual(self.client.session, 'new')
        self.vault.invalidate_session.assert_not_called()
        self.client.thumbnail.side_effect = [SessionExpired(), SessionExpired()]
        with self.assertRaises(SessionExpired):
            self.load()
        self.vault.invalidate_session.assert_called_once_with('new')
        self.vault.session.return_value = None
        with self.assertRaises(SessionExpired):
            self.load()

    def test_only_a_missing_image_is_silent(self):
        for status, silent in ((404, True), (500, False)):
            error = TransportError('example')
            error.status = status
            self.client.thumbnail.side_effect = error
            with self.subTest(status):
                if silent:
                    self.assertIsNone(self.load())
                else:
                    with self.assertRaises(TransportError):
                        self.load()


class SignInEntryTests(unittest.TestCase):
    NAS, USER = 'https://nas.example:5001', 'example'

    def shown(self, target, user='', comment='', current=None):
        entry = describe(target, 1, user, comment, current=current)
        return entry.kind, entry.nas, entry.user, entry.created, entry.legacy, entry.mapped

    def comment(self, **changes):
        return json.dumps({**dict(schema=1, nas=self.NAS, user=self.USER, created='2025-05-04T12:00:00+00:00'), **changes})

    def test_kinds(self):
        for target, kind in (('SynologyDocumentSearch/GitHub/example', 'github_token'),
                             ('SynologyDocumentSearch/InstallerTest/example', 'installer_test'),
                             ('SynologyDocumentSearch/example/session', 'session'),
                             ('SynologyDocumentSearch/example/other', 'app_entry'),
                             ('SynologyDocumentSearch/a/b/session', 'app_entry')):
            self.assertEqual(self.shown(target), (kind, '', '', '', False, False))

    def test_owner_from_the_comment(self):
        created = '2025-05-04T12:00:00+00:00'
        for space in (namespace, legacy_namespace):
            target = space(self.NAS, self.USER) + '/device'
            self.assertEqual(self.shown(target, comment=self.comment()), ('device', self.NAS, self.USER, created, False, True))
            self.assertEqual(self.shown(target, comment=self.comment(created=''))[3:], ('', False, True))
            for change in (dict(schema=2), dict(nas='http://nas.example'), dict(nas='https://other.example'), dict(user=''),
                           dict(user=1), dict(created='2025-05-04'), dict(created='x'), dict(created=1), dict(other=1),
                           dict(nas='https://a@nas.example'), dict(nas='x' * 2049), dict(user='x' * 5000)):
                with self.subTest(change):
                    self.assertEqual(self.shown(target, comment=self.comment(**change)),
                                     ('device', '', '', '', False, False))
            for comment in (None, '[]', '{'):
                self.assertFalse(self.shown(target, comment=comment)[-1])

    def test_owner_from_the_current_account(self):
        target = namespace(self.NAS, self.USER) + '/password'
        current = SimpleNamespace(dsm_url=self.NAS, username=self.USER)
        self.assertEqual(self.shown(target, current=current), ('password', self.NAS, self.USER, '', False, True))
        for other in (SimpleNamespace(dsm_url='', username=self.USER), SimpleNamespace(dsm_url=self.NAS, username='')):
            self.assertFalse(self.shown(target, current=other)[-1])

    def test_entries_of_the_first_version(self):
        name = 'synology-document-search-labor'
        for target, user, expected in (
            (name, self.NAS + '|example|geraet', ('legacy_device', self.NAS, 'example')),
            (self.NAS + '|example|passwort@' + name, '', ('legacy_password', self.NAS, 'example')),
            (name + '/' + self.NAS + '|example|x|y', '', ('legacy_login', self.NAS, 'example')),
            (name, 'http://nas.example|example|x', ('legacy_login', '', '')),
            (name, self.NAS + '|example', ('legacy_login', '', '')),
        ):
            with self.subTest(target=target, user=user):
                self.assertEqual(self.shown(target, user), (*expected, '', True, False))


class ClientAnswerTests(unittest.TestCase):
    def client(self, *answers, **values):
        transport = Mock()
        transport.post.side_effect = answers
        client = DsmClient(transport, **values)
        client.session = Session('example', None, server_managed=True)
        return client

    def test_search_rejects_wrong_input_without_a_request(self):
        client = self.client()
        for values in (dict(directories_first=1), dict(sort_field='name'), dict(sort_direction='other'), dict(offset=-1),
                       dict(size=0), dict(size=101), dict(offset=True), dict(mode='other')):
            with self.subTest(values), self.assertRaises(ValueError):
                client.search('invoice', **values)
        client.transport.post.assert_not_called()

    def test_search_rejects_wrong_answers(self):
        good = dict(hits=[], total=0)
        for change, expected in (
            (dict(hits={}), 'DSM did not return a valid result list or total.'),
            (dict(total=-1), 'DSM did not return a valid result list or total.'),
            (dict(hits=[{}] * 21), 'DSM did not return a valid result list or total.'),
            (dict(has_error=1), 'DSM returned invalid information about partial results.'),
            (dict(unavail={}), 'DSM returned invalid information about partial results.'),
        ):
            with self.subTest(change), self.assertRaises(ProtocolError) as caught:
                self.client(dict(success=True, data={**good, **change})).search('invoice')
            self.assertEqual(str(caught.exception), expected)

    def test_search_counts_its_requests_and_accepts_a_given_number(self):
        answer = dict(success=True, data=dict(hits=[], total=0))
        client = self.client(answer, answer)
        first = client.query_serial
        client.search('invoice')
        client.search('invoice', query_serial=7, query_id='given', orig_keyword='other', mode='name')
        sent = [call.args[0] for call in client.transport.post.call_args_list]
        self.assertEqual([row['query_serial'] for row in sent], [str(first + 1), '7'])
        self.assertEqual((sent[1]['query_id'], sent[1]['orig_keyword']), ('"given"', '"other"'))
        self.assertEqual(['highlight' in row for row in sent], [True, False])
        self.assertEqual(client.query_serial, first + 2)

    def test_folders(self):
        information = dict(success=True, data={'SYNO.FileStation.List': dict(path='entry.cgi', minVersion=1, maxVersion=2)})
        for path, offset in ((1, 0), ('x', 0), ('/' + 'x' * 4096, 0), ('/a\\b', 0), ('/a\0', 0), ('/a/../b', 0), ('/a/', 0),
                             ('/a', -1), ('/a', 100001), ('/a', True)):
            with self.subTest(path=path, offset=offset), self.assertRaises(ProtocolError):
                self.client().folders(path, offset)
        rows = [dict(isdir=True, name=name, path='/a/' + name) for name in ('one', '..', 'b/c', '')]
        rows += [1, dict(isdir=1, name='two', path='/a/two'), dict(isdir=True, name='two', path='/b/two'),
                 dict(isdir=True, name=2, path='/a/2')]
        answer = self.client(information, dict(success=True, data=dict(files=rows, total=20))).folders('/a', 3)
        self.assertEqual(answer, dict(path='/a', next_offset=11, folders=(
            dict(path='/a/one', name='one', source='FileStation folder visible to this account'),)))
        for total, offset, following in ((11, 3, None), (12, 3, 11), (200000, 99999, None)):
            answer = self.client(information, dict(success=True, data=dict(files=rows, total=total))).folders('/a', offset)
            self.assertEqual(answer['next_offset'], following)
        for data in (dict(files={}, total=0), dict(files=[], total='0'), dict(files=[], total=-1), dict(files=[1] * 201, total=1)):
            with self.subTest(str(data)[:30]), self.assertRaises(ProtocolError):
                self.client(information, dict(success=True, data=data)).folders('/a')


if __name__ == '__main__':
    unittest.main()
