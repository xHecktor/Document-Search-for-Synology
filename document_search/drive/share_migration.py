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


def share_target(prefix,remote):
    """The first NAS path component names the share; retain every subfolder."""
    from .windows_shares import share_root
    root=share_root(remote)
    if not root:raise ValueError('UNC-Freigabe fehlt')
    parts=prefix.strip('/').split('/')
    return root+('\\'+'\\'.join(parts[1:]) if len(parts)>1 else '')
