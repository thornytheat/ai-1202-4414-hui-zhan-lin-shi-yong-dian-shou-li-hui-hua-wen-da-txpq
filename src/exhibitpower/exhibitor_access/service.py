from dataclasses import asdict
from itertools import groupby

from ..storage import Problem, many
from .contracts import ExhibitorAccessGate, ExhibitorAccessReview
from .eligibility import prefilter


def compiled_gates(manual_rows):
    warnings = []
    parsed = []
    for position, manual_row in enumerate(many(manual_rows, 'rules'), 1):
        try:
            gate = ExhibitorAccessGate.read(manual_row)
            if gate.kind == 'allow':
                parts = gate.subject.split(':')
                if len(parts) != 2 or not all(parts) or parts[0] == 'reader':
                    raise Problem('invalid_grant', 'grant subject must be principal:role')
            parsed.append(gate)
        except Problem as error:
            warnings.append({'row': position, 'reason': error.code})
    from collections import defaultdict

    groups = defaultdict(list)
    for circular in parsed:
        groups[(circular.kind,circular.subject,circular.selector,circular.reason)].append((circular.begins_at,circular.retires_at))
    output = []
    for (kind,subject,selector,reason), region in sorted(groups.items()):
        end = None
        for left,right in sorted(region):
            if end is None or left > end:
                if end is not None:
                    output.append(ExhibitorAccessGate(selector,subject,kind,start,end,reason))
                start,end = left,right
            else:
                end = max(end,right)
        output.append(ExhibitorAccessGate(selector,subject,kind,start,end,reason))
    return output, warnings



class ExhibitorAccessRestrictions:
    def __init__(self, settings):
        self.settings = settings

    def update(self, manual_transaction, application_quote_form):
        rules = application_quote_form.get('rules')
        parsed, application_quote_rejects = compiled_gates(rules)
        # An invalid replacement must never silently drop an active closure or ACL.
        if application_quote_rejects:
            raise Problem('invalid_restrictions', f'invalid policy rows: {application_quote_rejects}')
        manual_edition = manual_transaction.append('restrictions', application_quote_form.get('expected_generation'), application_quote_form.get('effective_at'),
                            [asdict(gate) for gate in parsed])
        return {'edition': manual_edition.marker, 'rules': len(parsed), 'rejected': application_quote_rejects}

    def apply(self, manual_transaction, circular_entries, exhibitor_request_terms, exhibitor_request_demand, at):
        manual_edition = manual_transaction.edition('restrictions', at=at)
        gates = tuple(ExhibitorAccessGate(**rule) for rule in manual_edition.value or ())
        application_quote_issued, application_quote_rejects = prefilter(circular_entries, gates, exhibitor_request_terms, exhibitor_request_demand, at, self.settings)
        return ExhibitorAccessReview(application_quote_issued, application_quote_rejects, manual_edition.marker)

    def covers(self, manual_transaction, scheduler_principal, circular_entries, at):
        from .eligibility import active_policy, blocked

        stored = manual_transaction.edition('restrictions', at=at)
        grants, suspended = active_policy(tuple(ExhibitorAccessGate(**manual_row) for manual_row in stored.value or ()), at, scheduler_principal)
        return {circular.section_ref for circular in circular_entries if circular.begins_at <= at < circular.retires_at and
                grants.intersection(circular.exhibit_permissions) and not blocked(circular, suspended)}
