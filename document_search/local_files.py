"""Write the small files of the app in full or not at all."""
import json
import os
from pathlib import Path
import tempfile


def replace_text(path, text, *, prefix, durable=False):
    """Replace a file by way of a temporary one next to it; ``durable`` waits until the disk has it."""
    path.parent.mkdir(parents=True, exist_ok=True)
    descriptor, temporary = tempfile.mkstemp(dir=path.parent, prefix=prefix, suffix='.tmp')
    try:
        with os.fdopen(descriptor, 'w', encoding='utf-8') as output:
            output.write(text)
            if durable:
                output.flush()
                os.fsync(output.fileno())
        os.replace(temporary, path)
    finally:
        Path(temporary).unlink(missing_ok=True)


def replace_json(path, value, *, prefix, indent=None):
    replace_text(path, json.dumps(value, ensure_ascii=False, indent=indent), prefix=prefix)


def keep_original(path, content, *, durable=False):
    """Keep the bytes of a file before its first conversion; an existing copy stays as it is."""
    try:
        with path.open('xb') as output:
            output.write(content)
            if durable:
                output.flush()
                os.fsync(output.fileno())
    except FileExistsError:
        pass
