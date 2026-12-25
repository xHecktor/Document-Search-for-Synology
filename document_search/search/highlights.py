"""Safe marked snippets; NAS markup is converted to escaped local presentation."""

from html.parser import HTMLParser
import re

START = "3dd2fc93591338387e3f9e8f06fe0e34"
END = "92e78cb96015fb30b3d910376e32825d"


class _Plain(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts = []

    def handle_data(self, data):
        self.parts.append(data)


def plain_snippet(text):
    parser = _Plain()
    parser.feed(text.replace(START, "").replace(END, ""))
    return "".join(parser.parts)


def snippet_parts(text):
    """Plain text and server highlight boundaries, with no NAS markup left."""
    marked = False
    parts = []
    for piece in re.split('(' + START + '|' + END + '|<em>|</em>)', text):
        if piece in (START, '<em>'):
            marked = True
        elif piece in (END, '</em>'):
            marked = False
        else:
            clean = plain_snippet(piece)
            if clean:
                parts.append((clean, marked))
    return tuple(parts)
