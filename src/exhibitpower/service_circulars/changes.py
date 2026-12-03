from collections import defaultdict
from dataclasses import asdict

from ..storage import Problem, as_object, key, many, whole
from .contracts import ServiceCircularsChange, ServiceCircularsEntry


def change_feed(manual_rows):
    accepted = defaultdict(list)
    application_quote_rejects = []
    for line, raw in enumerate(many(manual_rows, 'changes'), 1):
        try:
            manual_row = as_object(raw, 'change')
            circular_reference = key(manual_row.get('identifier'), 'identifier')
            operation = manual_row.get('operation')
            sequence = whole(manual_row.get('sequence'), 'sequence', 1)
            if operation not in ('upsert', 'withdraw'):
                raise Problem('bad_operation', 'use upsert or withdraw')
            circular = ServiceCircularsEntry.read(manual_row) if operation == 'upsert' else None
            accepted[circular_reference].append(ServiceCircularsChange(line, circular_reference, sequence, circular))
        except Problem as error:
            application_quote_rejects.append({'row': line, 'reason': error.code})
    return accepted, application_quote_rejects


def consolidate(manual_rows, manual_previous):
    accepted, quarantined = change_feed(manual_rows)
    latest = manual_previous.copy()
    revised = set()
    for circular_ref, incoming in accepted.items():
        maximum = max(delta.sequence for delta in incoming)
        latest_rows = [delta for delta in incoming if delta.sequence == maximum]
        payload_groups = defaultdict(list)
        for delta in latest_rows:
            payload_groups[delta.entry].append(delta.row)
        if len(payload_groups) > 1:
            quarantined.extend(dict(row=delta.row, reason='conflicting_change') for delta in latest_rows)
            continue
        [[payload, occurrences]] = list(payload_groups.items())
        saved = manual_previous.get(circular_ref)
        if saved is not None:
            checkpoint = saved['sequence']
            if maximum < checkpoint or (maximum == checkpoint and
                    payload != (ServiceCircularsEntry.from_snapshot(saved['entry']) if saved['entry'] else None)):
                quarantined.append(dict(row=occurrences[0], reason='stale_row_sequence'))
                continue
            if maximum == checkpoint:
                continue
        latest[circular_ref] = dict(sequence=maximum, entry=asdict(payload) if payload is not None else None)
        revised.add(circular_ref)
    return latest, sorted(quarantined, key=lambda manual_row: manual_row['row']), sorted(revised)


def restore_heads(prior, latest):
    restored = {}
    for circular_reference in sorted(prior.keys() | latest.keys()):
        present = latest.get(circular_reference, {'sequence': 0, 'entry': None})
        historical = prior.get(circular_reference, {'sequence': 0, 'entry': None})
        # Feed sequence is monotone even when the visible content is restored.
        restored[circular_reference] = {'sequence': max(present['sequence'], historical['sequence']),
                                'entry': historical['entry']}
    return restored


def visible_entries(manual_version):
    source = manual_version.value or {}
    return tuple(ServiceCircularsEntry.from_snapshot(item['entry']) for _, item in sorted(source.items()) if item['entry'] is not None)
