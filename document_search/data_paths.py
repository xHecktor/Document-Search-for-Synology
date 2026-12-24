"""Per-user work data, independent of installer scope and Qt application name."""
import os
from pathlib import Path


def data_root():
    if os.environ.get('LOCALAPPDATA'):
        return Path(os.environ['LOCALAPPDATA']) / 'SynologyDocumentSearch'
    return Path(os.environ.get('XDG_DATA_HOME', Path.home() / '.local' / 'share')) / 'SynologyDocumentSearch'


def laboratory():
    # Both folders hold files the user placed there (plans, documents) and scripts/testlauf looks for them:
    # they keep their German names.
    return data_root() / 'Labor'


def acceptance():
    return data_root() / 'Abnahme'
