"""Small text-processing helpers shared by the MCP server and standalone scripts."""

from __future__ import annotations

import html
import re


def strip_html(text: str | None) -> str:
    if not text:
        return ""
    text = re.sub(r"<br\s*/?>", "\n", text)
    text = re.sub(r"</p>", "\n", text)
    text = re.sub(r"<[^>]+>", "", text)
    return html.unescape(text).strip()


_ESCAPED_TAG_RE = re.compile(
    r"&lt;\s*/?\s*(p|br|ol|ul|li|div|b|i|strong|em|a|span|h[1-6])\b", re.IGNORECASE
)


def fix_escaped_html(text: str) -> str:
    """If `text` looks like HTML whose tags were accidentally entity-escaped
    (e.g. '&lt;p&gt;Hi&lt;/p&gt;' instead of '<p>Hi</p>'), un-escape it so it
    renders as real formatting instead of showing literal tag text to the
    reader. A caller that genuinely wants to display literal angle-bracket
    text would not match this tag-shaped pattern, so this is safe to apply
    unconditionally to reply/note bodies.
    """
    if text and _ESCAPED_TAG_RE.search(text):
        return html.unescape(text)
    return text
