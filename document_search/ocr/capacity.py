"""Computing power for OCR: determine the PC once, recommendation, memory limiter.

Cores and RAM are determined once and shown in Settings; "Automatic" uses the
recommendation, otherwise an own number applies. Before a run only the
memory limiter intervenes.
"""
import ctypes
import os

MB = 1024 ** 2
RESERVE_MB = 4 * 1024          # Windows, the app and other programs
FREE_RESERVE_MB = 1024         # stays free during the run at least
MB_PER_PAGE = 768              # page image at 300 dpi and Tesseract process
MAX_RECOMMENDED = 8


def logical_cores():
    return os.cpu_count() or 2


def physical_cores():
    """Physical cores; hyperthreading hardly helps Tesseract."""
    try:
        if os.name == 'nt':
            return _windows_physical_cores()
        with open('/proc/cpuinfo', encoding='utf-8') as source:
            cores = {(block.get('physical id'), block.get('core id'))
                     for block in _cpuinfo_blocks(source.read()) if 'core id' in block}
        return len(cores) or logical_cores()
    except (OSError, ValueError, AttributeError):
        return logical_cores()


def _cpuinfo_blocks(text):
    for chunk in text.split('\n\n'):
        block = {}
        for line in chunk.splitlines():
            key, _, value = line.partition(':')
            block[key.strip()] = value.strip()
        yield block


def _windows_physical_cores():
    kernel = ctypes.windll.kernel32
    size = ctypes.c_ulong(0)
    kernel.GetLogicalProcessorInformationEx(0, None, ctypes.byref(size))
    if not 0 < size.value <= 1 << 20:
        return logical_cores()
    buffer = ctypes.create_string_buffer(size.value)
    if not kernel.GetLogicalProcessorInformationEx(0, buffer, ctypes.byref(size)):
        return logical_cores()
    count, offset = 0, 0
    while offset < size.value:
        entry_size = int.from_bytes(buffer.raw[offset + 4:offset + 8], 'little')
        if entry_size <= 0:
            break
        count += 1
        offset += entry_size
    return count or logical_cores()


def _memory_status():
    if os.name == 'nt':
        class Status(ctypes.Structure):
            _fields_ = [('length', ctypes.c_ulong), ('load', ctypes.c_ulong),
                        ('total', ctypes.c_ulonglong), ('available', ctypes.c_ulonglong),
                        ('page_total', ctypes.c_ulonglong), ('page_available', ctypes.c_ulonglong),
                        ('virtual_total', ctypes.c_ulonglong), ('virtual_available', ctypes.c_ulonglong),
                        ('extended', ctypes.c_ulonglong)]
        status = Status()
        status.length = ctypes.sizeof(Status)
        if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(status)):
            return int(status.total), int(status.available)
        return None, None
    values = {}
    with open('/proc/meminfo', encoding='utf-8') as source:
        for line in source:
            key, _, rest = line.partition(':')
            if key in ('MemTotal', 'MemAvailable'):
                values[key] = int(rest.split()[0]) * 1024
    return values.get('MemTotal'), values.get('MemAvailable')


def total_memory_mb():
    try:
        total, _ = _memory_status()
    except (OSError, ValueError, AttributeError):
        return 0
    return int(total // MB) if total else 0


def available_memory_mb():
    try:
        _, available = _memory_status()
    except (OSError, ValueError, AttributeError):
        return None
    return int(available // MB) if available else None


def detect():
    """Determine once: (physical cores, RAM in MB)."""
    return physical_cores(), total_memory_mb()


def recommended(cores, memory_mb):
    """Cores minus one; as many pages as fit into the RAM next to a 4 GB reserve;
    at most eight."""
    workers = max(1, (cores or 2) - 1)
    if memory_mb:
        workers = min(workers, max(1, (memory_mb - RESERVE_MB) // MB_PER_PAGE))
    return max(1, min(MAX_RECOMMENDED, int(workers)))


def memory_needed_mb(workers):
    return workers * MB_PER_PAGE


def _path():
    from ..data_paths import data_root
    from pathlib import Path
    return Path(data_root()) / 'ocr-pc.json'


_SPECS = {}


def specs(*, again=False, target=None):
    """Determined once and stored; ``again`` determines anew ("Determine again")."""
    import json
    target = target or _path()
    key = str(target)
    if not again and key in _SPECS:
        return _SPECS[key]
    values = None
    if not again:
        try:
            stored = json.loads(target.read_text(encoding='utf-8'))
            cores, memory = int(stored['cores']), int(stored['memory_mb'])
            if cores > 0 and memory > 0:
                values = (cores, memory)
        except (OSError, ValueError, KeyError, TypeError):
            values = None
    if values is None:
        values = detect()
        try:
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(json.dumps({'cores': values[0], 'memory_mb': values[1]}), encoding='utf-8')
        except OSError:
            pass
    _SPECS[key] = values
    return values


def chosen(config):
    cores, memory = specs()
    return config.ocr_parallel or recommended(cores, memory)


def for_run(config, available_mb=None):
    """Pages for this run: the setting, reduced when little memory is free.
    Result: (pages, configured)."""
    wanted = chosen(config)
    available_mb = available_memory_mb() if available_mb is None else available_mb
    if available_mb is None:
        return wanted, wanted
    fitting = max(1, (available_mb - FREE_RESERVE_MB) // MB_PER_PAGE)
    return max(1, min(wanted, int(fitting))), wanted
