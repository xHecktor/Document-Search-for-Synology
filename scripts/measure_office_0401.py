"""Uncached conversion of five reproducible synthetic Word files."""
import sys,os,argparse,io,zipfile,threading,time,json,tempfile,hashlib,subprocess
from pathlib import Path
from unittest.mock import patch
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from document_search.preview import office

def synthetic(index):
    out=io.BytesIO()
    with zipfile.ZipFile(out,'w',compression=zipfile.ZIP_STORED) as archive:
        archive.writestr('[Content_Types].xml','<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"><Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/><Default Extension="xml" ContentType="application/xml"/><Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/></Types>')
        archive.writestr('_rels/.rels','<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="word/document.xml"/></Relationships>')
        archive.writestr('word/document.xml','<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"><w:body>'+''.join('<w:p><w:r><w:t>Synthetic example '+str(index)+' '+str(n)+' '+('sample words '*35)+'</w:t></w:r></w:p>' for n in range(18))+'</w:body></w:document>')
        archive.writestr('docProps/synthetic-padding.txt','x'*124000)
    return out.getvalue()

def main():
    parser=argparse.ArgumentParser();parser.add_argument('--executable',type=Path,required=True);parser.add_argument('--output',type=Path,required=True);args=parser.parse_args()
    events=[];wall=[];pages=[]
    with tempfile.TemporaryDirectory(prefix='sds-office-measure-') as tmp,patch.object(office,'data_root',return_value=Path(tmp)),patch('document_search.diagnostics.event',side_effect=lambda name,**kw:events.append(dict(event=name,**kw))):
        for index in range(5):
            start=time.perf_counter();pdf=office._convert_pdf(synthetic(index),'.docx',args.executable,threading.Event(),use_cache=False)
            from pypdf import PdfReader
            pages.append(len(PdfReader(io.BytesIO(pdf)).pages));assert pages[-1]>0;wall.append(round((time.perf_counter()-start)*1000,2))
        try:
            from document_search.preview.office_service import shutdown
            shutdown()
        except ImportError:pass
    digest=hashlib.sha256()
    for path in sorted([ROOT/'main.py',*(ROOT/'document_search').rglob('*.py')]):digest.update(path.relative_to(ROOT).as_posix().encode()+b'\0'+path.read_bytes())
    result=dict(source_commit=subprocess.check_output(['git','rev-parse','HEAD'],text=True).strip(),source_sha256=digest.hexdigest(),version=office.office_version(str(args.executable)),synthetic_bytes=len(synthetic(0)),wall_ms=wall,pages=pages,office_convert=[e for e in events if e['event']=='office_convert'],scenario='Five distinct synthetic DOCX documents, 18 paragraphs, synthetic unused package padding to approximately 134 KB, uncached. Linux, locally unpacked Debian LibreOffice; no Windows performance claim.')
    args.output.parent.mkdir(parents=True,exist_ok=True);args.output.write_text(json.dumps(result,indent=2)+'\n');print(json.dumps(result,indent=2))
if __name__=='__main__':main()
