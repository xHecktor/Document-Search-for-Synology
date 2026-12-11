"""CI-only verified official German model; never a runtime document download."""

import hashlib
import os
from pathlib import Path
import re
import shutil
import subprocess
import urllib.request

URL = "https://raw.githubusercontent.com/tesseract-ocr/tessdata_fast/87416418657359cb625c412a48b6e1d6d41c29bd/deu.traineddata"
SHA256 = "19d219bbb6672c869d20a9636c6816a81eb9a71796cb93ebe0cb1530e2cdb22d"
MAX_BYTES = 4 * 1024 * 1024


def locate_model_directory():
    # Chocolatey can expose a shim instead of the real executable. Its sibling
    # tessdata directory is then unrelated to the actual model directory.
    executable = shutil.which("tesseract")
    if not executable:
        for key in ("ProgramFiles", "ProgramFiles(x86)"):
            candidate = Path(os.environ.get(key, "")) / "Tesseract-OCR/tesseract.exe"
            if candidate.is_file():
                executable = str(candidate)
                break
    if not executable:
        raise ValueError("Tesseract executable missing; refresh Windows PATH after installation")
    result = subprocess.run([executable, "--list-langs"], capture_output=True,
                            text=True, encoding="utf-8", errors="replace", timeout=20, check=True)
    match = re.search(r'List of available languages in "([^"\r\n]+)"', result.stdout + result.stderr)
    if not match or not Path(match[1]).is_dir():
        raise ValueError("Tesseract did not report an existing model directory")
    return executable, Path(match[1])


def main():
    executable, root = locate_model_directory()
    with urllib.request.urlopen(URL, timeout=60) as response:
        data = response.read(MAX_BYTES + 1)
    if len(data) > MAX_BYTES or hashlib.sha256(data).hexdigest() != SHA256:
        raise ValueError("German model checksum mismatch")
    (root / "deu.traineddata").write_bytes(data)
    # Subsequent GitHub steps must use the same executable and model directory.
    for key, value in (("GITHUB_PATH", str(Path(executable).parent)),
                       ("GITHUB_ENV", "TESSDATA_PREFIX=" + str(root))):
        if os.environ.get(key):
            with Path(os.environ[key]).open("a", encoding="utf-8") as output:
                output.write(value + "\n")
    print("Official German OCR model verified and installed for isolated Windows CI.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
