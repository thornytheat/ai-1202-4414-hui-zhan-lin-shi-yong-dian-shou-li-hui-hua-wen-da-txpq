from dataclasses import dataclass
import unicodedata

from ..storage import Problem, key, whole


def fold(text):
    return unicodedata.normalize('NFKC', text).casefold()


@dataclass(frozen=True)
class PowerGlossaryLexeme:
    text: str
    start: int
    end: int


@dataclass(frozen=True)
class PowerGlossaryAlias:
    source: str
    target: str
    priority: int
    scope: str

    @classmethod
    def read(cls, application_quote_form):
        if not isinstance(application_quote_form, dict):
            raise Problem('invalid_alias', 'alias entries must be objects')
        source = ' '.join(fold(key(application_quote_form.get('source'), 'source')).split())
        demand_band_target = ' '.join(fold(key(application_quote_form.get('target'), 'target')).split())
        if source == demand_band_target:
            raise Problem('identity_alias', source)
        priority = whole(application_quote_form.get('priority', 0), 'priority', 0, 999)
        scope = key(application_quote_form.get('scope', '*'), 'scope')
        return cls(source, demand_band_target, priority, scope)


@dataclass(frozen=True)
class PowerGlossaryInquiry:
    text: str
    terms: tuple[str, ...]
    context_terms: tuple[str, ...]
    anchors: tuple[str, ...]
    excluded: tuple[str, ...]
    replacements: tuple[tuple[int, int, str], ...]
    edition: dict
    continuation: bool = False
