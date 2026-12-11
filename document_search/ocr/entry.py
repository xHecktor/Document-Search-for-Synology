"""Metadata-only search selection and a concise conditional confirmation."""
from pathlib import Path
from ..storage_status import storage_status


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
                 recycle_original=True,skipped=0,smb=False,lossy=False,compression_unknown=False,used_pages=0):
    results=tuple(results)
    actual=[r for r in results if not (mode in {'auto','missing','mixed'} and r.status=='text' and not (r.scant_scan or r.form_pages))]
    fully_skipped=len(results)-len(actual)
    lines=[f'{len(results)} PDFs: '+', '.join(Path(r.path).name for r in results[:8])+(' …' if len(results)>8 else ''),
           'Engine: '+engine,'Sprachen: '+('Legt die Hot-Folder-Aufgabe fest' if config.ocr_engine=='abbyy' else language),
           'Textebene: '+mode_label,'Ausgabe: '+('Original ersetzen' if replace_source else 'Neue OCR-Kopie')]
    notes=[]
    if replace_source:notes.append('Das Original bleibt nach bestätigtem Austausch im Papierkorb oder als .bak-Sicherung neben der Datei erhalten.')
    if replace_source and config.ocr_engine=='abbyy':
        if compression_unknown:notes.append('Bildkompression dieser ABBYY-Aufgabe nicht erkannt; die Seitenbilder können verlustbehaftet neu komprimiert werden.')
        elif lossy:notes.append('ABBYY komprimiert die Seitenbilder dieser Aufgabe verlustbehaftet neu.')
    if replace_source and config.ocr_engine!='abbyy' and config.ocr_deskew and mode!='redo':notes.append('Schräglage korrigieren verändert das Seitenbild.')
    if any(r.signed for r in actual):notes.append('Signierte Dateien: Die Signatur wird ungültig.')
    if smb:notes.append('Bei Netzwerkfreigaben benötigt der Papierkorb einen Ordner #recycle in der Freigabe.')
    if config.ocr_engine=='abbyy':
        pages=sum(r.pages for r in actual)
        notes.append(f'{pages} ABBYY-Seiten, verbleibende Reserve: {max(0,config.abbyy_page_reserve-used_pages-pages)} Seiten. Läufe außerhalb der App zählen nicht mit.')
    if skipped+fully_skipped:notes.append(f'{skipped+fully_skipped} Dateien werden übersprungen.')
    return '\n'.join(lines)+('\n\n'+'\n'.join(notes) if notes else '')+'\n\nDer NAS-Index aktualisiert sich später.'
