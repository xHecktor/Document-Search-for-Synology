"""One non-identifying label display policy for pending and failed catalogs."""


def label_names(ids,catalog,*,failed=False):
    missing='Kennzeichnung nicht verfügbar' if failed else 'Kennzeichnung wird geladen'
    return [catalog.get(key,{}).get('name') or missing for key in ids]
