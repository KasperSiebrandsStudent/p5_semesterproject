"""Presentation-only catalogue titles; raw records and stable identities stay intact."""
import re

_EPISODE_PREFIX = re.compile(r'^\s*(T\d+xC\d+)\s*[-–—]\s*(\S.*)$', re.IGNORECASE)


def title_parts(row):
    original = row.get('title')
    match = (_EPISODE_PREFIX.fullmatch(original)
             if row.get('source_psm') == '3cat' and isinstance(original, str) else None)
    return {'title':match.group(2).strip() if match else original,
            'original_title':original,
            'episode_code':match.group(1) if match else None}
