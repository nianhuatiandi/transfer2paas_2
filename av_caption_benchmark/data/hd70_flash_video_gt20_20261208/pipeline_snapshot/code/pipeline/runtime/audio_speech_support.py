"""Restored speech validation and verbatim text comparison."""
from . import audio_context as av_context
from .validation import english
from .annotations import template

def norm(text):
    return "".join(c.lower() for c in text if c.isalnum())

def utterances(obj, length):
    rows = obj.get('utterances')
    if not isinstance(rows, list):
        raise ValueError('Return an utterances array, empty only when no candidate speech is audible.')
    for row in rows:
        if not all(english(row.get(k)) for k in ('actor', 'english')) or not norm(row.get('text', '')):
            raise ValueError('Each utterance needs verbatim text, an English actor descriptor, and English translation.')
        # An omitted explanation must not discard otherwise valid speech or invent evidence.
        if not english(row.get('evidence')):
            row['evidence'] = 'No separate auditory boundary explanation returned.'
        a, b = float(row['start']), float(row['end'])
        if not 0 <= a < b <= length + .06 or a >= length:
            raise ValueError(f'Use excerpt-local speech boundaries inside 0 to {length:.3f} seconds.')
        av_context.quarantine_context_bounds(row)
    return sorted(rows, key=lambda r: (float(r['start']), float(r['end'])))
