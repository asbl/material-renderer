"""Split Markdown headers without loading a YAML parser in standalone hooks."""
import re
from dataclasses import dataclass


@dataclass
class Frontmatter:
    prefix: str
    header: str
    closing: str
    body: str


def split_frontmatter(text: str) -> Frontmatter | None:
    opening = re.match(r"\A(?:\ufeff)?---[^\S\r\n]*\r?\n", text)
    if opening is None:
        return None
    closing = re.search(r"(?m)^(?:---|\.\.\.)[^\S\r\n]*(?:\r?\n|\Z)", text[opening.end():])
    if closing is None:
        return None
    start = opening.end() + closing.start()
    end = opening.end() + closing.end()
    return Frontmatter(text[:opening.end()], text[opening.end():start], text[start:end], text[end:])
