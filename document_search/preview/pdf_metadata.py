"""PDF Info/XMP text decoding, without returning parser objects or logging content."""
import io
from pypdf.generic import decode_pdfdocencoding

def repair_utf8(value):
 try:
  repaired=value.encode('latin-1').decode('utf-8')
  return repaired if any(ord(char)>127 for char in repaired) else value
 except (UnicodeError,AttributeError):return value

def decode_text(value):
 if not isinstance(value,(bytes,bytearray)):
  try:raw=value.original_bytes
  except (AttributeError,UnicodeError):return repair_utf8(str(value))
 else:raw=bytes(value)
 if raw.startswith((b'\xfe\xff',b'\xff\xfe')):return raw.decode('utf-16')
 if raw.startswith(b'\xef\xbb\xbf'):return raw.decode('utf-8-sig')
 try:decoded=decode_pdfdocencoding(raw)
 except UnicodeError:decoded=raw.decode("latin-1")
 # Some producers put unmarked UTF-8 bytes into the Info dictionary.
 # Require a complete, losslessly reversible UTF-8 sequence with multibyte text.
 try:
  utf8=raw.decode('utf-8')
  if utf8.encode('utf-8')==raw and any(ord(char)>127 for char in utf8):return utf8
 except UnicodeError:pass
 return repair_utf8(decoded)

def read_metadata(data):
 from pypdf import PdfReader
 reader=PdfReader(io.BytesIO(data));info=reader.metadata or {};result={}
 for key,label in (('/Title','Title'),('/Author','Author'),('/Subject','Subject'),('/Keywords','Keywords'),('/Creator','Application'),('/Producer','PDF producer')):
  value=info.get(key)
  if value is not None:result[label]=decode_text(value)
 xmp=reader.xmp_metadata
 if xmp:
  for attr,label in (('dc_title','Title'),('dc_creator','Author'),('dc_description','Subject'),('pdf_keywords','Keywords'),('xmp_creator_tool','Application'),('pdf_producer','PDF producer')):
   value=getattr(xmp,attr,None)
   if isinstance(value,dict):value=value.get('x-default') or next(iter(value.values()),'')
   if isinstance(value,list):value=', '.join(decode_text(item) for item in value)
   if value:result[label]=decode_text(value)
 return tuple(result.items())
