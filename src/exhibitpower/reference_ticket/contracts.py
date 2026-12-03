from dataclasses import dataclass

from ..storage import Problem, as_object, key


@dataclass(frozen=True)
class ReferenceTicketAction:
    action_id: str
    request_id: str
    kind: str
    item_id: str
    note: str | None
    target_action_id: str | None = None

    @classmethod
    def read(cls, application_quote_payload):
        manual_row = as_object(application_quote_payload, 'feedback')
        description = key(manual_row['note'], 'note', 400) if manual_row.get('note') else None
        kind = key(manual_row.get('kind'), 'kind')
        item = manual_row.get('item_id')
        target = manual_row.get('target_action_id') or manual_row.get('confirmation_id') or manual_row.get('confirm_action_id')
        target_id = key(target, 'target_action_id') if target is not None and str(target).strip() else None
        return cls(key(manual_row.get('action_id'), 'action_id'), key(manual_row.get('request_id'), 'request_id'),
                   kind, key(item, 'item_id') if item is not None else '', description, target_id)


@dataclass(frozen=True)
class ReferenceTicketBinding:
    decision_versions: dict
    live_versions: dict
    retrieval_key: str

    def outdated(self, review_span_observed):
        return sorted(section for section, expected in self.live_versions.items() if review_span_observed.get(section) != expected)

    def describe(self):
        return {'query_editions': self.decision_versions, 'live_editions': self.live_versions,
                'retrieval_key': self.retrieval_key}
