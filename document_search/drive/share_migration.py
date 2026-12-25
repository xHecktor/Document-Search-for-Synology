"""Resolve legacy SMB drive letters without guessing a server or share."""
from dataclasses import replace
from .paths import PathMapping

def migrate_mappings(config,backend):
    mappings=[];warnings=[]
    for mapping in config.smb_mappings:
        path=mapping.windows_root
        if not path.startswith('\\\\'):
            try:resolved=backend.resolve(path)
            except Exception:resolved=''
            if resolved:path=resolved
            else:warnings.append(mapping.share_prefix)
        mappings.append(PathMapping(mapping.share_prefix,path))
    return replace(config,smb_mappings=tuple(mappings)),tuple(warnings)
