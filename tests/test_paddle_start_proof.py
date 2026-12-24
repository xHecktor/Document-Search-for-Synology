"""A passed PaddleOCR self-test holds for later starts; it writes its own receipt."""
from dataclasses import replace
import json
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from document_search.config.settings import Config
from document_search.tool_proofs import ProofStore
from document_search.ui.tool_updates import ToolUpdates
from tests import test_paddle_runtime_278 as runtime


class PaddleStartProofTests(runtime.RuntimeTests):
    # Only the fixture is shared; the inherited cases run in their own module.
    locals().update({name: None for name in dir(runtime.RuntimeTests) if name.startswith('test_')})

    def setUp(self):
        super().setUp()
        self.provider.execute(self.plan(), self.event)
        self.selftest.reset_mock()
        self.proofs = ProofStore(self.base / 'proofs.json')

    def start(self):
        """One start of the app: probe, then the function check only if needed."""
        manager = SimpleNamespace(
            proofs=self.proofs, window=SimpleNamespace(config=self.provider.config),
            catalog=SimpleNamespace(provider=lambda key, config=None: self.provider),
            function_result=ToolUpdates.function_result)
        info = self.provider.probe(self.event, updates=False)
        return ToolUpdates.ensure_function(manager, 'paddleocr', info, self.event, lambda text: None)

    def test_new_app_version_tests_once_and_then_never_again(self):
        self.assertTrue(self.start().functional)
        self.selftest.assert_not_called()
        with patch('document_search.tool_proofs.__version__', '999.0'):
            for _ in range(3):
                info = self.start()
                self.assertTrue(info.functional)
                self.assertEqual(info.state, 'present')
        self.selftest.assert_called_once()

    def test_configured_runtime_folder_tests_once_too(self):
        self.provider.config = replace(Config(), paddle_runtime=str(self.provider.active_root()))
        self.start()
        with patch('document_search.tool_proofs.__version__', '999.0'):
            self.start()
            self.assertTrue(self.start().functional)
        self.selftest.assert_called_once()

    def test_changed_model_during_the_check_is_still_refused(self):
        self.start()
        model = next((self.provider.active_root() / 'models').rglob('*.json'))

        def change(root, event):
            stat = model.stat()
            import os
            os.utime(model, ns=(stat.st_atime_ns, stat.st_mtime_ns + 5_000_000_000))
        self.selftest.side_effect = change
        with patch('document_search.tool_proofs.__version__', '999.0'):
            self.assertFalse(self.start().functional)

    def test_receipt_without_a_passed_test_is_tested_again(self):
        self.start()
        receipt = self.provider.active_root() / 'installed.json'
        data = json.loads(receipt.read_text(encoding='utf-8'))
        runtime.write_json(receipt, dict(data, selftest=False))
        self.assertTrue(self.start().functional)
        self.selftest.assert_called_once()
