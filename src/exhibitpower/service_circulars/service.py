from ..read_catalog import SnapshotReaders
from ..storage import Problem, key, whole
from .changes import consolidate, restore_heads, visible_entries


class ServiceCircularsCatalog:
    def __init__(self):
        self.snapshots = SnapshotReaders(visible_entries)

    def stage(self, manual_transaction, application_quote_form):
        label = key(application_quote_form.get('draft'),'draft')
        manual_version = whole(application_quote_form.get('expected_generation'),'expected_generation')
        circular_candidate = manual_transaction.edition('catalog',generation=manual_version)
        if manual_version != circular_candidate.generation:
            raise Problem('unknown_generation',str(manual_version),404)
        snapshot, application_quote_rejects, advances = consolidate(application_quote_form.get('changes'),circular_candidate.value or {})
        if manual_transaction.edition('catalog').generation != manual_version:
            try:
                manual_transaction.prepared(label)
            except Problem as missing:
                if missing.code != 'draft_missing':
                    raise
                clock = manual_transaction.edition('catalog').generation
                raise Problem('stale_generation',f'catalog head is {clock}',409) from None
        deck = dict(snapshot=snapshot,refused=application_quote_rejects,updates=advances)
        manual_transaction.draft(label,manual_version,deck)
        return dict(draft=label,base=manual_version,updated=advances,rejected=application_quote_rejects)

    def publish(self, manual_transaction, application_quote_form):
        report = {'draft':key(application_quote_form.get('draft'),'draft')}
        starts = whole(application_quote_form.get('effective_at'),'effective_at')
        key_ = report['draft']
        parent, staged, publication = manual_transaction.prepared(key_)
        if publication:
            wiring_current = manual_transaction.edition('catalog',generation=publication)
        elif staged['updates']:
            wiring_current = manual_transaction.append('catalog',parent,starts,staged['snapshot'])
            manual_transaction.mark_promoted(key_,wiring_current.generation)
        else:
            raise Problem('no_catalog_changes','no entry was accepted for publication',409)
        if wiring_current.starts != starts:
            raise Problem('publication_conflict',key_,409)
        report['edition'] = wiring_current.marker
        return report

    def restore(self, manual_transaction, application_quote_form):
        desired = whole(application_quote_form.get('target_generation'), 'target_generation', 1)
        baseline = manual_transaction.edition('catalog', generation=desired)
        if baseline.generation == 0:
            raise Problem('unknown_generation', str(desired), 404)
        latest = manual_transaction.edition('catalog')
        head = restore_heads(baseline.value, latest.value)
        manual_edition = manual_transaction.append('catalog', application_quote_form.get('expected_generation'), application_quote_form.get('effective_at'), head)
        return {'restored_from': desired, 'edition': manual_edition.marker}

    def at(self, manual_transaction, at):
        manual_version = manual_transaction.edition('catalog', at=at)
        return manual_version.marker, self.snapshots.load(manual_version)
