"""One source rule shared by loaded search hits, filters and file details."""
import unicodedata
from .query import positive_terms

def _fold(value):return unicodedata.normalize('NFC',value).casefold()

def source_terms(query):
    return tuple(_fold(term) for term in positive_terms(query, limit=None, native=True))

def classify_source(name,query,*,content=False,name_mode=False,terms=None):
    terms=source_terms(query) if terms is None else terms
    folded=_fold(name)
    name_match=name_mode or any(term in folded for term in terms)
    return 'both' if name_match and content else 'name' if name_match else 'content' if content else 'unknown'
