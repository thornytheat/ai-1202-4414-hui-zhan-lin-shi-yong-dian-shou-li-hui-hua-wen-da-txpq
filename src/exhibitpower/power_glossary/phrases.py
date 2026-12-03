from collections import defaultdict
from unicodedata import category

from .contracts import PowerGlossaryLexeme, fold


def tokenize(text):
    pieces = []
    word = None
    cursor = 0
    while cursor < len(text):
        end = cursor + 1
        while end < len(text) and (category(text[end]).startswith('M') or text[end] == '\u200d'):
            end += 1
        for replacement in fold(text[cursor:end]):
            latin = replacement.isascii() and replacement.isalnum()
            if latin:
                word = (word[0]+replacement,word[1],end) if word else (replacement,cursor,end)
                continue
            if word:
                pieces.append(PowerGlossaryLexeme(*word))
                word = None
            if replacement.isalnum() or category(replacement).startswith('S'):
                pieces.append(PowerGlossaryLexeme(replacement,cursor,end))
        cursor = end
    if word:
        pieces.append(PowerGlossaryLexeme(*word))
    return tuple(pieces)


def token_values(text):
    return tuple(token.text for token in tokenize(text))


def match_table(tokens, rules):
    store = defaultdict(list)
    for rule in rules:
        terms = token_values(rule.source)
        if terms:
            store[terms[-1]].append((terms,rule))
    electricity_result = defaultdict(list)
    right_edge = len(tokens)
    labels = tuple(circular_record.text for circular_record in tokens)
    while right_edge:
        if right_edge == len(tokens) or tokens[right_edge-1].end <= tokens[right_edge].start:
            for words,related in store.get(labels[right_edge-1], ()):
                begin = right_edge - len(words)
                if begin >= 0 and words == labels[begin:right_edge] and (
                        begin == 0 or tokens[begin-1].end <= tokens[begin].start):
                    electricity_result[begin].append((right_edge,related))
        right_edge -= 1
    return electricity_result


def compile_rules(manual_rows):
    active = {}
    for rule in manual_rows:
        signature = (rule.scope, token_values(rule.source))
        old = active.get(signature)
        if old is None or (-rule.priority, rule.target, rule.source) < (-old.priority, old.target, old.source):
            active[signature] = rule
    return tuple(active[k] for k in sorted(active))


def rewrite_spans(tokens, rules):
    """Maximize total priority over competing and overlapping phrase replacements."""
    circular_hits = match_table(tokens, rules)
    best = [(0, 0, ()) for _ in range(len(tokens) + 1)]
    for cursor in range(len(tokens) - 1, -1, -1):
        alternatives = [best[cursor + 1]]
        for stop, rule in circular_hits.get(cursor, ()):
            score, covered, remain = best[stop]
            location = (tokens[cursor].start, tokens[stop - 1].end, rule.target)
            alternatives.append((score + rule.priority + 1, covered + stop - cursor, (location,) + remain))
        best[cursor] = min(alternatives, key=lambda option: (-option[0], -option[1], option[2]))
    return best[0][2]
