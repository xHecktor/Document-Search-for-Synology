"""One isolated PDF parser job; writes only inspection metadata to a private file."""
import json
import os
from pathlib import Path
from .analyzer import analyze, PdfResult
from .resource_limit import limit_memory


def run_job(job,output):
    import sys
    job_data = json.loads(Path(job).read_text(encoding='utf-8'))
    path = job_data['path']
    if not limit_memory():
        result = PdfResult(path,"uncheckable",reason="Der Speichergrenzwert des Prüfprozesses konnte nicht gesetzt werden.")
    else:
        payload = sys.stdin.buffer.read(16384)
        password = json.loads(payload).get("password") if payload else None
        result = analyze(path, password=password)
        target = job_data.get("prepare_output")
        allowed = (not result.restricted or job_data.get("allow_restricted")) and (not result.signed or job_data.get("allow_signed"))
        if target and result.status != "uncheckable" and allowed:
            try:
                from pypdf import PdfReader, PdfWriter
                reader = PdfReader(path, strict=True)
                if reader.is_encrypted:
                    if not reader.decrypt(password or ""):
                        raise ValueError()
                writer = PdfWriter(clone_from=reader)
                if job_data.get('flatten_pages'):
                    from .special import flatten_forms
                    flatten_forms(reader, writer, set(job_data['flatten_pages']))
                # Signatures are explicitly invalidated by a confirmed OCR job.
                # The source and its backup retain their exact bytes.
                with open(target, "xb") as stream:
                    writer.write(stream)
            except Exception:
                result = PdfResult(path, "uncheckable", reason="Autorisierte PDF-Vorbereitung fehlgeschlagen.")
        password = None
    Path(output).write_text(json.dumps(result.to_dict(),ensure_ascii=False),encoding='utf-8')
    return 0


if __name__=='__main__':
    import sys
    raise SystemExit(run_job(sys.argv[1],sys.argv[2]))
