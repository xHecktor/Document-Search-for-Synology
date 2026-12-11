"""Bounded local metadata snapshots, excluding names, paths and document IDs."""
from collections import Counter
from datetime import datetime,timezone
import json
import os
from pathlib import Path
import tempfile

from . import __version__
from .storage_status import STATUSES,storage_diagnosis

REASONS=frozenset('''native_metadata_missing attributes_changed pin_flags_conflict
unsupported_reparse_tag cloud_state_unavailable cloud_context_inconsistent
file_size_unavailable native_regular_local native_regular_directory syncroot_unverified cloud_data_unavailable
native_cloud_partial local_data_incomplete pin_state_unresolved pin_state_inconsistent
native_cloud_pinned native_cloud_local path_unavailable handle_unavailable
handle_metadata_unavailable cloud_api_unavailable native_platform_unavailable native_api_error
native_response_invalid native_workers_busy native_metadata_timeout placeholder_visibility_unavailable
placeholder_visibility_failed placeholder_visibility_restore_failed nas_only_mapped_path_unavailable
nas_only_no_local_route local_fallback_no_pin_claim classified no_access_evidence'''.split())


def storage_snapshot(rows):
    samples=[]
    for hit,path in rows[:32]:
        diagnosis=storage_diagnosis(hit,path)
        native=getattr(path,'native_storage',None)
        reason=diagnosis['reason'] if diagnosis['reason'] in REASONS else 'unbestimmt'
        sample=dict(position=len(samples)+1,quelle=hit.source if hit.source in {'drive','universal'} else 'andere',
                    ordner=bool(hit.is_dir),status=diagnosis['asset_id'] if diagnosis['asset_id'] in STATUSES else None,grund=reason)
        for key in ('file_attributes','reparse_tag','cloud_state','cloud_on_disk_bytes','logical_size','cloud_pin_state',
                    'placeholder_mode','placeholder_mode_previous'):
            value=diagnosis.get(key);sample[key]=value if type(value) is int else None
        restored=diagnosis.get('placeholder_mode_restored')
        sample['placeholder_mode_restored']=restored if type(restored) is bool else None
        sample['native_is_directory']=diagnosis.get('native_is_directory')
        root=getattr(native,'syncroot_ok',None)
        sample['syncroot_ok']=root if type(root) is bool else None
        for key in ('syncroot_hresult','standard_hresult'):
            value=getattr(native,key,None);sample[key]=value if type(value) is int else None
        samples.append(sample)
    unknown=[s for s in samples if s['status'] is None]
    return dict(version=__version__,umfang='zuletzt geprüfter sichtbarer Teilblock',
                geprueft=len(samples),unbestimmt=len(unknown),ursachen=dict(Counter(s['grund'] for s in unknown)),proben=samples)


def write_storage_snapshot(directory,snapshot):
    temporary=None
    try:
        directory=Path(directory);directory.mkdir(parents=True,exist_ok=True)
        value=dict(snapshot,erfasst=datetime.now(timezone.utc).isoformat())
        with tempfile.NamedTemporaryFile(mode='w',encoding='utf-8',dir=directory,prefix='speicherstatus-',suffix='.tmp',delete=False) as stream:
            temporary=Path(stream.name)
            json.dump(value,stream,ensure_ascii=False,indent=2)
        os.replace(temporary,directory/'speicherstatus.json')
        return True
    except (OSError,ValueError,TypeError):return False
    finally:
        if temporary is not None:
            try:temporary.unlink(missing_ok=True)
            except OSError:pass
