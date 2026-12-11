"""Allowlisted, ordered optional setup selection; no implicit dependencies."""
import argparse
from .external_tools import NAMES,version

ORDER=('libreoffice','tesseract','ocrmypdf','paddleocr')


def parse_selection(value):
    values=value.split(',')
    if not values or any(item not in ORDER for item in values) or len(set(values))!=len(values):
        raise argparse.ArgumentTypeError('Programme als eindeutige Liste aus libreoffice,tesseract,ocrmypdf,paddleocr angeben.')
    return tuple(key for key in ORDER if key in values)


def tesseract_ready(info):
    try:return bool(info.installed and info.validated and version(info.version)>=version('4.1.1') and {'deu','eng'}<=set(info.languages))
    except Exception:return False
