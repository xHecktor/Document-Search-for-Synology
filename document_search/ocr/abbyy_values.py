"""Known Hot Folder handoff values; unknown values remain readable warnings."""
UNKNOWN='Diesen Wert kennt die App noch nicht; die Übergabe kann trotzdem funktionieren.'
# key: (label, expected, known UI captions, corrective instruction)
FIELDS={
 'startType':('Zeitplan','everyMinute',{'everyMinute':'Jede Minute','once':'Einmal'},'In der Aufgabe: Zeitplan „Jede Minute“.'),
 'folderType':('Eingang','local',{'local':'Lokaler Ordner'},'In der Aufgabe: lokalen Eingangsordner auswählen.'),
 'processSubfolders':('Unterordner','false',{'false':'Nicht mitverarbeiten','true':'Mitverarbeiten'},'In der Aufgabe: Unterordner nicht mitverarbeiten.'),
 'fileSplitMode':('Aufteilung','documentOnFile',{'documentOnFile':'Ein Dokument je Datei','singleDocument':'Ein Dokument für alle Dateien'},'In der Aufgabe: Ein Dokument je Datei.'),
 'exportFormat':('Format','pdf',{'pdf':'PDF','docx':'Word (DOCX)','xlsx':'Excel (XLSX)','rtf':'Rich Text (RTF)','txt':'Text (TXT)'},'In der Aufgabe: Format „Durchsuchbares PDF“, Text unter dem Seitenbild.'),
 'exportOptionsModification':('PDF-Format','PdfSearchable',{'PdfSearchable':'Durchsuchbares PDF'},'In der Aufgabe: Durchsuchbares PDF.'),
 'exportMode':('PDF-Textebene','BPEM_ImageOnText',{'BPEM_ImageOnText':'Bild über Text','BPEM_TextOnImage':'Text über Bild','BPEM_TextOnly':'Nur Text','BPEM_ImageOnly':'Nur Bild'},'In der Aufgabe: Text unter dem Seitenbild.'),
 'exportName':('Ausgabename','[F]',{'[F]':'Wie Quelldatei','date9name':'Datum und Name'},'In der Aufgabe: Ausgabename wie Quelldatei.'),
}

def assess(values):
    problems=[];warnings=[]
    for key,(label,expected,known,instruction) in FIELDS.items():
        value=values.get(key)
        if value is None:problems.append(label+' fehlt. '+instruction)
        elif value not in known:
            from .abbyy_value_evidence import confirmed
            if not confirmed(key,value):warnings.append(label+': Unbekannt ('+str(value)+'). '+UNKNOWN)
        elif value!=expected:
            (warnings if key=='processSubfolders' else problems).append(label+': '+known[value]+'. '+instruction)
    from .abbyy_value_evidence import confirmed
    for key,value in unknown_values(values):
        if key not in FIELDS and not confirmed(key,value):warnings.append(('PDF-Optionen' if key=='options' else 'JPEG-Qualität')+': Unbekannt ('+str(value)+'). '+UNKNOWN)
    return tuple(problems),tuple(warnings)


def display(key,value):
    label,expected,known,instruction=FIELDS[key]
    if value in known:return known[value],('ready' if value==expected else 'warning' if key=='processSubfolders' else 'error'),('' if value==expected else instruction)
    from .abbyy_value_evidence import confirmed
    if confirmed(key,value):return 'Im Test bestätigt ('+str(value)+')','ready',''
    return 'Unbekannt ('+str(value)+')','warning',UNKNOWN

KNOWN_PDF_FLAGS=frozenset({'PDFEOA_KeepPictures','PDFEOA_KeepRunningTitles','PDFEOA_KeepTextAndBackgroundColor','PDFEOA_UseAutoPageSizeAndMargins','PDFEOA_UseMRC','PDFEOA_WriteTaggedPdf'})

def unknown_values(values):
    for key,(_,_,known,_) in FIELDS.items():
        if values.get(key) is not None and values[key] not in known:yield key,values[key]
    options=values.get('options')
    if options is not None and any(part.strip() not in KNOWN_PDF_FLAGS for part in str(options).split(',') if part.strip()):yield 'options',options
    quality=values.get('jpegQuality')
    if quality is not None and (not str(quality).isdecimal() or not 0<=int(quality)<=100):yield 'jpegQuality',quality
