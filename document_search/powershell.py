"""PowerShell protocol: progress never shares the JSON output channel."""
from document_search import console_process

import base64
import json
import os
import re
import subprocess
import threading
from .errors import ConfigurationError, UserCancelled
from PySide6.QtCore import QObject


class PowershellTexts(QObject):
    pass


MAX_OUTPUT = 1024 * 1024


def command(script):
    prefix = "$ProgressPreference='SilentlyContinue';[Console]::OutputEncoding=[Text.Encoding]::UTF8;"
    encoded = base64.b64encode((prefix + script).encode('utf-16-le')).decode('ascii')
    return ('powershell.exe', '-NoLogo', '-NoProfile', '-NonInteractive',
            '-ExecutionPolicy', 'Bypass', '-EncodedCommand', encoded)


def redact_error(text):
    # Never retain user directories, command lines, or PS source lines.
    text = re.sub(r'(?m)^\s*(?:At |In |\+|~).*$', '', str(text))
    text = re.sub(r'(?:[A-Za-z]:[\\/]|\\\\|/)[^\r\n<>]*', '[path]', text)
    return text[:2048]


def run_powershell(script, event=None, *, timeout=20, env=None, runner=None):
    event = event or threading.Event()
    if event.is_set():
        raise UserCancelled()
    args = command(script)
    try:
        if runner is not None:
            result = runner(args, event, timeout=timeout)
            code, stdout = result[:2]
            stderr = result[2] if len(result) > 2 else ''
        else:
            options = {'creationflags': getattr(subprocess, 'CREATE_NO_WINDOW', 0)} if os.name == 'nt' else {}
            result = console_process.run(args, stdin=subprocess.DEVNULL, capture_output=True,
                                    timeout=timeout, env=env, **options, purpose='powershell_probe')
            code, stdout, stderr = result.returncode, result.stdout, getattr(result, 'stderr', '')
    except (OSError, subprocess.SubprocessError):
        error = ConfigurationError(lambda: PowershellTexts.tr("PowerShell could not be run or reached its time limit."))
        # Callers tell this failure from others by the flag, not by the message text.
        error.timeout = True
        raise error from None
    if event.is_set():
        raise UserCancelled()
    def decode(value):
        return value.decode('utf-8-sig', errors='replace') if isinstance(value, bytes) else str(value or '').lstrip('\ufeff')
    stdout, stderr = decode(stdout), decode(stderr)
    if len(stdout) > MAX_OUTPUT or len(stderr) > MAX_OUTPUT:
        raise ConfigurationError(lambda: PowershellTexts.tr("The PowerShell output is too large."))
    if stderr.strip():
        from . import diagnostics
        diagnostics.event('powershell_stderr', reason=redact_error(stderr), code=code)
    return code, stdout, stderr


def json_result(stdout):
    lines = [line.lstrip('\ufeff').strip() for line in stdout.splitlines() if line.strip().lstrip('\ufeff')]
    if not lines:
        raise ValueError('Empty PowerShell output')
    return json.loads(lines[-1])
