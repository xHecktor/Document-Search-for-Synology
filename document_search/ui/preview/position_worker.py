"""Isolate positional text extraction from the GUI process's PDFium mutex."""
import json
import os
import subprocess
import sys
from pathlib import Path
from threading import Event, Thread
from time import monotonic

from ... import console_process
from ...errors import SearchError, UserCancelled
from .position_text import PositionedWord, extract_page


def prepare_page(data, page, fields, cancelled):
    if cancelled.is_set():
        raise UserCancelled()
    command = [sys.executable]
    if not getattr(sys, 'frozen', False):
        command.append(str(Path(__file__).resolve().parents[3] / 'main.py'))
    command.append('--pdf-position-worker')
    header = json.dumps((page, fields), ensure_ascii=True).encode('ascii') + b'\n'
    read_fd, write_fd = os.pipe()
    with os.fdopen(read_fd, 'rb') as reader, os.fdopen(write_fd, 'wb') as writer:
        process = console_process.popen(command, stdin=reader, stdout=subprocess.PIPE,
                                       stderr=subprocess.DEVNULL, purpose='pdf_position_worker')
        reader.close()

        def send_document():
            try:
                with writer:
                    writer.write(header)
                    writer.write(data)
            except BrokenPipeError:
                pass

        sending = Thread(target=send_document, daemon=True)
        sending.start()
        try:
            deadline = monotonic() + 30
            while not cancelled.is_set() and monotonic() < deadline:
                try:
                    output, _ = process.communicate(timeout=0.05)
                except subprocess.TimeoutExpired:
                    continue
                if process.returncode:
                    break
                words, hidden = json.loads(output)
                return tuple(PositionedWord(text, tuple(rect)) for text, rect in words), hidden
            if cancelled.is_set():
                raise UserCancelled()
            raise SearchError('Die Textpositionen der PDF-Seite konnten nicht ermittelt werden.')
        finally:
            if process.poll() is None:
                process.kill()
            if process.stdout is not None and not process.stdout.closed:
                process.communicate()
            sending.join()


def _binary_stream(stream, handle, mode):
    if stream is not None:
        return stream.buffer
    # A frozen Windows GUI executable can have redirected OS handles and
    # still start with sys.stdin/sys.stdout unset (the pythonw convention).
    import ctypes
    import msvcrt

    standard_handle = ctypes.windll.kernel32.GetStdHandle
    standard_handle.restype = ctypes.c_void_p
    flags = os.O_RDONLY if mode == 'rb' else os.O_WRONLY
    descriptor = msvcrt.open_osfhandle(standard_handle(handle), flags | os.O_BINARY)
    return os.fdopen(descriptor, mode)


def run_worker():
    from PySide6.QtCore import QCoreApplication

    app = QCoreApplication([])
    reader = _binary_stream(sys.stdin, -10, 'rb')
    writer = _binary_stream(sys.stdout, -11, 'wb')
    page, fields = json.loads(reader.readline())
    words, hidden = extract_page(reader.read(), page, fields, Event())
    writer.write(json.dumps(([(word.text, word.rect) for word in words], hidden)).encode('ascii'))
    writer.flush()
    return 0

