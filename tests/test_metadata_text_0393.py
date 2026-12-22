import io,unittest
from pypdf import PdfWriter
from pypdf.generic import NameObject,ByteStringObject,DecodedStreamObject
from document_search.i18n import using_region
from document_search.preview.pdf_metadata import decode_text,read_metadata

class MetadataTextTests(unittest.TestCase):
 def test_bom_and_pdfdoc_and_unmarked_utf8(self):
  text='für Größe €'
  for raw in (b'\xfe\xff'+text.encode('utf-16-be'),b'\xef\xbb\xbf'+text.encode(),text.encode(),b'f\xfcr Gr\xf6\xdfe \xa0'):
   with self.subTest(raw=raw):self.assertEqual(decode_text(raw),text)
  self.assertEqual(decode_text('Labor fÃ¼r'),'Labor für');self.assertEqual(decode_text('bereits für €'),'bereits für €')
 def test_xmp_precedes_info_and_actual_info_bytes_are_decoded(self):
  writer=PdfWriter();writer.add_blank_page(595,842);writer._info.get_object()[NameObject('/Title')]=ByteStringObject('für Größe €'.encode())
  out=io.BytesIO();writer.write(out);self.assertIn(('Titel','für Größe €'),read_metadata(out.getvalue()))
  metadata=DecodedStreamObject();metadata.set_data(b'<x:xmpmeta xmlns:x="adobe:ns:meta/"><rdf:RDF xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#"><rdf:Description xmlns:dc="http://purl.org/dc/elements/1.1/"><dc:title><rdf:Alt><rdf:li xml:lang="x-default">XMP f\xc3\xbcr Gr\xc3\xb6\xc3\x9fe \xe2\x82\xac</rdf:li></rdf:Alt></dc:title></rdf:Description></rdf:RDF></x:xmpmeta>');metadata[NameObject('/Type')]=NameObject('/Metadata');metadata[NameObject('/Subtype')]=NameObject('/XML');writer._root_object[NameObject('/Metadata')]=writer._add_object(metadata);out=io.BytesIO();writer.write(out);self.assertIn(('Titel','XMP für Größe €'),read_metadata(out.getvalue()))
 def test_default_recursion_and_german_zero_size(self):
  self.enterContext(using_region("de_DE"))
  from document_search.config.settings import Config
  from document_search.formatting import megabytes
  self.assertTrue(Config().external_ocr_recursive);self.assertTrue(Config.from_settings({}).external_ocr_recursive);self.assertFalse(Config.from_settings({'external_ocr_recursive':False}).external_ocr_recursive);self.assertEqual(megabytes(0),'0,0 MB');self.assertEqual(megabytes(1234500),'1,2 MB')

if __name__=='__main__':unittest.main()
