"""Prepare provider descriptions as plain text for the catalog and its readers."""

import re
from html.parser import HTMLParser

BLOCKS = {"address", "blockquote", "br", "div", "h1", "h2", "h3", "hr", "li", "ol", "p", "section", "ul"}
HIDDEN = {"script", "style", "template", "noscript"}
NOTE_LABEL = r"(?:sources?|(?:synopsis )?credits?|(?:broadcast |production |release |editorial )?notes?|broadcast information)"
NOTE_START = re.compile(rf"^[\[(]?\s*{NOTE_LABEL}\s*:", re.IGNORECASE)
SOURCE_END = re.compile(
    rf"(?:^|\s+)(\(\s*source\s*:[^)]*\)|\[\s*source\s*:[^\]]*\])(?:\s+({NOTE_LABEL}\s*:.*))?$",
    re.IGNORECASE,
)


class TextBlocks(HTMLParser):
    def __init__(self):
        super().__init__()
        self.parts = []
        self.hidden = None

    def handle_starttag(self, tag, attrs):
        if self.hidden is None:
            if tag in HIDDEN:
                self.hidden = tag
            elif tag in BLOCKS:
                self.parts.append("\n")

    def handle_endtag(self, tag):
        if self.hidden == tag:
            self.hidden = None
        elif self.hidden is None and tag in BLOCKS:
            self.parts.append("\n")

    def handle_data(self, text):
        if self.hidden is None:
            self.parts.append(text)


def describe(value):
    """Keep the full normalized text and partition explicitly labeled notes when present."""
    if not isinstance(value, str) or not value.strip():
        return {"description": ""}
    parser = TextBlocks()
    parser.feed(value)
    parser.close()
    blocks = [text for line in "".join(parser.parts).splitlines() if (text := " ".join(line.split()))]
    story, notes = [], []
    for block in blocks:
        # Providers may append a credited source after the final sentence on the same line.
        if match := SOURCE_END.search(block):
            if match.start():
                story.append(block[:match.start()])
            notes.extend(item for item in match.groups() if item)
        elif NOTE_START.match(block):
            notes.append(block)
        else:
            story.append(block)
    result = {"description": " ".join(blocks)}
    if notes:
        result.update(synopsis=" ".join(story), description_notes=notes)
    return result
