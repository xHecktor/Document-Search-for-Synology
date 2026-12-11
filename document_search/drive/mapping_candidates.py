"""Derive candidates only from known NAS-to-Windows relationships."""
from .paths import PathMapping
from .windows_shares import matching_connection
from ..errors import SearchError

def candidates(prefix,local_mappings,locations,connections):
    matches=[]
    for mapping in local_mappings:
        try:target=mapping.candidate(prefix)
        except SearchError:continue
        if target:matches.append((len(mapping.share_prefix),target))
    for location in locations:
        nas=getattr(location,'share_prefix','')
        if getattr(location,'kind','')!='local' or not nas:continue
        try:target=PathMapping(nas,location.path).candidate(prefix)
        except SearchError:continue
        if target:matches.append((len(nas),target))
    local=max(matches,key=lambda item:item[0])[1] if matches else ''
    row,display=matching_connection(prefix,[r for r in connections if r.connected])
    remote=row.remote+display[len(row.local or row.remote):] if row else ''
    return dict(Lokal=(local,local),SMB=(remote,display))
