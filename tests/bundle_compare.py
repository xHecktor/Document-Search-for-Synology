"""Compare generated Spyder files independent of the zlib build.

Python 3.14 on Windows ships zlib-ng, whose compressed bytes differ from classic
zlib for the same input. The embedded sources are what matters, so payload
blocks are replaced by the SHA-256 of their decompressed content.
"""

import ast
import base64
import hashlib
import re
import zlib

BLOCK = re.compile(r"\(\n((?:    '[^'\n]*'\n)+)\)")


def comparable(text):
    def replace(match):
        payload = "".join(ast.literal_eval(line.strip()) for line in match.group(1).splitlines())
        try:
            raw = zlib.decompress(base64.b85decode(payload))
        except (ValueError, zlib.error):
            return match.group(0)
        return "(<payload sha256 " + hashlib.sha256(raw).hexdigest() + ">)"

    return BLOCK.sub(replace, text)
