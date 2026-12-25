"""Synthetic additions to the NAS filter test package (filter test 1.2.0).

Writes only synthetic files into ``08_erweiterung`` of the package folder and
merges their rows into TESTMATRIX.json. In an empty folder it starts a new
package with these files and its own TESTMATRIX.json.
scripts/test_package/build_filter_testpackage.py is a generated copy
for Spyder. Standard library only; runs in Spyder:

    python build_filter_testpackage.py "C:\\...\\Synology_Filter_Testpaket"

Why these files (live run 17.10.2026 with the existing package):
- the NAS did not index exposure, aperture, rating or description, and all
  three JPEGs got the same ISO and DPI value: new JPEGs carry standard EXIF
  (FNumber, ExposureTime, ISOSpeedRatings, X/YResolution, Rating), the same DPI
  in the JFIF header and XMP (xmp:Rating, dc:description);
- 22 of 28 files had the same modification date: every new file gets its own
  date, and ``--set-mtimes`` also restores the dates of the existing rows;
- text values avoid underscores so the index sees whole words.

Nothing is read from or written to the NAS. Copy the folder to the NAS (or let
Synology Drive sync it) and wait until Universal Search has indexed it.
"""

import argparse
import hashlib
import io
import json
import os
import struct
import sys
import zipfile
from datetime import datetime
from pathlib import Path

# 64 x 48 baseline JPEG, synthetic checkerboard, created for this package.
BASE_JPEG = (
    '/9j/4AAQSkZJRgABAQAAAQABAAD/2wBDAAYEBQYFBAYGBQYHBwYIChAKCgkJChQODwwQFxQYGBcUFhYaHSUfGhsjHBYWICwg'
    'IyYnKSopGR8tMC0oMCUoKSj/2wBDAQcHBwoIChMKChMoGhYaKCgoKCgoKCgoKCgoKCgoKCgoKCgoKCgoKCgoKCgoKCgoKCgo'
    'KCgoKCgoKCgoKCgoKCj/wAARCAAwAEADASIAAhEBAxEB/8QAHwAAAQUBAQEBAQEAAAAAAAAAAAECAwQFBgcICQoL/8QAtRAA'
    'AgEDAwIEAwUFBAQAAAF9AQIDAAQRBRIhMUEGE1FhByJxFDKBkaEII0KxwRVS0fAkM2JyggkKFhcYGRolJicoKSo0NTY3ODk6'
    'Q0RFRkdISUpTVFVWV1hZWmNkZWZnaGlqc3R1dnd4eXqDhIWGh4iJipKTlJWWl5iZmqKjpKWmp6ipqrKztLW2t7i5usLDxMXG'
    'x8jJytLT1NXW19jZ2uHi4+Tl5ufo6erx8vP09fb3+Pn6/8QAHwEAAwEBAQEBAQEBAQAAAAAAAAECAwQFBgcICQoL/8QAtREA'
    'AgECBAQDBAcFBAQAAQJ3AAECAxEEBSExBhJBUQdhcRMiMoEIFEKRobHBCSMzUvAVYnLRChYkNOEl8RcYGRomJygpKjU2Nzg5'
    'OkNERUZHSElKU1RVVldYWVpjZGVmZ2hpanN0dXZ3eHl6goOEhYaHiImKkpOUlZaXmJmaoqOkpaanqKmqsrO0tba3uLm6wsPE'
    'xcbHyMnK0tPU1dbX2Nna4uPk5ebn6Onq8vP09fb3+Pn6/9oADAMBAAIRAxEAPwDVqtRVmuL/AJHX9zk+d7/d2PQ/5E39/n+V'
    'rff3Cq1FWaP+R1/c5Pne/wB3YP8AkTf3+f5Wt9/cKrUVZo/5HX9zk+d7/d2D/kTf3+f5Wt9/cKrUVZo/5HX9zk+d7/d2D/kT'
    'f3+f5Wt9/cKrUVZo/wCR1/c5Pne/3dg/5E39/n+Vrff3Cq1FWaP+R1/c5Pne/wB3YP8AkTf3+f5Wt9/cKrUVZo/5HX9zk+d7'
    '/d2D/kTf3+f5Wt9/cKrUVZo/5HX9zk+d7/d2D/kTf3+f5Wt9/cKrUVZo/wCR1/c5Pne/3dg/5E39/n+Vrff3Cq1FWaP+R1/c'
    '5Pne/wB3YP8AkTf3+f5Wt9/cKrUVZo/5HX9zk+d7/d2D/kTf3+f5Wt9/cKrUVZo/5HX9zk+d7/d2D/kTf3+f5Wt9/c//2Q=='
)

FOLDER = "08_erweiterung"

PHOTOS = (
    dict(name="foto_iso100_f28_72dpi.jpg", make="Synotest Kamera Alpha", model="Modell Eins",
         iso=100, fnumber=(28, 10), exposure=(1, 125), dpi=72, rating=1,
         description="Synotest Beschreibung Bergsee", date="2019-03-01 09:00:00"),
    dict(name="foto_iso400_f56_150dpi.jpg", make="Synotest Kamera Alpha", model="Modell Zwei",
         iso=400, fnumber=(56, 10), exposure=(1, 30), dpi=150, rating=3,
         description="Synotest Beschreibung Hafen", date="2020-04-02 10:00:00"),
    dict(name="foto_iso1600_f11_300dpi.jpg", make="Synotest Kamera Beta", model="Modell Drei",
         iso=1600, fnumber=(110, 10), exposure=(1, 1000), dpi=300, rating=5,
         description="Synotest Beschreibung Waldweg", date="2021-05-03 11:00:00"),
)
# Metadata written into the test files: invented values, unchanged in every language.
DOCUMENTS = (
    {"name": "dokument_autor_kappa.docx", "title": "Synotest Jahresbericht Kappa",
         "author": "Synotest Autorin Kappa", "description": "Synotest Beschreibung Finanzen",
         "keywords": "Synotest, Bericht", "date": "2022-06-04 12:00:00"},
    {"name": "dokument_autor_lambda.docx", "title": "Synotest Protokoll Lambda",
         "author": "Synotest Autor Lambda", "description": "Synotest Beschreibung Technik",
         "keywords": "Synotest, Protokoll", "date": "2023-09-06 13:00:00"},
)
SONGS = (
    {"name": "musik_sommer_3s.mp3", "title": "Synotest Lied Sommer", "artist": "Synotest Band Sonne",
         "album": "Synotest Album Sommer", "genre": "Jazz", "composer": "Synotest Komponist Nord",
         "year": "2018", "comment": "Synotest Beschreibung Musik Sommer", "seconds": 3,
         "date": "2022-08-05 14:00:00"},
    {"name": "musik_winter_5s.mp3", "title": "Synotest Lied Winter", "artist": "Synotest Band Mond",
         "album": "Synotest Album Winter", "genre": "Blues", "composer": "Synotest Komponist Sued",
         "year": "2017", "comment": "Synotest Beschreibung Musik Winter", "seconds": 5,
         "date": "2023-10-07 15:00:00"},
)


def _tiff(entries):
    """Little-endian IFD bytes; entries: (tag, type, count, payload bytes)."""
    return entries


def exif_segment(photo):
    """APP1 Exif with IFD0 and Exif IFD in standard tags (TIFF little endian)."""
    ascii_ = lambda text: text.encode("ascii") + b"\0"
    stamp = photo["date"].replace("-", ":").encode() + b"\0"
    ifd0 = [
        (0x010E, 2, ascii_(photo["description"])),
        (0x010F, 2, ascii_(photo["make"])),
        (0x0110, 2, ascii_(photo["model"])),
        (0x011A, 5, struct.pack("<II", photo["dpi"], 1)),
        (0x011B, 5, struct.pack("<II", photo["dpi"], 1)),
        (0x0128, 3, struct.pack("<H", 2)),
        (0x0132, 2, stamp),
        (0x4746, 3, struct.pack("<H", photo["rating"])),
        (0x4749, 3, struct.pack("<H", {1: 1, 2: 25, 3: 50, 4: 75, 5: 99}[photo["rating"]])),
    ]
    import math

    numerator, denominator = photo["fnumber"]
    aperture_apex = round(2 * math.log2(numerator / denominator) * 1000)
    shutter_apex = round(-math.log2(photo["exposure"][0] / photo["exposure"][1]) * 1000)
    exif = [
        (0x829A, 5, struct.pack("<II", *photo["exposure"])),
        (0x829D, 5, struct.pack("<II", numerator, denominator)),
        (0x8827, 3, struct.pack("<H", photo["iso"])),
        (0x9003, 2, stamp),
        (0x9201, 10, struct.pack("<ii", shutter_apex, 1000)),
        (0x9202, 5, struct.pack("<II", aperture_apex, 1000)),
    ]
    sizes = {2: 1, 3: 2, 5: 8, 10: 8, 4: 4}

    def build(entries, offset, extra=None):
        entries = sorted(entries + ([extra] if extra else []), key=lambda e: e[0])
        head = struct.pack("<H", len(entries))
        data = b""
        table = b""
        data_start = offset + 2 + 12 * len(entries) + 4
        for tag, kind, payload in entries:
            count = len(payload) // sizes[kind] if kind != 2 else len(payload)
            if len(payload) <= 4:
                value = payload.ljust(4, b"\0")
            else:
                value = struct.pack("<I", data_start + len(data))
                data += payload + (b"\0" if len(payload) % 2 else b"")
            table += struct.pack("<HHI", tag, kind, count) + value
        return head + table + struct.pack("<I", 0) + data

    # IFD0 starts at 8; the Exif pointer value is filled in after sizing IFD0.
    probe = build(ifd0, 8, (0x8769, 4, struct.pack("<I", 0)))
    exif_offset = 8 + len(probe)
    ifd0_bytes = build(ifd0, 8, (0x8769, 4, struct.pack("<I", exif_offset)))
    exif_bytes = build(exif, exif_offset)
    tiff = b"II*\0" + struct.pack("<I", 8) + ifd0_bytes + exif_bytes
    body = b"Exif\0\0" + tiff
    return b"\xff\xe1" + struct.pack(">H", len(body) + 2) + body


def xmp_segment(photo):
    packet = (
        '<?xpacket begin="" id="W5M0MpCehiHzreSzNTczkc9d"?>'
        '<x:xmpmeta xmlns:x="adobe:ns:meta/"><rdf:RDF '
        'xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#">'
        '<rdf:Description rdf:about="" xmlns:xmp="http://ns.adobe.com/xap/1.0/" '
        'xmlns:dc="http://purl.org/dc/elements/1.1/">'
        f'<xmp:Rating>{photo["rating"]}</xmp:Rating>'
        f'<dc:description><rdf:Alt><rdf:li xml:lang="x-default">{photo["description"]}'
        "</rdf:li></rdf:Alt></dc:description>"
        "</rdf:Description></rdf:RDF></x:xmpmeta>"
        '<?xpacket end="w"?>'
    ).encode("utf-8")
    body = b"http://ns.adobe.com/xap/1.0/\0" + packet
    return b"\xff\xe1" + struct.pack(">H", len(body) + 2) + body


def jpeg(photo):
    import base64

    data = base64.b64decode("".join(BASE_JPEG))
    assert data[:4] == b"\xff\xd8\xff\xe0"
    app0_length = struct.unpack(">H", data[4:6])[0]
    rest = data[4 + app0_length :]
    jfif = b"JFIF\0\x01\x01\x01" + struct.pack(">HH", photo["dpi"], photo["dpi"]) + b"\0\0"
    app0 = b"\xff\xe0" + struct.pack(">H", len(jfif) + 2) + jfif
    return b"\xff\xd8" + app0 + exif_segment(photo) + xmp_segment(photo) + rest


def docx(document):
    from xml.sax.saxutils import escape

    created = document["date"].replace(" ", "T") + "Z"
    files = {
        "[Content_Types].xml": (
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
            '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
            '<Default Extension="xml" ContentType="application/xml"/>'
            '<Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/>'
            '<Override PartName="/docProps/core.xml" ContentType="application/vnd.openxmlformats-package.core-properties+xml"/>'
            "</Types>"
        ),
        "_rels/.rels": (
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="word/document.xml"/>'
            '<Relationship Id="rId2" Type="http://schemas.openxmlformats.org/package/2006/relationships/metadata/core-properties" Target="docProps/core.xml"/>'
            "</Relationships>"
        ),
        "word/document.xml": (
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
            f"<w:body><w:p><w:r><w:t>{escape(document['title'])} SYNOTEST_VOLL_TEXT_DOCX</w:t></w:r></w:p></w:body>"
            "</w:document>"
        ),
        "docProps/core.xml": (
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<cp:coreProperties xmlns:cp="http://schemas.openxmlformats.org/package/2006/metadata/core-properties" '
            'xmlns:dc="http://purl.org/dc/elements/1.1/" xmlns:dcterms="http://purl.org/dc/terms/" '
            'xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance">'
            f"<dc:title>{escape(document['title'])}</dc:title>"
            f"<dc:creator>{escape(document['author'])}</dc:creator>"
            f"<dc:description>{escape(document['description'])}</dc:description>"
            f"<cp:keywords>{escape(document['keywords'])}</cp:keywords>"
            f'<dcterms:created xsi:type="dcterms:W3CDTF">{created}</dcterms:created>'
            f'<dcterms:modified xsi:type="dcterms:W3CDTF">{created}</dcterms:modified>'
            "</cp:coreProperties>"
        ),
    }
    buffer = io.BytesIO()
    stamp = tuple(int(p) for p in document["date"].replace("-", " ").replace(":", " ").split()[:6])
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        for name, text in files.items():
            info = zipfile.ZipInfo(name, date_time=stamp)
            info.compress_type = zipfile.ZIP_DEFLATED
            archive.writestr(info, text)
    return buffer.getvalue()


def id3_frame(frame, text):
    payload = b"\x01" + "\ufeff".encode("utf-16-le") + text.encode("utf-16-le")
    return frame.encode("ascii") + struct.pack(">I", len(payload)) + b"\0\0" + payload


def mp3(song):
    frames = [
        id3_frame("TIT2", song["title"]),
        id3_frame("TPE1", song["artist"]),
        id3_frame("TALB", song["album"]),
        id3_frame("TCON", song["genre"]),
        id3_frame("TCOM", song["composer"]),
        id3_frame("TYER", song["year"]),
    ]
    comment = b"\x01deu" + "\ufeff".encode("utf-16-le") + b"\0\0" + "\ufeff".encode("utf-16-le") + song["comment"].encode("utf-16-le")
    frames.append(b"COMM" + struct.pack(">I", len(comment)) + b"\0\0" + comment)
    body = b"".join(frames)
    size = len(body)
    synchsafe = bytes(((size >> shift) & 0x7F) for shift in (21, 14, 7, 0))
    tag = b"ID3\x03\x00\x00" + synchsafe + body
    # MPEG-1 Layer III, 128 kbit/s, 44.1 kHz, joint stereo; silent frames.
    header = b"\xff\xfb\x90\x44"
    frame = header + b"\0" * (417 - len(header))
    count = round(song["seconds"] * 44100 / 1152)
    return tag + frame * count


def matrix_rows():
    rows = []
    for photo in PHOTOS:
        rows.append(
            dict(
                datei=f"{FOLDER}/{photo['name']}",
                gruppe="JPG-EXIF-STANDARD",
                zweck="Kamera, Modell, ISO, Blende, Belichtung, DPI, Bewertung, Beschreibung (EXIF und XMP)",
                erwartete_metadaten=(
                    f"Make={photo['make']}; Model={photo['model']}; ISO={photo['iso']}; "
                    f"Aperture=f/{photo['fnumber'][0] / photo['fnumber'][1]:.1f}; "
                    f"Exposure={photo['exposure'][0]}/{photo['exposure'][1]} s; DPI={photo['dpi']}; "
                    f"Rating={photo['rating']}; Description={photo['description']}"
                ),
                dateisystem_mtime=photo["date"],
                content=jpeg(photo),
            )
        )
    for document in DOCUMENTS:
        rows.append(
            dict(
                datei=f"{FOLDER}/{document['name']}",
                gruppe="DOCX-CORE",
                zweck="Titel, Autor, Beschreibung mit eigenem Datum (ODER Datum/Text)",
                erwartete_metadaten=(
                    f"Title={document['title']}; Author={document['author']}; "
                    f"Description={document['description']}"
                ),
                dateisystem_mtime=document["date"],
                content=docx(document),
            )
        )
    for song in SONGS:
        rows.append(
            dict(
                datei=f"{FOLDER}/{song['name']}",
                gruppe="MP3-ID3-KOMMENTAR",
                zweck="Album aus ganzen Wörtern, Genre, Komponist, Jahr, Kommentar als Beschreibung",
                erwartete_metadaten=(
                    f"Title={song['title']}; Artist={song['artist']}; Album={song['album']}; "
                    f"Genre={song['genre']}; Composer={song['composer']}; Year={song['year']}; "
                    f"Description={song['comment']}"
                ),
                dateisystem_mtime=song["date"],
                content=mp3(song),
            )
        )
    return rows


def set_mtime(path, text):
    stamp = datetime.strptime(text, "%Y-%m-%d %H:%M:%S").timestamp()
    os.utime(path, (stamp, stamp))


def _open_matrix(root, create):
    """Path and rows of the matrix; with ``create`` an empty folder gets a new one."""
    matrix_path = root / "TESTMATRIX.json"
    if not matrix_path.is_file():
        if not create:
            raise SystemExit(
                f"There is no TESTMATRIX.json in {root}. Choose the main folder of the test package "
                "(the folder that holds TESTMATRIX.json and 01_dokumente)."
            )
        if root.exists() and any(root.iterdir()):
            raise SystemExit(
                f"{root} is not empty and holds no TESTMATRIX.json. Choose an empty folder "
                "or the main folder of an existing test package."
            )
        root.mkdir(parents=True, exist_ok=True)
        matrix_path.write_text("[]\n", encoding="utf-8")
    rows = json.loads(matrix_path.read_text(encoding="utf-8"))
    if not isinstance(rows, list):
        raise SystemExit("TESTMATRIX.json is not a list.")
    return matrix_path, rows


def _write_file(root, row):
    """Write the file of a new row and return the row with its size and checksum."""
    content = row.pop("content")
    target = root / row["datei"]
    target.write_bytes(content)
    set_mtime(target, row["dateisystem_mtime"])
    return row | {"bytes": len(content), "sha256": hashlib.sha256(content).hexdigest()}


def _restore_mtimes(root, rows):
    restored = 0
    for row in rows:
        target = root / row["datei"]
        if row.get("dateisystem_mtime") and target.is_file():
            set_mtime(target, row["dateisystem_mtime"])
            restored += 1
    return restored


def build(root, *, set_existing_mtimes=True, create=False):
    """Extend the package in ``root``; with ``create`` start one in an empty folder."""
    root = Path(root)
    matrix_path, rows = _open_matrix(root, create)
    original = [
        row for row in rows
        if isinstance(row, dict) and not str(row.get("datei", "")).startswith(FOLDER + "/")
    ]
    present = sum((root / row["datei"]).is_file() for row in original if row.get("datei"))
    if original and present * 2 < len(original):
        raise SystemExit(
            f"Only {present} of {len(original)} files of the matrix are below {root}. "
            "Wrong folder? Choose the main folder of the test package."
        )
    new = matrix_rows()
    names = {row["datei"] for row in new}
    rows = [row for row in rows if row.get("datei") not in names]
    (root / FOLDER).mkdir(parents=True, exist_ok=True)
    rows.extend(_write_file(root, row) for row in new)
    restored = _restore_mtimes(root, rows) if set_existing_mtimes else 0
    backup = matrix_path.with_name("TESTMATRIX.vor-1.2.0.json")
    if original and matrix_path.exists() and not backup.exists():
        backup.write_bytes(matrix_path.read_bytes())
    matrix_path.write_text(json.dumps(rows, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return len(new), len(rows), restored


# Developer tool (not part of the app window): English only.
PICKER_TITLE = "Folder of the test package (with TESTMATRIX.json)"


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("package", nargs="?", help="folder with TESTMATRIX.json")
    parser.add_argument("--keep-mtimes", action="store_true", help="do not set the date of existing files")
    args = parser.parse_args(argv)
    folder = args.package
    if not folder:
        try:
            from tkinter import Tk, filedialog

            window = Tk()
            window.withdraw()
            folder = filedialog.askdirectory(title=PICKER_TITLE)
            window.destroy()
        except Exception:
            folder = ""
    if not folder:
        print("No folder chosen.")
        return 1
    added, total, restored = build(folder, set_existing_mtimes=not args.keep_mtimes)
    print(f"{added} files written to {FOLDER}, matrix now {total} rows, "
          f"date set on {restored} files. Backup: TESTMATRIX.vor-1.2.0.json")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:] if "ipykernel" not in sys.modules else []))
