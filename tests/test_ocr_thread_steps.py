"""Order, options and messages of the OCR worker, with synthetic engines."""
from types import SimpleNamespace
from tempfile import TemporaryDirectory
from pathlib import Path
import unittest
from unittest.mock import Mock, patch

from document_search.config.settings import Config
from document_search.errors import ConfigurationError
from document_search.ocr.engine import OcrResult
from document_search.ui.pdf_audit_workers import OcrThread


class OcrThreadTests(unittest.TestCase):
    def setUp(self):
        self.engine = Mock()
        self.tools = SimpleNamespace(ready=True, message='Example tools', engine='tesseract', languages=('deu',))
        self.probe = self.enterContext(patch('document_search.ocr.discovery.probe', return_value=self.tools))
        self.enterContext(patch('document_search.ocr.engines.ENGINES', dict.fromkeys(('tesseract', 'paddleocr'), self.engine)))

    def run_worker(self, *paths, config=None, **values):
        """All signals in their order."""
        worker = self.worker = OcrThread(config or Config(), paths, False, **values)
        events = []
        worker.stage.connect(lambda message: events.append(('stage', self.text(message))))
        worker.ended.connect(lambda message: events.append(('ended', self.text(message))))
        worker.component_failed.connect(lambda key, message: events.append(('failed', key, str(message))))
        worker.progress.connect(lambda count, total, result: events.append(
            ('progress', count, total, result and (result.source, result.status, result.account_id))))
        worker.run()
        return events

    @staticmethod
    def text(message):
        return message if isinstance(message, str) else (message.key, message.values)

    def test_files_run_one_after_the_other_with_their_options(self):
        results = iter((OcrResult('a.pdf', 'out.pdf', 'created'), OcrResult('b.pdf', message='Example error'),
                        OcrResult('c.pdf', status='skipped')))

        def process(path, *_args, **options):
            options['authorize_write']('/folder of ' + path)
            options['before_publish']('target of ' + path, 'digest')
            return next(results)
        self.engine.process.side_effect = process
        queue, lock, check = Mock(), Mock(), Mock()
        queue.published_output.side_effect = lambda path: 'done.pdf' if path == 'done.pdf' else None
        events = self.run_worker('done.pdf', 'a.pdf', 'b.pdf', 'c.pdf', queue=queue, queue_lock=lock, roots=['/example'],
                                 skipped_before=2, account_id='main', check_write=check, unreadable_action='repair',
                                 dictionary_path='/words', mode='redo', replace_source=True,
                                 options={'a.pdf': {'origin': {'account_id': 'other'}, 'pages': [1], 'ask_password': True}})
        self.assertEqual(events, [
            ('progress', 1, 4, ('done.pdf', 'replaced', 'main')), ('stage', 'Example tools'), ('progress', 1, 4, None),
            ('stage', ('ocr_file', (2, 4, ''))), ('progress', 2, 4, ('a.pdf', 'created', 'other')),
            ('stage', ('ocr_file', (3, 4, ''))), ('failed', 'ocrmypdf', 'Example error'),
            ('progress', 3, 4, ('b.pdf', 'error', 'main')), ('stage', ('ocr_file', (4, 4, ''))),
            ('progress', 4, 4, ('c.pdf', 'skipped', 'main')), ('ended', ('ocr_done', (2, 3, 1)))])
        first, second, _ = [call.kwargs for call in self.engine.process.call_args_list]
        self.assertEqual((first['pages'], first['unreadable_action'], first['dictionary_path'], first['roots'], first['mode'],
                          first['replace_source'], first['write_origin'], first['request_password']),
                         ([1], 'repair', '/words', ('/example',), 'redo', True, {'account_id': 'other'},
                          self.worker.request_password))
        self.assertEqual(second['write_origin'], {'account_id': 'main'})
        self.assertNotIn('request_password', second)
        self.assertNotIn('origin', first)
        self.assertEqual([call.args for call in check.call_args_list],
                         [(path, '/folder of ' + path, self.worker.cancelled, {'account_id': account})
                          for path, account in (('a.pdf', 'other'), ('b.pdf', 'main'), ('c.pdf', 'main'))])
        self.assertEqual([call.args for call in queue.expect_output.call_args_list],
                         [(path, 'target of ' + path, 'digest') for path in ('a.pdf', 'b.pdf', 'c.pdf')])
        self.assertEqual([call.args[0] for call in queue.finish.call_args_list], ['done.pdf', 'a.pdf', 'b.pdf', 'c.pdf'])
        lock.unlock.assert_called_once_with()
        self.assertEqual(self.worker.options, {})

    def test_cancelled_file_stays_in_the_queue(self):
        queue = Mock()
        queue.published_output.return_value = None

        def cancel(*_args, **_values):
            self.worker.cancelled.set()
            return OcrResult('a.pdf', status='cancelled')
        self.engine.process.side_effect = cancel
        events = self.run_worker('a.pdf', queue=queue)
        queue.finish.assert_not_called()
        self.assertEqual(events[-1], ('ended', ('ocr_done_cancelling', (0, 1, 0))))
        events = self.run_worker('a.pdf', 'b.pdf', queue=queue)
        self.assertEqual(events[-1], ('ended', ('ocr_cancelled', ())))

    def test_configuration_error_names_the_running_program(self):
        self.engine.process.side_effect = ConfigurationError('Example error')
        events = self.run_worker('a.pdf')
        self.assertEqual(events[-2:], [('failed', 'ocrmypdf', 'Example error'), ('ended', 'Example error')])
        self.tools.engine = 'paddleocr'
        self.assertEqual(self.run_worker('a.pdf')[-2], ('failed', 'paddleocr', 'Example error'))
        self.probe.side_effect = ConfigurationError('No programs')
        self.assertEqual(self.run_worker('a.pdf'), [('ended', 'No programs')])

    def test_missing_program_fails_every_file(self):
        self.tools.ready = False
        events = self.run_worker('a.pdf', 'b.pdf')
        self.assertEqual(events, [('failed', 'tesseract', 'Example tools'), ('progress', 1, 2, ('a.pdf', 'error', '')),
                                  ('progress', 2, 2, ('b.pdf', 'error', '')), ('ended', 'Example tools')])

    def test_automatic_mode_checks_the_file_again(self):
        folder = Path(self.enterContext(TemporaryDirectory()))
        path = folder / 'a.pdf'
        path.write_bytes(b'example')
        info = SimpleNamespace(status='text', pages=4, scant_scan=())
        self.engine.process.return_value = OcrResult(str(path), 'out.pdf', 'created')
        with patch('document_search.pdf_audit.engine.isolated_analysis', return_value=info) as analysis:
            self.assertEqual(self.run_worker(str(path), mode='auto'),
                             [('progress', 1, 1, (str(path), 'skipped', '')), ('ended', ('ocr_done', (0, 1, 0)))])
            self.probe.assert_not_called()
            for option in ({'flatten_forms': True}, {'mismatch_pages': (1,)}):
                self.run_worker(str(path), mode='auto', options={str(path): dict(option)})
            info.scant_scan = (1,)
            self.run_worker(str(path), mode='auto')
            self.assertEqual((self.engine.process.call_count, analysis.call_count), (3, 4))
            self.run_worker(str(folder / 'missing.pdf'), mode='auto')
            self.run_worker(str(path), mode='auto', config=Config(ocr_max_mb=0))
            self.assertEqual((self.engine.process.call_count, analysis.call_count), (5, 4))


if __name__ == '__main__':
    unittest.main()
