"""Decide whether a search query can include Synology Photos."""

import re

from ..search.nas_query import thaw
from .api import MEDIA_EXTENSIONS


def applicable_to(query):
    if query.kind == 'directories' or query.where in {'shared', 'mydrive'} or query.labels:
        return False
    if not query.photos and (not query.text or query.syntax == 'boolean' or query.mode == 'content'):
        return False
    extensions = MEDIA_EXTENSIONS
    text = query.extensions.casefold()
    if text and not set(re.findall(r'[a-z0-9]+', text)) & extensions:
        return False
    for raw in query.extra_criteria:
        condition = thaw(raw)
        if condition.get('field') in {'extensions', 'SYNOMDExtension'} and condition.get('operator') in ('exact', 'in'):
            values = set(re.findall(r'[a-z0-9]+', str(condition.get('value', '')).casefold()))
            if values and not values & extensions:
                return False
    return True
