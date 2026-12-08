"""Readable Unicode presentation for formulas in the scanner UI."""

import re

_SUPERSCRIPT = str.maketrans("0123456789+-=()", "".join(chr(code) for code in (0x2070,0x00b9,0x00b2,0x00b3,0x2074,0x2075,0x2076,0x2077,0x2078,0x2079,0x207a,0x207b,0x207c,0x207d,0x207e)))


def display_expression(value: str) -> str:
    """Present the common scanner LaTeX subset as readable Unicode in plain labels."""
    value = value.replace(r"\quad", "   ").replace(r"\cdot", chr(0x00b7)).replace(r"\square", chr(0x25a1))
    value = re.sub(r"\^\{([^{}]*)\}", lambda match: match.group(1).translate(_SUPERSCRIPT), value)
    return value.replace("{", "").replace("}", "")
