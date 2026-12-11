"""Real worker/stream concurrency with synthetic content and no NAS traffic."""
from contextlib import contextmanager
from dataclasses import replace
import io
from pathlib import Path
import tempfile
import threading
import time
import unittest

from document_search.api.transport import HttpsTransport
from document_search.downloads import DownloadStore, copy_to_downloads
from document_search.errors import ConfigurationError, ProtocolError, SessionExpired, TransportError, UserCancelled
from document_search.transfer_progress import observe, report
from document_search.transfers import TransferManager


class TransferTests(unittest.TestCase):
    def setUp(self):
        self.manager = TransferManager(maximum=8)
        self.release = threading.Event()

    def tearDown(self):
        self.release.set()
        self.manager.close()
        self.wait(lambda: not self.manager.busy)

    def wait(self, predicate):
        deadline = time.monotonic() + 5
        while not predicate() and time.monotonic() < deadline:
            time.sleep(.005)
        self.assertTrue(predicate())

    def entry(self, index, operation):
        return ((index,), f'Datei-{index}.bin', 'drive', operation)

    def test_forget_only_completed_history_preserves_result_and_running_worker(self):
        with tempfile.TemporaryDirectory() as folder:
            saved = Path(folder) / 'geschuetzt.bin'
            def finish(event):
                saved.write_bytes(b'fertig')
                return saved

            ids = self.manager.add([self.entry(1, finish)], group=11)
            self.wait(lambda: not self.manager.busy)
            self.assertEqual(self.manager.snapshots()[0].state, 'completed')
            self.assertEqual(self.manager.forget(ids), ids)
            self.assertEqual(self.manager.snapshots(), ())
            self.assertEqual(saved.read_bytes(), b'fertig')

            started = threading.Event()
            def blocked(event):
                started.set()
                self.release.wait(3)
                return saved

            current = self.manager.add([self.entry(2, blocked)], group=12)
            self.wait(started.is_set)
            self.assertEqual(self.manager.forget(current), ())
            self.assertEqual(len(self.manager.snapshots()), 1)
            self.release.set()
            self.wait(lambda: not self.manager.busy)
            self.assertEqual(self.manager.forget(current), current)
            self.assertEqual(saved.read_bytes(), b'fertig')

    def test_five_files_two_workers_fifo_unknown_and_limit_failure(self):
        started, lock = [], threading.Lock()
        simultaneous, maximum = 0, 0
        def operation(index):
            def run(event):
                nonlocal simultaneous, maximum
                with lock:
                    started.append(index)
                    simultaneous += 1
                    maximum = max(maximum, simultaneous)
                try:
                    self.release.wait(3)
                    if index == 4:
                        raise ConfigurationError('Die Datei überschreitet das Download-Limit.')
                    # Several MiB observed without retaining a huge payload in memory.
                    report('downloading', 3 * 1024**2, None if index == 2 else 4 * 1024**2)
                    if index == 2:
                        self.assertIsNone(self.manager.snapshots()[index].percent)
                    return Path(f'Datei-{index}.bin')
                finally:
                    with lock:
                        simultaneous -= 1
            return run
        self.manager.add([self.entry(i, operation(i)) for i in range(5)], group=1)
        self.wait(lambda: len(started) == 2)
        self.assertEqual([r.state for r in self.manager.snapshots()][2:], ['waiting']*3)
        self.release.set()
        self.wait(lambda: not self.manager.busy)
        self.assertEqual(maximum, 2)
        self.assertEqual(sorted(started[:2]), [0, 1])
        self.assertEqual(sorted(started[2:]), [2, 3, 4])
        self.assertEqual([r.state for r in self.manager.snapshots()], ['completed']*4+['failed'])
        self.assertIn('Limit', self.manager.snapshots()[-1].error)

    def test_targeted_cancel_waiting_and_whole_group_preserve_completed(self):
        def blocked(event):
            while not self.release.wait(.01):
                if event.is_set():
                    raise UserCancelled()
            return Path('Fertig.bin')
        ids = self.manager.add([self.entry(i, blocked) for i in range(5)], group=7)
        self.wait(lambda: sum(r.state == 'checking' for r in self.manager.snapshots()) == 2)
        self.manager.cancel(ids[0])
        self.wait(lambda: self.manager.snapshots()[0].state == 'cancelled')
        self.wait(lambda: self.manager.snapshots()[2].state == 'checking')
        self.assertEqual(self.manager.snapshots()[1].state, 'checking')
        self.manager.cancel(waiting_only=True)
        self.assertEqual([r.state for r in self.manager.snapshots()][3:], ['cancelled']*2)
        self.release.set()
        self.wait(lambda: not self.manager.busy)
        self.manager.cancel(group=7)
        self.assertEqual([r.state for r in self.manager.snapshots()][1:3], ['completed']*2)

    def test_deduplication_and_bounded_waiting_and_history(self):
        def blocked(event):
            self.release.wait(3)
            return Path('Fertig.bin')
        first = self.manager.add([self.entry(1, blocked)]*2, group=1)
        self.assertEqual(len(first), 1)
        self.assertEqual(self.manager.add([self.entry(1, blocked)], group=2), first)
        with self.assertRaises(ConfigurationError):
            self.manager.add([self.entry(i, blocked) for i in range(2, 10)], group=2)
        self.assertEqual(len(self.manager.snapshots()), 1)
        self.release.set()
        self.wait(lambda: not self.manager.busy)
        for i in range(self.manager.maximum - 1):
            self.manager.add([self.entry(i+10, lambda _: Path('Fertig.bin'))], group=3)
            self.wait(lambda: not self.manager.busy)
        original = self.manager.snapshots()
        self.assertEqual(len(original), self.manager.maximum)
        new = self.manager.add([self.entry(100, lambda _: Path('Fertig.bin'))], group=3)
        self.wait(lambda: not self.manager.busy)
        remaining = self.manager.snapshots()
        self.assertEqual(remaining[:-1], original[1:])
        self.assertEqual(remaining[-1].identifier, new[0])

    def test_expired_session_stops_waiting_work_without_retry(self):
        calls = []
        def expired(event):
            self.release.wait(3)
            raise SessionExpired()
        def other(event):
            calls.append(1)
            event.wait(1)
            if event.is_set():
                raise UserCancelled()
            return Path('Fertig.bin')
        self.manager.add([self.entry(0, expired)]+[self.entry(i, other) for i in range(1, 6)], group=1)
        self.release.set()
        self.wait(lambda: not self.manager.busy)
        self.assertLessEqual(len(calls), 1)
        self.assertEqual(self.manager.snapshots()[0].state, 'failed')
        self.assertTrue(all(r.state == 'cancelled' for r in self.manager.snapshots()[2:]))

    def test_progress_rate_and_eta_are_phase_local(self):
        def run(event):
            report('downloading', 0, 1024)
            time.sleep(.03)
            report('downloading', 512, 1024)
            row = self.manager.snapshots()[0]
            self.assertEqual(row.percent, 50)
            self.assertGreater(row.speed, 0)
            self.assertGreater(row.remaining_seconds, 0)
            report('copying', 0, 1024)
            row = self.manager.snapshots()[0]
            self.assertEqual(row.transferred, 0)
            self.assertEqual(row.network_bytes, 512)
            return Path('Fertig.bin')
        self.manager.add([self.entry(0, run)], group=1)
        self.wait(lambda: not self.manager.busy)
        self.assertEqual(self.manager.snapshots()[0].state, 'completed')


class TransferStorageTests(unittest.TestCase):
    def test_distinct_store_keys_parallel_identical_key_once_and_copy_conflicts(self):
        with tempfile.TemporaryDirectory() as directory:
            store = DownloadStore(Path(directory)/'Ablage')
            release, both = threading.Event(), threading.Barrier(2, timeout=3)
            values, errors, calls = [], [], []
            def download(identity):
                try:
                    def loader(target):
                        calls.append(identity)
                        both.wait()
                        release.wait(3)
                        target.write_bytes(b'abcd')
                    values.append(store.fetch('drive', identity, 'Beispiel.bin', 4, '1', loader, threading.Event()))
                except Exception as error:
                    errors.append(error)
            a, b = (threading.Thread(target=download, args=(str(i),)) for i in range(2))
            a.start(); b.start()
            release.set()
            a.join(4); b.join(4)
            self.assertFalse(a.is_alive() or b.is_alive())
            self.assertEqual(errors, [])
            self.assertEqual(len(calls), 2)
            # Simultaneous requests for an already verified version never reload it.
            self.assertEqual(store.fetch('drive','0','Beispiel.bin',4,'1',lambda _:self.fail('Duplicate'),threading.Event()).read_bytes(), b'abcd')
            dest = Path(directory)/'Downloads'
            first = copy_to_downloads(values[0], dest, 'Beispiel.bin', threading.Event())
            second = copy_to_downloads(values[0], dest, 'Beispiel.bin', threading.Event())
            self.assertNotEqual(first, second)
            self.assertEqual(first.read_bytes(), second.read_bytes())
            cancelled = threading.Event(); cancelled.set()
            with self.assertRaises(UserCancelled):
                copy_to_downloads(values[0], dest, 'Abbruch.bin', cancelled)
            self.assertFalse(list(dest.glob('*.part')))


class StreamProgressTests(unittest.TestCase):
    def stream(self, payload, declared=None, *, error=None, delay=0):
        response = io.BytesIO(payload)
        response.headers = {'Content-Disposition': 'attachment'}
        if declared is not None:
            response.headers['Content-Length'] = str(declared)
        @contextmanager
        def opened(*_, cancelled=None, reading=True):
            class Response:
                headers = response.headers
                def read(self, count):
                    if delay:
                        time.sleep(delay)
                    if error:
                        raise error
                    return response.read(min(count, 16384))
            yield Response()
        transport = HttpsTransport('https://nas.example.invalid')
        transport.response = opened
        return transport

    def test_throttled_known_and_unknown_lengths_and_thread_local_observation(self):
        for declared in (32768, None):
            seen = []
            # 16 KiB per 0.16 s models 100 KiB/s, no real socket or NAS.
            transport = self.stream(b'x'*32768, declared, delay=.16)
            with observe(lambda *value: seen.append(value)):
                payload = b''.join(transport.stream({}, max_bytes=65536, cancelled=threading.Event()))
            self.assertEqual(len(payload), 32768)
            self.assertEqual(seen[-1], ('downloading',32768,declared))
            self.assertEqual(seen[0], ('downloading',0,declared))
            report('downloading', 1, 2)
            self.assertEqual(len(seen), 3)

    def test_incomplete_unknown_limit_and_cancelled_stream(self):
        for transport, maximum, error in (
            (self.stream(b'xx',3), 10, ProtocolError),
            (self.stream(b'xxx'), 2, ConfigurationError),
            (self.stream(b'xx',20), 10, ConfigurationError)):
            with self.subTest(error=error), self.assertRaises(error):
                list(transport.stream({},max_bytes=maximum,cancelled=threading.Event()))
        event = threading.Event()
        stream = self.stream(b'x'*32768,32768).stream({},max_bytes=40000,cancelled=event)
        next(stream)
        event.set()
        with self.assertRaises(UserCancelled):
            next(stream)

    def test_five_real_multimegabyte_streams_atomic_publication_and_limit(self):
        from types import SimpleNamespace
        from document_search.api.file_station import FileInfo, FileStation
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            destination = root/'Downloads'
            destination.mkdir()
            (destination/'Datei-0.bin').write_bytes(b'Vorhanden')
            manager = TransferManager()
            size = 3 * 1024**2
            def operation(index):
                def run(event):
                    length = 5 * 1024**2 if index == 4 else size
                    transport = self.stream(b'x'*length, None if index == 3 else length)
                    client = SimpleNamespace(transport=transport, _session=lambda:SimpleNamespace(sid='synthetic'),renew_session=None)
                    api = FileStation(client,event)
                    target = root/f'cache-{index}.bin'
                    # For index 4 the stale search metadata is smaller than the
                    # actual declared response. Streaming must still enforce limits.
                    api.download(f'/Freigabe/Datei-{index}.bin',target,max_bytes=4*1024**2,info=FileInfo(size,'1'))
                    return copy_to_downloads(target,destination,f'Datei-{index}.bin',event)
                return run
            try:
                manager.add([((i,),f'Datei-{i}.bin','universal',operation(i)) for i in range(5)],group=1)
                deadline = time.monotonic()+5
                while manager.busy and time.monotonic()<deadline:
                    time.sleep(.005)
                self.assertFalse(manager.busy)
                rows = manager.snapshots()
                self.assertEqual([row.state for row in rows], ['completed']*4+['failed'])
                self.assertEqual((destination/'Datei-0.bin').read_bytes(), b'Vorhanden')
                for row in rows[:4]:
                    self.assertEqual(row.result.stat().st_size,size)
                    self.assertEqual(row.network_bytes,size)
                self.assertFalse(list(root.rglob('*.part')))
                self.assertFalse((destination/'Datei-4.bin').exists())
            finally:
                manager.close()

    def test_real_http_response_reads_partial_arrivals_without_waiting_for_64k(self):
        import http.client
        class PartialResponse(http.client.HTTPResponse):
            def __init__(self):
                self.headers = {'Content-Length': '2'}
                self.blocks = iter([b'x', b'y', b''])
            def read(self, size):
                raise AssertionError('Must not wait for a complete 64-KiB block')
            def read1(self, size):
                return next(self.blocks)
        transport = HttpsTransport('https://nas.example.invalid')
        @contextmanager
        def opened(*args, cancelled=None, reading=True):
            yield PartialResponse()
        transport.response = opened
        event = threading.Event()
        stream = transport.stream({}, max_bytes=100, cancelled=event)
        self.assertEqual(next(stream), b'x')
        event.set()
        with self.assertRaises(UserCancelled):
            next(stream)
