"""Metadata-only search selection and a concise conditional confirmation."""
from pathlib import Path
from PySide6.QtCore import QObject

from ..storage_status import storage_status


class OcrEntryTexts(QObject):
    pass


def eligible(rows):
    paths=[];smb=[];skipped=0
    for hit,path in rows:
        if hit is None:continue
        state=storage_status(path,hit)
        semantic=(state.kind or state.icon) if state else ''
        if (hit.is_dir or not hit.name.casefold().endswith('.pdf') or path is None
                or semantic not in {'local_available','synology_pinned','local_fallback','smb_network'}):
            skipped+=1;continue
        if path.path not in paths:paths.append(path.path)
        if semantic=='smb_network':smb.append(path.path)
    return tuple(paths),frozenset(smb),skipped


def confirmation(results,config,*,engine,language,mode,mode_label,replace_source,
                 recycle_original=True,skipped=0,smb=False):
    results=tuple(results)
    actual=[r for r in results if not (mode in {'auto','missing','mixed'} and r.status=='text' and not (r.scant_scan or r.form_pages))]
    fully_skipped=len(results)-len(actual)
    #: %1 lists file names.
    names=OcrEntryTexts.tr("%Ln PDF(s): %1","",len(results)).replace('%1',', '.join(Path(r.path).name for r in results[:8])+(' …' if len(results)>8 else ''))
    lines=[names,OcrEntryTexts.tr("Engine: %1").replace('%1',engine),
           OcrEntryTexts.tr("Languages: %1").replace('%1',language),
           OcrEntryTexts.tr("Text layer: %1").replace('%1',mode_label),
           OcrEntryTexts.tr("Output: %1").replace('%1',OcrEntryTexts.tr("Replace original") if replace_source else OcrEntryTexts.tr("New OCR copy"))]
    notes=[]
    if replace_source:notes.append(OcrEntryTexts.tr("After a confirmed replacement, the original is kept in the recycle bin or as a .bak backup next to the file."))
    if replace_source and config.ocr_deskew and mode!='redo':notes.append(OcrEntryTexts.tr("Deskewing changes the page image."))
    if any(r.signed for r in actual):notes.append(OcrEntryTexts.tr("Signed files: the signature becomes invalid."))
    if smb:notes.append(OcrEntryTexts.tr("On network shares, the recycle bin needs a #recycle folder in the share."))
    if skipped+fully_skipped:notes.append(OcrEntryTexts.tr("%Ln file(s) are skipped.","",skipped+fully_skipped))
    return '\n'.join(lines)+('\n\n'+'\n'.join(notes) if notes else '')+'\n\n'+OcrEntryTexts.tr("The NAS index updates later.")
