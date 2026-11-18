"""Citation identity and sentence-level binding shared by the checks."""
import re


CITATION = r'\[([^\]\s]+)\]'
TOKEN = r'\[[^\]\s]+\]'


def citations(answer):
    return list(dict.fromkeys(re.findall(CITATION, answer)))


def segments(answer):
    rows = []
    for line in answer.splitlines():
        # Only horizontal whitespace: a leading citation on another line
        # belongs to that line, not to the previous programme.
        line = re.sub(r'([.!?]["”’\']?)[ \t]+(' + TOKEN + r'(?:[ \t]*' + TOKEN + r')*)',
                      r' \2\1', line)
        for sentence in re.split(r'(?<=[.!?])\s+|(?<=[.!?]["”’\'])\s+', line):
            sentence = sentence.strip()
            text = re.sub(CITATION, '', sentence).strip(' .!?-–—*:\t\n"”’\'')
            if text and not re.fullmatch(r'\d+[.)]?', text):
                rows.append({'text': sentence, 'citations': citations(sentence)})
    return rows


def cited_text(answer, uid):
    return ' '.join(row['text'] for row in segments(answer) if uid in row['citations'])


def binding_report(answer):
    rows = segments(answer)
    uncited = [row['text'] for row in rows if not row['citations']]
    shared = [row for row in rows if len(row['citations']) > 1]
    return {'segments': rows, 'uncited_segments': uncited, 'shared_citation_segments': shared,
            'needs_review': bool(uncited or shared),
            'scope': 'Sentence-level citation binding, not automatic factual-claim extraction.'}
