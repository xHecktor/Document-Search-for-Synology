"""Isolated synthetic ABBYY acceptance, never a productive OCR adapter.

Prepare an empty private test area; manually configure ABBYY to read its folder
Input and write to Output. Verification reads only our exact synthetic sample name.
No registry changes, license activation, job configuration or program launch.
"""
import argparse
import json
import os
from pathlib import Path
import sys
import time

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from document_search.errors import ConfigurationError
from document_search.ocr.tool_models import safe_path
from document_search.ocr.private_temp import protect_directory

SAMPLE='synthetic_ocr_test.pdf'
MARKER='.sds-abbyy-check.json'
EXPECTED=('SDS','4826')


def private_root(value):
    path=safe_path(Path(value).expanduser().absolute())
    resolved=path.resolve()
    if resolved==Path(resolved.anchor) or resolved==Path.home().resolve() or resolved==ROOT or ROOT in resolved.parents:
        raise ConfigurationError('Choose a separate private test folder outside the repository.')
    return path


def prepare(value):
    root=private_root(value)
    if root.exists() and any(root.iterdir()):raise ConfigurationError('Use an empty test folder for the preparation. Nothing was overwritten.')
    root.mkdir(parents=True,exist_ok=True);protect_directory(root)
    incoming=root/'Input';outgoing=root/'Output'
    incoming.mkdir();outgoing.mkdir();protect_directory(incoming);protect_directory(outgoing)
    if os.name!='nt' and not os.environ.get('DISPLAY'):os.environ.setdefault('QT_QPA_PLATFORM','offscreen')
    from PySide6.QtWidgets import QApplication
    app=QApplication.instance() or QApplication([]);app.setStyle('Fusion')
    from document_search.ocr.tool_selftest import synthetic_image
    from pypdf import PdfWriter
    from pypdf.generic import DecodedStreamObject,DictionaryObject,NameObject,NumberObject
    image=synthetic_image('SDS SYNTHETIC OCR TEST 4826')
    writer=PdfWriter();page=writer.add_blank_page(width=595,height=842)
    stream=DecodedStreamObject();stream.set_data(bytes(image.constBits()))
    for key,val in {'/Type':NameObject('/XObject'),'/Subtype':NameObject('/Image'),'/Width':NumberObject(image.width()),'/Height':NumberObject(image.height()),'/ColorSpace':NameObject('/DeviceRGB'),'/BitsPerComponent':NumberObject(8)}.items():stream[NameObject(key)]=val
    page[NameObject('/Resources')]=DictionaryObject({NameObject('/XObject'):DictionaryObject({NameObject('/Scan'):writer._add_object(stream.flate_encode())})})
    content=DecodedStreamObject();content.set_data(b'q 595 0 0 842 0 0 cm /Scan Do Q');page[NameObject('/Contents')]=writer._add_object(content)
    with (incoming/SAMPLE).open('xb') as handle:writer.write(handle)
    (root/MARKER).write_text(json.dumps({'schema':1,'sample':SAMPLE,'expected':EXPECTED}),encoding='utf-8')
    return {'status':'prepared','synthetic_input':True,'program_started':False,'automatic_capability':False}


def verify(value,timeout=180,*,clock=time.monotonic,wait=time.sleep):
    root=private_root(value);marker=safe_path(root/MARKER)
    if not marker.is_file() or marker.stat().st_size>1024:raise ConfigurationError('No isolated check prepared by this script found.')
    data=json.loads(marker.read_text(encoding='utf-8'))
    if data!={'schema':1,'sample':SAMPLE,'expected':list(EXPECTED)}:raise ConfigurationError('The check marker does not match.')
    target=safe_path(root/'Output'/SAMPLE)
    start=clock();deadline=start+max(0,min(timeout,600));stable=None
    while True:
        safe_path(target)
        if target.is_file():
            size=target.stat().st_size
            if 0<size<=16*1024*1024 and stable==size:
                from pypdf import PdfReader
                try:
                    document=PdfReader(str(target),strict=True)
                    text=' '.join(page.extract_text() or '' for page in document.pages).upper()
                    valid=len(document.pages)==1 and all(word in text for word in EXPECTED)
                except Exception:valid=False
                if valid:
                    return {'status':'synthetic_ocr_confirmed','integrity':True,'text_layer':True,
                            'duration_seconds':round(clock()-start,2),'output_format':'PDF','automatic_capability':False}
            stable=size
        if clock()>=deadline:return {'status':'output_or_text_layer_not_confirmed','text_layer':False,'automatic_capability':False}
        wait(1)


def main(argv=None):
    parser=argparse.ArgumentParser(description='Isolated synthetic Hot Folder check, not a productive ABBYY automation')
    parser.add_argument('action',choices=('prepare','verify'))
    parser.add_argument('folder',help='private empty test folder outside the clone')
    parser.add_argument('--timeout',type=int,default=180)
    args=parser.parse_args(argv)
    try:
        result=prepare(args.folder) if args.action=='prepare' else verify(args.folder,args.timeout)
        print(json.dumps(result,ensure_ascii=False,indent=2))
        return 0 if result['status'] in {'prepared','synthetic_ocr_confirmed'} else 1
    except (OSError,ValueError,ConfigurationError):
        print('Check not completed. Check the isolated folder, permissions and preparation.',file=sys.stderr)
        return 1


if __name__=='__main__':raise SystemExit(main())
