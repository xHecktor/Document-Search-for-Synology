"""Temporary for task 50: the state before the task, measured with the corrected script on the same runner."""
import io
import os
from pathlib import Path
import subprocess
import sys
import tarfile
import tempfile
import unittest
from urllib.request import urlopen

ROOT = Path(__file__).resolve().parents[1]
BEFORE = 'https://github.com/xHecktor/Document-Search-for-Synology/archive/46a790f.tar.gz'


class Before(unittest.TestCase):
    def test_measure(self):
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
            with urlopen(BEFORE, timeout=60) as answer, tarfile.open(fileobj=io.BytesIO(answer.read())) as archive:
                archive.extractall(folder, filter='data')
            root = next(Path(folder).iterdir())
            script = (ROOT / 'scripts/measure_ui.py').read_text(encoding='utf-8')
            script = script.replace('prepare_pdf_audit_in_idle', 'prepare_pdf_audit')
            (root / 'scripts/measure_ui.py').write_text(script, encoding='utf-8')
            done = subprocess.run([sys.executable, 'scripts/measure_ui.py', '--repeat', '5'], cwd=root, timeout=500,
                                  env=dict(os.environ, PYTHONPATH=str(root), PYTHONIOENCODING='utf-8'),
                                  capture_output=True, text=True, encoding='utf-8', errors='replace')
        print(flush=True)
        for line in done.stdout.splitlines():
            print(f'MEASURE before {line}', flush=True)
        self.assertEqual(done.returncode, 0, done.stderr[-1500:])


if __name__ == '__main__':
    unittest.main()
