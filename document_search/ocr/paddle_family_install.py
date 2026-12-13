"""Transactional model additions in the existing, never relocated Python runtime."""
from dataclasses import asdict,replace
from pathlib import Path
import json
import shutil
import uuid
from ..component_lifecycle import owned_paddle,file_digest
from ..errors import ConfigurationError,UserCancelled
from ..external_tools import stamp
from . import paddle_models as models
from .paddle_families import ORIENTATION
from .paddle_checks import (check_families,installed_keys,family_binding,check_orientation,
                            orientation_binding)
from .tool_models import safe_path
from .private_temp import protect_directory

from PySide6.QtCore import QObject


class PaddleFamilyTexts(QObject):
    pass



def execute(provider,plan,event,progress):
    from ..download_lock import entry_lock
    root=provider.active_root()
    if root is None:raise ConfigurationError(PaddleFamilyTexts.tr("No app-owned runtime detected."))
    with entry_lock(provider.base,'paddle-models-'+root.name,event):
        return _execute(provider,plan,event,progress)


def _execute(provider,plan,event,progress):
    from .paddle_runtime import json_read,write_json,binding,self_test
    root=owned_paddle(provider)
    if str(root)!=plan.command[1]:raise ConfigurationError(PaddleFamilyTexts.tr("Active runtime changed. Confirm again."))
    old_specs,versions,proved=provider.inspect(root,event)
    receipt=json_read(root/'installed.json')
    desired=plan.payload;models.validate(desired)
    # Existing shared models are immutable and retained exactly as confirmed.
    if not set(old_specs)<=set(desired) or any(s.name in {old.name for old in old_specs} and s not in old_specs for s in desired):
        raise ConfigurationError(PaddleFamilyTexts.tr("Model inventory changed since the confirmation. Check again."))
    pending=tuple(spec for spec in desired if spec not in old_specs)
    if shutil.disk_usage(root).free<sum(f.size for spec in pending for f in spec.files)+16*1024**2:
        raise ConfigurationError(PaddleFamilyTexts.tr("Not enough free space for the confirmed model families."))
    stage=safe_path(provider.base/('model-install-'+uuid.uuid4().hex))
    stage.mkdir();protect_directory(stage);added=[];committed=False
    ownership_path=safe_path(root/'owned-files.json')
    if ownership_path.stat().st_size>8*1024**2:raise ConfigurationError(PaddleFamilyTexts.tr("The app's own file record is too large."))
    ownership=json.loads(ownership_path.read_text(encoding='utf-8'))
    try:
        if pending:
            provider.installer(stage,pending,event,progress)
            models.verify(stage,pending,event)
        for spec in pending:
            if event.is_set():raise UserCancelled()
            target=safe_path(root/'models'/spec.name)
            if target.exists():raise ConfigurationError(PaddleFamilyTexts.tr("Unknown existing model folder. Not overwritten."))
            # Same filesystem, completed and digest-checked files only.
            (stage/spec.name).rename(target);added.append(spec)
        models.verify(root/'models',desired,event)
        if provider.selftest is self_test:
            proofs=check_families(root,desired,event,progress)
        else:
            provider.selftest(root,event)
            proofs={key:{'ready':True,'proof':family_binding(desired,key)} for key in installed_keys(desired)}
        if not any(value.get('ready') for value in proofs.values()):raise ConfigurationError(PaddleFamilyTexts.tr("No model family passed the function check."))
        orientation={'ready':False,'message':'orientation model missing'}
        if any(spec.name==ORIENTATION for spec in desired):
            try:
                if provider.selftest is self_test:check_orientation(root,event,provider.call)
                orientation={'ready':True,'proof':orientation_binding(desired)}
            except UserCancelled:raise
            except ConfigurationError as error:orientation={'ready':False,'message':str(error)}
        if event.is_set():raise UserCancelled()
        # Extend, never re-adopt unrelated files as application ownership.
        members=dict(ownership['files'])
        for spec in added:
            for file in spec.files:
                path=root/'models'/spec.name/file.name
                members[path.relative_to(root).as_posix()]=file_digest(path)
        write_json(root/'owned-files.json',dict(ownership,files=members))
        write_json(root/'installed.json',dict(receipt,models=[asdict(s) for s in desired],families=proofs,
            orientation=orientation,proof=binding(desired),selftest=True,checked_at=stamp()))
        committed=True
        return replace(provider.probe(event,updates=False),settings=(('paddle_runtime',str(root)),))
    finally:
        if not committed:
            # Only our exact new, still unchanged manifest files may be rolled back.
            for spec in added:
                folder=safe_path(root/'models'/spec.name)
                try:
                    if {p.name for p in folder.iterdir()}!={f.name for f in spec.files}:continue
                    if any((folder/f.name).stat().st_size!=f.size or models.digest(folder/f.name,f)!=f.digest for f in spec.files):continue
                    for file in spec.files:(folder/file.name).unlink()
                    folder.rmdir()
                except OSError:pass
        shutil.rmtree(stage,ignore_errors=True)
