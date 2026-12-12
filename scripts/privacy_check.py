"""Privacy guard for the public repository: fails when a file may contain private data.

Usage:
    python scripts/privacy_check.py [ROOT] [--add-words]

Checks every tracked file under ROOT (``git ls-files``; without git every file):

1. General patterns: e-mail addresses, private IPv4 and other IPv4 used as an address (after ://, @,
   a UNC prefix, "host" or "ip", or before a port) outside documentation ranges, Windows user
   folders, UNC paths, home-network host names, access keys, passwords with a value. Reserved
   example values pass: ``*.example`` / ``*.invalid`` hosts, 192.0.2.0/24, 198.51.100.0/24,
   203.0.113.0/24, ``C:\\Users\\example``, ``@example.com``, UNC paths and passwords containing
   "example".
2. Private terms from the environment variable ``SDS_PRIVATE_BEGRIFFE`` (lines or ";", or one line
   "base64:<data>" with the base64-encoded list), case-insensitive,
   whole words only. Used by CI with a secret; the term itself is never printed.
3. Metadata in binary files: text chunks and EXIF in PNG, EXIF in JPEG, author in PDF and Office files.
4. Vocabulary of test data: every word (three letters or more) in strings of tests, test-run modules,
   demo data and fixtures must be listed in ``tests/testwoerter.txt`` (ordinary words) or
   ``tests/erfunden.txt`` (invented names, places, companies, files, folders, hosts, users). A new word
   therefore shows up in the diff of the pull request that introduces it. ``--add-words`` appends new
   words to ``tests/testwoerter.txt``; invented names belong in ``tests/erfunden.txt`` instead.

Output: one line per finding, ``path:line: kind`` (for vocabulary also the word, which is in the
public diff anyway). Exit code 1 when anything was found.
"""
import base64
import io
import os
import re
import subprocess
import sys
import tokenize
import zipfile
from pathlib import Path

ALLOWED_MAILS = ("noreply@anthropic.com", "noreply@github.com", "@example.com", "@example.org",
                 "@example.net", "@users.noreply.github.com", ".invalid", ".example")
PATTERNS = {
    "email": re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}"),
    "ipv4": re.compile(r"(?<![\d.])(?:(?:25[0-5]|2[0-4]\d|1?\d?\d)\.){3}(?:25[0-5]|2[0-4]\d|1?\d?\d)(?![\d.])"),
    "user_folder": re.compile(r"(?i)[a-z]:[\\/]+(?:users|benutzer)[\\/]+([^\\/\s\"'<>%`,]+)"),
    "unc": re.compile(r"\\\\(?:\\\\)?([A-Za-z0-9][A-Za-z0-9_.-]{2,})\\\\+[A-Za-z0-9$]"),
    "home_network": re.compile(r"(?i)\b[a-z0-9-]+\.(?:local|lan|fritz\.box|synology\.me|myds\.me|"
                               r"diskstation\.me|i234\.me|myqnapcloud\.com)(?![\w(.])|quickconnect\.to/[a-z0-9-]+"),
    "access_key": re.compile(r"ghp_[A-Za-z0-9]{30,}|github_pat_[A-Za-z0-9_]{30,}|sk-[A-Za-z0-9_-]{30,}|"
                             r"AKIA[0-9A-Z]{16}|-----BEGIN [A-Z ]*PRIVATE KEY-----"),
    "password": re.compile(r"(?i)(?:password|passwort|passwd|kennwort)[\"']?\s*[:=]\s*[\"'][^\"'\s]{4,}[\"']"),
}
PLACEHOLDER_USERS = {"<name>", "<benutzer>", "<user>", "user", "username", "name", "benutzer", "runneradmin",
                     "public", "default", "example", "beispiel", "…", "...", "x", "you", "me", "%username%"}
DOC_NETWORKS = ("127.", "0.0.0.0", "255.", "192.0.2.", "198.51.100.", "203.0.113.")
PRIVATE_NETWORK = re.compile(r"^(?:10\.|192\.168\.|172\.(?:1[6-9]|2\d|3[01])\.|169\.254\.|100\.(?:6[4-9]|[7-9]\d|1[01]\d|12[0-7])\.)")
ADDRESS_CONTEXT = re.compile(r"(?:://|\\\\|@|host\W{0,3}|ip\W{0,3})$", re.I)
ENV_TERMS = "SDS_PRIVATE_BEGRIFFE"
TEXT_SUFFIXES = {".py", ".pyw", ".md", ".txt", ".json", ".toml", ".ini", ".cfg", ".yml", ".yaml", ".ps1",
                 ".cmd", ".bat", ".iss", ".html", ".css", ".js", ".qml", ".csv", ".xml", ".svg", ".gitignore",
                 ".gitattributes", ".lock", ""}
SKIP_PREFIXES = ("licenses/", "vendor/", "tests/test_privacy_check.py")  # the guard's own test holds samples
VOCABULARY_FILES = ("tests/testwoerter.txt", "tests/erfunden.txt")
WORD = re.compile(r"[A-Za-zÄÖÜäöüß]{3,}")
STRING_TOKENS = {tokenize.STRING} | {t for t in (getattr(tokenize, "FSTRING_MIDDLE", None),) if t}
COMMENT_TOKENS = STRING_TOKENS | {tokenize.COMMENT}


def tracked_files(root):
    try:
        out = subprocess.run(["git", "-C", str(root), "ls-files", "-z"], capture_output=True, check=True).stdout
        return [p for p in out.decode("utf-8").split("\0") if p]
    except (OSError, subprocess.CalledProcessError):
        return sorted(str(p.relative_to(root)).replace("\\", "/") for p in root.rglob("*")
                      if p.is_file() and ".git" not in p.parts)


def is_test_data(path):
    """Files whose strings are test data (names, places, files), not program text."""
    name = path.rsplit("/", 1)[-1]
    return (path.startswith(("tests/", "scripts/testlauf/", "document_search/testlauf/"))
            or (path.startswith("document_search/") and name.startswith("testlauf") and path.endswith(".py"))
            or path in ("document_search/ui/demo.py", "document_search/ui/kit/gallery.py",
                        "scripts/github_bilder.py")) and path not in VOCABULARY_FILES


def python_spans(text, kinds):
    """(line, start column, end line, end column) of string or comment tokens; None if not parseable."""
    try:
        return [(*t.start, *t.end) for t in tokenize.generate_tokens(io.StringIO(text).readline) if t.type in kinds]
    except (SyntaxError, tokenize.TokenError, IndentationError):
        return None


def span_texts(text, spans):
    """Yield (line number, text) for each line covered by the token spans."""
    lines = text.split("\n")
    for row, col, end_row, end_col in spans:
        for number in range(row, end_row + 1):
            line = lines[number - 1]
            yield number, line[col if number == row else 0:end_col if number == end_row else None]


def in_spans(spans, row, col):
    return any((r, c) <= (row, col) < (er, ec) for r, c, er, ec in spans)


def pattern_findings(text, python=False):
    spans = python_spans(text, COMMENT_TOKENS) if python else None
    for number, line in enumerate(text.split("\n"), 1):
        for kind, pattern in PATTERNS.items():
            for match in pattern.finditer(line):
                value = match.group(0)
                lower = value.lower()
                if kind == "home_network" and spans is not None and not in_spans(spans, number, match.start()):
                    continue
                if kind == "email" and any(allowed in lower for allowed in ALLOWED_MAILS):
                    continue
                if kind == "ipv4" and (value.startswith(DOC_NETWORKS) or not (
                        PRIVATE_NETWORK.match(value) or ADDRESS_CONTEXT.search(line[:match.start()])
                        or line[match.end():match.end() + 1] == ":")):
                    continue  # documentation range, or a version number rather than an address
                if kind == "user_folder" and match.group(1).lower() in PLACEHOLDER_USERS:
                    continue
                if kind == "unc" and (match.group(1).startswith(DOC_NETWORKS) or line[match.start() - 1:match.start()] == ":"):
                    continue  # documentation address, or a drive path with doubled backslashes (JSON)
                if kind in ("unc", "password") and ("example" in lower or ".invalid" in lower):
                    continue
                yield number, kind


def term_source():
    """Term list from the environment. A value "base64:<data>" holds the list base64-encoded on one line,
    so GitHub masks only that line in public logs instead of every single term wherever it appears."""
    value = os.environ.get(ENV_TERMS, "").strip()
    if value.startswith("base64:"):
        return base64.b64decode(value[len("base64:"):]).decode("utf-8-sig")
    return value


def private_terms():
    raw = re.split(r"[;\n]", term_source())
    terms = sorted({t.strip().lower() for t in raw if t.strip() and not t.strip().startswith("#")})
    letters = "a-z0-9äöüß"
    return [re.compile(rf"(?<![{letters}]){re.escape(t)}(?![{letters}])") for t in terms]


def term_findings(text, terms):
    if not terms:
        return
    for number, line in enumerate(text.lower().split("\n"), 1):
        if any(term.search(line) for term in terms):
            yield number, "private_term"


def metadata_findings(path, data):
    suffix = path.rsplit(".", 1)[-1].lower() if "." in path else ""
    if suffix == "png" and data.startswith(b"\x89PNG"):
        pos = 8
        while pos + 8 <= len(data):
            length = int.from_bytes(data[pos:pos + 4], "big")
            if data[pos + 4:pos + 8] in (b"tEXt", b"iTXt", b"zTXt", b"eXIf"):
                return ["metadata"]
            pos += 12 + length
    elif suffix in ("jpg", "jpeg") and b"Exif\0\0" in data[:65536]:
        return ["metadata"]
    elif suffix == "pdf" and re.search(rb"/(?:Author|Creator)\s*\((?!\))", data):
        return ["metadata"]
    elif suffix in ("docx", "xlsx", "pptx", "odt", "ods"):
        try:
            with zipfile.ZipFile(io.BytesIO(data)) as archive:
                for name in ("docProps/core.xml", "meta.xml"):
                    if name in archive.namelist() and re.search(
                            rb"<(?:dc:creator|cp:lastModifiedBy|meta:initial-creator)>[^<]+<",
                            archive.read(name)):
                        return ["metadata"]
        except zipfile.BadZipFile:
            pass
    return []


def code_identifiers(root, files):
    names = set()
    for path in files:
        if path.endswith(".py"):
            try:
                text = (root / path).read_text(encoding="utf-8")
                names.update(t.string.lower() for t in tokenize.generate_tokens(io.StringIO(text).readline)
                             if t.type == tokenize.NAME)
            except (OSError, UnicodeDecodeError, SyntaxError, tokenize.TokenError, IndentationError):
                pass
    return names


def load_vocabulary(root):
    words = set()
    for name in VOCABULARY_FILES:
        path = root / name
        if path.exists():
            words.update(w.strip().lower() for w in path.read_text(encoding="utf-8").splitlines()
                         if w.strip() and not w.startswith("#"))
    return words


def data_words(path, text):
    """(line, word) pairs of test data in a file: strings in Python, every word elsewhere."""
    if path.endswith(".py"):
        spans = python_spans(text, STRING_TOKENS)
        pieces = span_texts(text, spans) if spans is not None else enumerate(text.split("\n"), 1)
    else:
        pieces = enumerate(text.split("\n"), 1)
    for number, piece in pieces:
        for word in WORD.findall(piece):
            yield number, word.lower()


def check(root, add_words=False):
    root = Path(root)
    files = [f for f in tracked_files(root) if not f.startswith(SKIP_PREFIXES)]
    terms = private_terms()
    known = load_vocabulary(root)
    identifiers = None
    findings, new_words = [], {}
    for path in files:
        try:
            data = (root / path).read_bytes()
        except OSError:
            continue
        suffix = Path(path).suffix.lower()
        if b"\0" in data[:8000] or suffix not in TEXT_SUFFIXES:
            findings += [(path, 0, kind) for kind in metadata_findings(path, data)]
            continue
        text = data.decode("utf-8", "replace")
        python = suffix in (".py", ".pyw")
        findings += [(path, n, k) for n, k in pattern_findings(text, python)]
        findings += [(path, n, k) for n, k in term_findings(text, terms)]
        if is_test_data(path) and suffix in (".py", ".json", ".txt", ".csv", ".md"):
            if identifiers is None:
                identifiers = code_identifiers(root, files)
            for number, word in data_words(path, text):
                if word not in known and word not in identifiers:
                    new_words.setdefault(word, (path, number))
    if add_words and new_words:
        target = root / VOCABULARY_FILES[0]
        old = target.read_text(encoding="utf-8").splitlines() if target.exists() else []
        target.write_text("\n".join(sorted(set(old) | set(new_words))) + "\n", encoding="utf-8")
        new_words = {}
    findings += [(path, number, f"new_word {word}") for word, (path, number) in sorted(new_words.items())]
    return findings


def main(argv):
    add = "--add-words" in argv
    args = [a for a in argv if a != "--add-words"]
    root = Path(args[0]) if args else Path(__file__).resolve().parents[1]
    findings = check(root, add_words=add)
    for path, number, kind in sorted(findings):
        print(f"{path}:{number}: {kind}")
    if findings:
        print(f"{len(findings)} finding(s). Replace private values with reserved example values; "
              "add invented names to tests/erfunden.txt, ordinary words via --add-words.", file=sys.stderr)
    return 1 if findings else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
