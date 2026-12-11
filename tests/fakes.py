from contextlib import nullcontext


class MemoryStore:
    """Test-only store; never used by production code."""

    def __init__(self):
        self.values = {}

    def read(self, key):
        return self.values.get(key)

    def write(self, key, value):
        self.values[key] = value

    def delete(self, key):
        self.values.pop(key, None)

    def lock(self, namespace, *, timeout_ms=0):
        return nullcontext()


def searchable_pdf():
    """Own portable PDF fixture: font encoding/text independent of host GUI fonts."""
    content = b'BT /F1 18 Tf 72 720 Td (Urlaub Mueller) Tj 0 -30 Td (Urlaub Beispielland) Tj ET'
    objects = [
        b'<< /Type /Catalog /Pages 2 0 R >>',
        b'<< /Type /Pages /Kids [3 0 R] /Count 1 >>',
        b'<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Resources << /Font << /F1 4 0 R >> >> /Contents 5 0 R >>',
        b'<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding /WinAnsiEncoding >>',
        b'<< /Length ' + str(len(content)).encode('ascii') + b' >>\nstream\n' + content + b'\nendstream',
    ]
    pdf = b'%PDF-1.4\n'; offsets = [0]
    for index, value in enumerate(objects, 1):
        offsets.append(len(pdf)); pdf += str(index).encode('ascii') + b' 0 obj\n' + value + b'\nendobj\n'
    xref = len(pdf)
    pdf += b'xref\n0 6\n0000000000 65535 f \n'
    pdf += b''.join(f'{offset:010d} 00000 n \n'.encode('ascii') for offset in offsets[1:])
    return pdf + b'trailer\n<< /Size 6 /Root 1 0 R >>\nstartxref\n' + str(xref).encode('ascii') + b'\n%%EOF\n'


class FakeToolCatalog:
    """Static optional-tool data, never host discovery or a package-manager call."""
    factories={}

    def quick_info(self,identifier):
        from document_search.external_tools import ToolInfo
        return ToolInfo(identifier,status='Synthetisch nicht geprüft')

    def info(self,identifier,event):
        return self.quick_info(identifier)
