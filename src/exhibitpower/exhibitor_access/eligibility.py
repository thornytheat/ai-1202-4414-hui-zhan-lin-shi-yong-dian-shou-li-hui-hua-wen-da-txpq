from collections import Counter, defaultdict

from ..power_glossary.contracts import fold


def active_policy(gates, at, scheduler):
    suspended = defaultdict(list)
    audience = {'public'}
    for gate in gates:
        if not gate.begins_at <= at < gate.retires_at:
            continue
        if gate.kind == 'allow':
            scheduler_principal, role = gate.subject.split(':', 1)
            if scheduler_principal == scheduler:
                audience.add(role)
        else:
            suspended[(gate.selector, gate.subject)].append(gate.reason)
    return audience, suspended


def blocked(circular, policies):
    # Item-level documentation wins over location-wide restrictions in explanations.
    for circular_name in ('identifier', 'source', 'district', 'category'):
        circular_hits = policies.get((circular_name, getattr(circular, {'identifier': 'section_ref', 'district': 'exhibition_hall', 'category': 'application_kind'}.get(circular_name, circular_name))))
        if circular_hits:
            return sorted(circular_hits)[0]
    return None


def prefilter(circular_entries, gates, exhibitor_request_terms, exhibitor_request_demand, at, settings):
    permissions, suspensions = active_policy(gates, at, exhibitor_request_demand.actor)
    visible = {circular_record.section_ref: circular_record for circular_record in circular_entries if not permissions.isdisjoint(circular_record.exhibit_permissions)}
    policy_hold = {circular_ref: blocked(circular_record,suspensions) for circular_ref,circular_record in visible.items()}
    staged = {circular_ref: rule for circular_ref,rule in policy_hold.items() if rule}
    for circular_ref in visible.keys() - staged.keys():
        circular_record = visible[circular_ref]
        denial = structural_reason(circular_record,exhibitor_request_demand,exhibitor_request_terms,at)
        if not denial:
            denial = domain_reason(circular_record,exhibitor_request_demand,settings)
        if denial is not None:
            staged[circular_ref] = denial
    return tuple(circular_record for circular_ref,circular_record in visible.items() if circular_ref not in staged), dict(sorted(Counter(staged.values()).items()))


def structural_reason(circular, exhibitor_request_demand, exhibitor_request_terms, at):
    if not circular.begins_at <= at < circular.retires_at:
        return 'window_closed'
    if exhibitor_request_demand.exhibition_hall and circular.exhibition_hall != exhibitor_request_demand.exhibition_hall:
        return 'district_mismatch'
    if exhibitor_request_demand.application_kind and circular.application_kind != exhibitor_request_demand.application_kind:
        return 'category_mismatch'
    if circular.appointment_slots <= 0:
        return 'no_capacity'
    source = fold(' '.join((circular.section_ref, circular.circular_heading, circular.published_text, *circular.application_tags)))
    if exhibitor_request_terms.anchors and not all(anchor in source for anchor in exhibitor_request_terms.anchors):
        return 'wrong_model'
    if any(term in source for term in exhibitor_request_terms.excluded):
        return 'excluded_phrase'
    return None


def domain_reason(circular, exhibitor_request_demand, settings):
    if 'superseded_form' in circular.retained_flags:
        return 'obsolete_application_form'
    if exhibitor_request_demand.recognised_load_kw is not None and circular.recognised_load_kw < exhibitor_request_demand.recognised_load_kw:
        return 'load_band_mismatch'
    return None


def diagnose_entry(circular, gates, exhibitor_request_terms, exhibitor_request_demand, at, settings):
    """与 :func:`prefilter` 同一条准入链，返回单条文未准入的原因码；通过则 None。

    供确认线索复核“旧确认在现行版本下还适不适用”，保证排序线索不会绕过
    窗口、权限、地区类别与功率带约束。
    """
    permissions, suspensions = active_policy(gates, at, exhibitor_request_demand.actor)
    if permissions.isdisjoint(circular.exhibit_permissions):
        return 'audience_denied'
    hold = blocked(circular, suspensions)
    if hold:
        return hold
    denial = structural_reason(circular, exhibitor_request_demand, exhibitor_request_terms, at)
    if denial is not None:
        return denial
    return domain_reason(circular, exhibitor_request_demand, settings)
