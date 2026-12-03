from collections import Counter, defaultdict
from dataclasses import asdict

from ..storage import Problem, many
from .contracts import CURRENT, LEGACY, CircularAgeFeature, CircularAgeObservation


def reconcile(existing, supplied):
    manual_rows = {item.unique_key: item for item in (CircularAgeObservation(**raw) for raw in existing)}
    retired = []
    grouped = defaultdict(list)
    for line, raw in enumerate(many(supplied, 'rows'), 1):
        try:
            review_span_sample = CircularAgeObservation.read(raw)
            grouped[review_span_sample.unique_key].append((line, review_span_sample))
        except Problem as error:
            retired.append({'row': line, 'reason': error.code})
    for circular_reference, group in grouped.items():
        first = group[0][1]
        existing_row = manual_rows.get(circular_reference)
        if (existing_row and existing_row != first) or any(item != first for _, item in group[1:]):
            retired.extend({'row': line, 'reason': 'conflicting_observation'} for line, _ in group)
            continue
        manual_rows[circular_reference] = first
    return [asdict(manual_rows[circular_reference]) for circular_reference in sorted(manual_rows)], sorted(retired, key=lambda x: x['row'])


def normalized(manual_row, settings):
    if manual_row.schema == 2 and manual_row.unit == CURRENT:
        review_span_value = manual_row.value
    elif manual_row.schema == 1 and manual_row.unit == LEGACY:
        review_span_value = manual_row.value * settings['legacy_factor']
    else:
        return None
    if not 0 <= review_span_value <= settings['signal_max']:
        return None
    return round(review_span_value, 8)


def select(manual_history, at, review_span_baseline, settings):
    from bisect import bisect_right

    timeline = sorted(manual_history, key=lambda obs: obs.received)
    until = bisect_right(timeline, at, key=lambda obs: obs.received)
    index = timeline[:until]
    if not index:
        return CircularAgeFeature(review_span_baseline, 'baseline', None, 'no_observation_as_of')
    horizon = at - settings['feature_ttl']
    usable = [item for item in index if horizon < item.sampled <= at]
    if not usable:
        return CircularAgeFeature(review_span_baseline, 'baseline', None, 'expired_observation')
    converted = {item: normalized(item, settings) for item in usable}
    options = [(item, review_span_value) for item, review_span_value in converted.items() if review_span_value is not None]
    if not options:
        return CircularAgeFeature(review_span_baseline, 'baseline', None, 'incompatible_schema')
    return live_feature(options, at, settings)


def live_feature(usable, at, settings):
    from statistics import median

    latest = max(manual_row.sampled for manual_row, _ in usable)
    votes = {}
    for manual_row, review_span_value in usable:
        if manual_row.sampled // 60 != latest // 60:
            continue
        manual_previous = votes.get(manual_row.origin)
        if manual_previous is None or (manual_row.sampled, manual_row.schema, manual_row.received) > (
                manual_previous[0].sampled, manual_previous[0].schema, manual_previous[0].received):
            votes[manual_row.origin] = (manual_row, review_span_value)
    amount = round(median(review_span_value for _, review_span_value in votes.values()), 8)
    return CircularAgeFeature(amount, 'median', at - latest, None,
                   tuple(sorted((manual_row.origin, manual_row.sampled) for manual_row, _ in votes.values())))


def partition_observations(manual_version, requested):
    """Bridge one edition to the current possible items and drop all unrelated histories."""
    circular_candidates = {circular.section_ref: [] for circular in requested}
    for snapshot in manual_version.value or ():
        circular_ref = snapshot['section_ref']
        if circular_ref in circular_candidates:
            circular_candidates[circular_ref].append(CircularAgeObservation(**snapshot))
    return circular_candidates


def selection_counts(review_span_signals):
    active = {key: review_span_feature for key, review_span_feature in review_span_signals.items() if review_span_feature.reason is None}
    unavailable = [key for key in sorted(review_span_signals) if key not in active]
    report = {'using_registered_review_time': unavailable}
    report['publication_check_minutes'] = {circular_ref: item.value for circular_ref, item in sorted(active.items())}
    report['source_sample_counts'] = {
        key: len(review_span_feature.observations) for key,review_span_feature in active.items()
    }
    ordered = sorted((round(snapshot.value),key) for key,snapshot in review_span_signals.items())
    report['power_publications_to_recheck'] = [key for delay,key in ordered if delay>=25]
    first_pass = next((key for delay,key in ordered if delay < 25 and key in active),None)
    report['nearest_reviewed_circular'] = first_pass
    if active:
        report['document_checks_with_recent_evidence'] = sum(manual_row.age<=240 for manual_row in active.values())
    return report


def freshness(review_span_signals, horizon):
    updated = []
    near_expiry = []
    unsampled = []
    for reference, measurement in sorted(review_span_signals.items()):
        if measurement.age is None:
            unsampled.append(reference)
            continue
        if measurement.age * 2 >= horizon:
            near_expiry.append(reference)
        else:
            updated.append(reference)
    return {'within_half_ttl': updated, 'older_readings': near_expiry, 'baseline_only': unsampled}
