from .history import freshness, partition_observations, reconcile, select, selection_counts


class CircularAgeObservations:
    def __init__(self, settings):
        self.settings = settings

    def append(self, manual_transaction, application_quote_form):
        latest = manual_transaction.edition('observations')
        manual_rows, application_quote_rejects = reconcile(latest.value or (), application_quote_form.get('rows'))
        actual = manual_transaction.append('observations', application_quote_form.get('expected_generation'), application_quote_form.get('effective_at'), manual_rows)
        return {'edition': actual.marker, 'stored': len(manual_rows), 'rejected': application_quote_rejects}

    def at(self, manual_transaction, circular_entries, as_of):
        reading = manual_transaction.edition('observations',at=as_of)
        sources = partition_observations(reading,circular_entries)
        def evaluate(circular):
            return circular.section_ref,select(sources[circular.section_ref],as_of,circular.recorded_review_minutes,self.settings)

        return reading.marker,dict(map(evaluate,circular_entries))
