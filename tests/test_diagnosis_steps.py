"""What "Share diagnosis" knows about this device, and the button that rebuilds the Photos cache."""
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from PySide6.QtCore import Signal
from PySide6.QtWidgets import QApplication, QDialog, QVBoxLayout, QWidget

from document_search.config.settings import Config
from document_search.ui.kit import Button
from document_search.ui.settings_diagnosis import attach, share_context


class Dialog(QDialog):
    logs_requested = Signal()


class ShareContextTests(unittest.TestCase):
    def context(self, **owner):
        with patch('getpass.getuser', return_value='login'), \
                patch.dict('os.environ', {'USERNAME': 'windows', 'USER': 'linux'}):
            return share_context(SimpleNamespace(**owner))

    def test_users_and_hosts_of_all_accounts(self):
        accounts = (SimpleNamespace(dsm_url='https://two.example:5001'), SimpleNamespace(dsm_url=None))
        config = SimpleNamespace(username='example', dsm_url='https://one.example', accounts=accounts)
        context = self.context(config=config)
        self.assertEqual(context['users'], ['example', 'windows', 'linux', 'login'])
        self.assertEqual(context['hosts'], ['one.example', 'two.example', ''])
        self.assertEqual(context['words'], [])

    def test_broken_address_and_unknown_login(self):
        config = SimpleNamespace(username='example', dsm_url='https://[broken', accounts=())
        with patch('getpass.getuser', side_effect=OSError), patch.dict('os.environ', {}, clear=True):
            context = share_context(None, config)
        self.assertEqual(context, dict(users=['example', '', ''], hosts=[], words=[]))

    def test_words_of_the_field_and_the_history(self):
        entries = [{'legacy_text': 'first', 'created_at': 'date', 'nas_query': {
            'mode': 'all', 'text': 'second', 'rules': [{'value': 'third', 'kind': 'text'}, ('fourth', 5)]}}, 'no entry']
        field = SimpleNamespace(text=lambda: 'typed')
        context = self.context(search_input=field, search_history=SimpleNamespace(entries=lambda: entries))
        self.assertEqual(context['words'], ['typed', 'first', 'second', 'third', 'fourth'])

    def test_limits(self):
        deep = 'deep'
        for _ in range(8):
            deep = [deep]
        entries = [{'legacy_text': deep, 'nas_query': [str(number) for number in range(60)]}]
        entries += [{'legacy_text': 'word'}] * 250
        context = self.context(search_history=SimpleNamespace(entries=lambda: entries))
        self.assertEqual(context['words'], [str(number) for number in range(50)] + ['word'] * 199)

    def test_unreadable_history(self):
        def entries():
            raise OSError
        self.assertEqual(self.context(search_history=SimpleNamespace(entries=entries))['words'], [])


class PhotosCacheTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_reset_uses_the_active_account_and_shows_the_result(self):
        owner = QWidget()
        self.addCleanup(owner.deleteLater)
        service = SimpleNamespace(clear_photo_indexes=object())
        config = Config(username='example', dsm_url='https://nas.example')
        owner._runtime = SimpleNamespace(config=config, dictionary=None,
                                         service_for_account=lambda account: service if account == config.account_id else None)
        dialog = Dialog(owner)
        dialog.config = config
        page = QWidget()
        QVBoxLayout(page)
        with patch('document_search.ui.deferred.submit') as submit:
            attach(dialog, page)
        button = next(item for item in page.findChildren(Button) if item.text() == 'Rebuild Photos cache')
        self.assertTrue(button.isEnabled())
        for index, text in ((3, 'Cache cleared. It is rebuilt when needed.'),
                            (4, 'The Photos cache could not be cleared.')):
            button.click()
            self.assertFalse(button.isEnabled())
            self.assertEqual(submit.call_args.args[:3], (dialog, 'photos_cache_reset', service.clear_photo_indexes))
            submit.call_args.args[index](None)
            self.assertTrue(button.isEnabled())
            self.assertIn(text, [getattr(child, 'text', str)() for child in page.findChildren(QWidget)])


if __name__ == '__main__':
    unittest.main()
