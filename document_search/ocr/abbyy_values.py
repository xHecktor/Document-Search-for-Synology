"""Known Hot Folder handoff values; unknown values remain readable warnings."""
from PySide6.QtCore import QObject


class AbbyyValueTexts(QObject):
    pass


def unknown_notice():
    return AbbyyValueTexts.tr("The app does not know this value yet; the handoff may still work.")


# key: (label, expected, known UI captions, corrective instruction); texts are translated when used.
FIELDS={
 'startType':(lambda:AbbyyValueTexts.tr("Schedule"),'everyMinute',{'everyMinute':lambda:AbbyyValueTexts.tr("Every minute"),'once':lambda:AbbyyValueTexts.tr("Once")},lambda:AbbyyValueTexts.tr("In the task: schedule “Every minute”.")),
 'folderType':(lambda:AbbyyValueTexts.tr("Input"),'local',{'local':lambda:AbbyyValueTexts.tr("Local folder")},lambda:AbbyyValueTexts.tr("In the task: choose a local input folder.")),
 'processSubfolders':(lambda:AbbyyValueTexts.tr("Subfolders"),'false',{'false':lambda:AbbyyValueTexts.tr("Do not process"),'true':lambda:AbbyyValueTexts.tr("Process")},lambda:AbbyyValueTexts.tr("In the task: do not process subfolders.")),
 'fileSplitMode':(lambda:AbbyyValueTexts.tr("Splitting"),'documentOnFile',{'documentOnFile':lambda:AbbyyValueTexts.tr("One document per file"),'singleDocument':lambda:AbbyyValueTexts.tr("One document for all files")},lambda:AbbyyValueTexts.tr("In the task: one document per file.")),
 'exportFormat':(lambda:AbbyyValueTexts.tr("Format"),'pdf',{'pdf':lambda:'PDF','docx':lambda:AbbyyValueTexts.tr("Word (DOCX)"),'xlsx':lambda:AbbyyValueTexts.tr("Excel (XLSX)"),'rtf':lambda:AbbyyValueTexts.tr("Rich Text (RTF)"),'txt':lambda:AbbyyValueTexts.tr("Text (TXT)")},lambda:AbbyyValueTexts.tr("In the task: format “Searchable PDF”, text under the page image.")),
 'exportOptionsModification':(lambda:AbbyyValueTexts.tr("PDF format"),'PdfSearchable',{'PdfSearchable':lambda:AbbyyValueTexts.tr("Searchable PDF")},lambda:AbbyyValueTexts.tr("In the task: searchable PDF.")),
 'exportMode':(lambda:AbbyyValueTexts.tr("PDF text layer"),'BPEM_ImageOnText',{'BPEM_ImageOnText':lambda:AbbyyValueTexts.tr("Image over text"),'BPEM_TextOnImage':lambda:AbbyyValueTexts.tr("Text over image"),'BPEM_TextOnly':lambda:AbbyyValueTexts.tr("Text only"),'BPEM_ImageOnly':lambda:AbbyyValueTexts.tr("Image only")},lambda:AbbyyValueTexts.tr("In the task: text under the page image.")),
 'exportName':(lambda:AbbyyValueTexts.tr("Output name"),'[F]',{'[F]':lambda:AbbyyValueTexts.tr("Same as source file"),'date9name':lambda:AbbyyValueTexts.tr("Date and name")},lambda:AbbyyValueTexts.tr("In the task: output name same as source file.")),
}


def unknown_warning(label,value):
    #: %1 names a task setting, %2 is the value read from the task file, %3 the notice about unknown values.
    return AbbyyValueTexts.tr("%1: Unknown (%2). %3").replace('%3',unknown_notice()).replace('%2',str(value)).replace('%1',label)


def has_unknown(values):
    """Whether a value the app does not know is still unconfirmed by a successful run."""
    from .abbyy_value_evidence import confirmed
    return any(not confirmed(key,value) for key,value in unknown_values(values))


def assess(values):
    problems=[];warnings=[]
    for key,(label,expected,known,instruction) in FIELDS.items():
        value=values.get(key)
        if value is None:problems.append(AbbyyValueTexts.tr("%1 is missing. %2").replace('%2',instruction()).replace('%1',label()))
        elif value not in known:
            from .abbyy_value_evidence import confirmed
            if not confirmed(key,value):warnings.append(unknown_warning(label(),value))
        elif value!=expected:
            (warnings if key=='processSubfolders' else problems).append(AbbyyValueTexts.tr("%1: %2. %3").replace('%3',instruction()).replace('%2',known[value]()).replace('%1',label()))
    from .abbyy_value_evidence import confirmed
    for key,value in unknown_values(values):
        if key not in FIELDS and not confirmed(key,value):
            warnings.append(unknown_warning(AbbyyValueTexts.tr("PDF options") if key=='options' else AbbyyValueTexts.tr("JPEG quality"),value))
    return tuple(problems),tuple(warnings)


def display(key,value):
    label,expected,known,instruction=FIELDS[key]
    if value in known:return known[value](),('ready' if value==expected else 'warning' if key=='processSubfolders' else 'error'),('' if value==expected else instruction())
    from .abbyy_value_evidence import confirmed
    if confirmed(key,value):return AbbyyValueTexts.tr("Confirmed in a test (%1)").replace('%1',str(value)),'ready',''
    return AbbyyValueTexts.tr("Unknown (%1)").replace('%1',str(value)),'warning',unknown_notice()

KNOWN_PDF_FLAGS=frozenset({'PDFEOA_KeepPictures','PDFEOA_KeepRunningTitles','PDFEOA_KeepTextAndBackgroundColor','PDFEOA_UseAutoPageSizeAndMargins','PDFEOA_UseMRC','PDFEOA_WriteTaggedPdf'})

def unknown_values(values):
    for key,(_,_,known,_) in FIELDS.items():
        if values.get(key) is not None and values[key] not in known:yield key,values[key]
    options=values.get('options')
    if options is not None and any(part.strip() not in KNOWN_PDF_FLAGS for part in str(options).split(',') if part.strip()):yield 'options',options
    quality=values.get('jpegQuality')
    if quality is not None and (not str(quality).isdecimal() or not 0<=int(quality)<=100):yield 'jpegQuality',quality
