from dataclasses import asdict
import re

from ..storage import Problem, as_object, key, many
from .contracts import PowerGlossaryAlias, PowerGlossaryInquiry, fold
from .phrases import compile_rules, rewrite_spans, token_values, tokenize


MODEL = re.compile(r'(?<![a-z0-9])([a-z]{1,8}-[0-9]{1,12}[a-z]?)(?![a-z0-9])')
EXCLUDE = re.compile(r'-\"([^\"]+)\"')
REFERENCE_WORDS = ('它', '那个', '其材料', '上一个', '那条', 'that', 'those')


class PowerGlossaryRewriter:
    def update(self, journal, application_quote_form):
        rules = []
        application_quote_rejects = []
        for index, manual_row in enumerate(many(application_quote_form.get('entries'), 'entries')):
            try:
                alias = PowerGlossaryAlias.read(manual_row)
                if not token_values(alias.source) or not token_values(alias.target):
                    raise Problem('unsearchable_alias', alias.source)
                rules.append(alias)
            except Problem as error:
                application_quote_rejects.append({'row': index + 1, 'reason': error.code})
        if not rules:
            raise Problem('empty_lexicon', 'no usable rules were supplied')
        shape = [asdict(item) for item in compile_rules(rules)]
        manual_version = journal.append('lexicon', application_quote_form.get('expected_generation'), application_quote_form.get('effective_at'), shape)
        return {'edition': manual_version.marker, 'rejected': application_quote_rejects, 'rules': len(shape)}

    def prepare(self, journal, application_quote_form, at, memory=()):
        raw = key(application_quote_form.get('text'), 'text', 420)
        scope = key(application_quote_form.get('scope', '*'), 'scope')
        manual_edition = journal.edition('lexicon', at=at)
        # Scope-specific phrases take precedence over the global entry for the same phrase.
        rules = {}
        for rule in manual_edition.value or ():
            alias = PowerGlossaryAlias(**rule)
            if alias.scope not in (scope, '*'):
                continue
            signature = token_values(alias.source)
            if signature not in rules or alias.scope == scope:
                rules[signature] = alias
        excluded = tuple(sorted({fold(p) for p in EXCLUDE.findall(raw)}))
        raw = EXCLUDE.sub(lambda match: ' ' * len(match.group()), raw)
        anchors = tuple(dict.fromkeys(MODEL.findall(fold(raw))))
        tokens = tokenize(raw)
        spans = rewrite_spans(tokens, tuple(rules.values()))
        replacements = []
        rewritten = []
        offset = 0
        for left, right, demand_band_target in spans:
            if any(anchor in fold(raw[left:right]) for anchor in anchors):
                continue
            rewritten.append(raw[offset:left])
            rewritten.append(demand_band_target)
            replacements.append((left, right, demand_band_target))
            offset = right
        rewritten.append(raw[offset:])
        normalized = ''.join(rewritten)
        terms = token_values(normalized)
        if not terms:
            raise Problem('empty_query', 'at least one searchable term is required')
        using_context = bool(memory) and any(word in fold(raw) for word in REFERENCE_WORDS)
        context = tuple(dict.fromkeys(memory))[:32] if using_context else ()
        return PowerGlossaryInquiry(normalized, terms, context, anchors, excluded, tuple(replacements), manual_edition.marker, using_context)
