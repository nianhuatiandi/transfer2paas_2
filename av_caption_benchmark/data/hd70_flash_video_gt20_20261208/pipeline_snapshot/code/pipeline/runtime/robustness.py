"""Small representational repairs and explicit, conservative degradation.

Never use edit-distance acceptance for speech: a one-character change can change
a number or a negation. Unresolved transcripts remain candidates for review.
"""
import copy
import re
import unicodedata

POLICY = 'minor-errors-v1-native-input-tolerance'


def fatal_request_error(error):
    return any(s in str(error).lower() for s in ('http 401', 'http 403', 'quota', 'balance',
        'checkpoint', 'signature', 'input attachment changed', 'another/stale stage lock'))


def provider_rejection(error):
    return 'data_inspection_failed' in str(error).lower()


def normalize_groups(rows):
    """Renumber complete integer group labels, preserving order and concurrency."""
    numbers = []
    for row in rows:
        value = row.get('sequence_group')
        if isinstance(value, str) and re.fullmatch(r'[+-]?\d+', value.strip()):
            value = int(value)
        if isinstance(value, bool) or not isinstance(value, int):
            # Missing groups need actual ordering evidence; do not invent them.
            continue
        numbers.append((row,value))
    if not numbers:
        return []
    mapping = {n: i + 1 for i, n in enumerate(sorted({number for row,number in numbers}))}
    changes = []
    for row, number in numbers:
        if row['sequence_group'] != mapping[number]:
            changes.append({'id': row.get('id'), 'from': row['sequence_group'], 'to': mapping[number]})
            row.setdefault('source_sequence_group', row['sequence_group'])
            row['sequence_group'] = mapping[number]
    return changes


def english_with_quotes(value, visible_quotes=()):
    """English prose may quote source-language text; non-English prose still fails."""
    if not isinstance(value, str):
        return False
    text = value
    for quote in sorted((q for q in visible_quotes if isinstance(q, str) and q), key=len, reverse=True):
        # Only remove actual quoted occurrences, not arbitrary unquoted content.
        for left, right in [('"', '"'), ("'", "'"), ('“', '”'), ('‘', '’'), ('「', '」')]:
            text = text.replace(left + quote + right, 'quoted text')
    return bool(re.search(r'[A-Za-z]', text)) and not re.search(r'[\u3400-\u9fff]', text)


CONTRACTIONS = {
    "i'm": 'i am', "you're": 'you are', "we're": 'we are', "they're": 'they are',
    "i've": 'i have',
    "we've": 'we have', "they've": 'they have', "i'll": 'i will', "we'll": 'we will',
    "don't": 'do not', "doesn't": 'does not', "didn't": 'did not', "isn't": 'is not',
    "aren't": 'are not', "wasn't": 'was not', "weren't": 'were not', "can't": 'can not',
    'cannot': 'can not', "won't": 'will not', "haven't": 'have not', "hasn't": 'has not',
    'gonna': 'going to', 'wanna': 'want to',
}


def speech_tokens(text):
    text = unicodedata.normalize('NFKC', text).casefold().replace('’', "'")
    for a, b in CONTRACTIONS.items():
        text = re.sub(r'(?<!\w)' + re.escape(a) + r'(?!\w)', b, text)
    return re.findall(r'[\u3400-\u9fff]|[^\W\u3400-\u9fff]+', text, flags=re.UNICODE)


def placeholder_transcript(text):
    return bool(re.search(r'\b(unintelligible|inaudible|unrecognizable)\b|\[unclear\]', text, re.I))


def select_target_turns(rows, target):
    """Select a unique contiguous speech span, separating neighboring context.

    Non-speech rows and unmatched context remain in the audit, not silently lost.
    No lexical substitution, number change, or arbitrary fuzzy match is accepted.
    """
    speech = [copy.deepcopy(r) for r in rows if r['kind'] == 'speech']
    audit = {'policy': POLICY, 'status': 'needs_review', 'target_text': target['text'],
             'candidate_events': copy.deepcopy(rows), 'accepted_indices': [],
             'excluded_events': [], 'changes': []}
    if placeholder_transcript(target['text']):
        audit['reason'] = 'Earlier text is an uncertainty description, not a verified transcript.'
        return None, audit
    expected = speech_tokens(target['text'])
    if not expected or len(speech) > 200:
        audit['reason'] = 'Empty target or excessive candidate turns.'
        return None, audit
    terminal_fragment = bool(re.search(r'[\w][\-–—]\s*$', target['text']))
    matches = []
    for start in range(len(speech)):
        tokens = []
        for end in range(start, len(speech)):
            tokens += speech_tokens(speech[end]['text'])
            if len(tokens) > len(expected):
                break
            exact = tokens == expected
            fragment = (terminal_fragment and len(tokens) == len(expected) and tokens[:-1] == expected[:-1]
                        and len(expected[-1]) >= 3 and tokens[-1].startswith(expected[-1])
                        and 0 < len(tokens[-1]) - len(expected[-1]) <= 3)
            if exact or fragment:
                selected = speech[start:end + 1]
                if any(b['start'] < a['start'] for a, b in zip(selected, selected[1:])):
                    continue
                matches.append((start, end, fragment))
    if len(matches) != 1:
        audit['reason'] = 'No unique transcript-preserving target span; retain prior candidate and request review.'
        return None, audit
    start, end, fragment = matches[0]
    selected = speech[start:end + 1]
    if fragment:
        last = selected[-1]
        last['model_transcript_before_normalization'] = last['text']
        fragment_word = re.search(r'(\w+[\-–—])\s*$', target['text']).group(1)
        last['text'] = re.sub(r'\w+\W*$', lambda _: fragment_word, last['text'])
        if speech_tokens(last.get('english','')) == speech_tokens(last['model_transcript_before_normalization']):
            last['english']=last['text']
        else:
            last['model_translation_before_normalization']=last.get('english')
            last['english']='[truncated word; translation unresolved]'
            last['requires_human_review']=True
        # The model's expansion is retained above; the displayed text keeps the
        # earlier explicitly truncated form instead of completing a missing word.
        audit['changes'].append('preserved_explicit_terminal_fragment')
    if ''.join(r['text'] for r in selected) != target['text']:
        audit['changes'].append('allowed_case_punctuation_or_listed_spelling_variant')
    audit.update(status='accepted', accepted_indices=list(range(start, end + 1)),
                 excluded_events=[r for r in rows if r['kind'] != 'speech'] + speech[:start] + speech[end + 1:])
    return selected, audit


def retained_speech(target, reason):
    row = copy.deepcopy(target)
    row['segmentation_status'] = 'unresolved_prior_observation_retained'
    row['requires_human_review'] = True
    row.setdefault('review_flags', []).append(reason)
    if placeholder_transcript(row['text']):
        row['unintelligible_speech_description'] = row['text']
        row['text'] = '[unintelligible speech]'
        row['english'] = '[unintelligible speech]'
        row['transcript_status'] = 'unintelligible_not_verbatim_words'
    return row
