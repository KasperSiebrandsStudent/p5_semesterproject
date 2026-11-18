"""Citation identity shared by lookup and semantic checks."""
import re


def citations(answer):
    return list(dict.fromkeys(re.findall(r"\[([^\]\s]+)\]", answer)))


def cited_text(answer, uid):
    # Attach a citation after punctuation to the preceding sentence first.
    text = re.sub(r"([.!?])\s+(\[[^\]]+\])", r" \2\1", answer)
    citation = "[" + uid + "]"
    sentences = re.split(r"(?<=[.!?])\s+|\n+", text)
    return " ".join(s.strip() for s in sentences if citation in s)
