"""Wrap untrusted text (lead messages, Google Maps data, uploaded documents) in XML-style tags for a prompt.

The text cannot end its own block early: any closing tag with the same name inside it, in any letter case
or with spaces ("</lead_message>", "</ LEAD_MESSAGE >"), is broken up so the model still sees it as data.
"""

import re


def wrap_untrusted(tag: str, text: str) -> str:
    """`<tag>\\ntext\\n</tag>`, with every closing `tag` inside the text neutralized."""
    closing = re.compile(rf"<\s*/\s*{re.escape(tag)}\s*>", re.IGNORECASE)
    safe = closing.sub(lambda m: m.group(0).replace("<", "‹"), text)
    return f"<{tag}>\n{safe}\n</{tag}>"
