"""受理员确认排序线索（M8）。

受理员在同一展位（业务 ``subject``，可选 ``booth``）的答复中确认过的条文，
会作为排序线索让该条文在后续答复中靠前。确认与撤回都是 ``actions`` 日志里的
幂等事件；这里只负责把事件流折叠成“每条条文当前是否仍被确认”的纯函数逻辑，
不接触数据库或 HTTP，便于在 ``plan`` 单测中直接构造事件。

时序与竞态约定：

* 事件按提交顺序（SQLite rowid）折叠；同一 ``action_id`` 的重试在存储层去重，
  不会产生第二条事件。
* 确认与撤回逻辑时间相同（同时提交）时，撤回优先：迟到或重试的原确认不能
  把已经撤回的线索重新抬高。
* 线索是否真正生效，还要由调用方按查询时刻的现行目录、窗口、地区/类别、
  权限和适用功率复核；已不适用的条文只进入 ``not_applied`` 依据，绝不复活。
"""

from dataclasses import dataclass

#: 视为“受理员确认”的反馈动作。``acknowledge`` 是既有受理反馈，
#: 它正是 events 接线最初消费的动作类型，一并作为确认线索；其余为常见别名。
CONFIRM_KINDS = ('confirm', 'acknowledge', 'endorse', 'approve', 'recognize')
#: 撤回一次确认的动作类型（``withdraw`` 与目录撤条同名同义，其余为别名）。
WITHDRAW_KINDS = ('withdraw', 'revoke', 'retract', 'cancel')
WITHDRAW_KIND = 'withdraw'
#: 进入确认折叠的全部动作类型。
DISPOSITION_KINDS = CONFIRM_KINDS + WITHDRAW_KINDS

CONFIRMED = 'confirmed'
WITHDRAWN = 'withdrawn'


@dataclass(frozen=True)
class ConfirmationClue:
    """单条条文在某个展位作用域内的最新处置状态。"""

    item_id: str
    state: str
    action_id: str | None = None
    recorded_at: int | None = None
    withdraw_action_id: str | None = None
    withdrawn_at: int | None = None
    sequence: int = 0

    @property
    def active(self):
        return self.state == CONFIRMED

    def describe(self):
        return {'identifier': self.item_id, 'state': self.state,
                'action_id': self.action_id, 'recorded_at': self.recorded_at,
                'withdraw_action_id': self.withdraw_action_id, 'withdrawn_at': self.withdrawn_at}


def event_time(event):
    value = event.get('happened') if isinstance(event, dict) else None
    return value if isinstance(value, int) else 0


def resolve_confirmations(events):
    """把按提交顺序到达的动作事件折叠为条文处置。

    返回 ``(active, dispositions)``：

    * ``active`` 是 ``{item_id: ConfirmationClue}``，只含当前仍确认的线索，
      供排序主键使用；
    * ``dispositions`` 是每个出现过的条文的最新处置（含已撤回），按标识排序，
      供回执记录完整排序依据。
    """
    latest = {}
    ordered = sorted(enumerate(events or ()), key=lambda pair: (event_time(pair[1]), pair[0]))
    for sequence, event in ordered:
        if not isinstance(event, dict):
            continue
        kind = event.get('kind')
        item_id = event.get('item_id')
        if not item_id or kind not in DISPOSITION_KINDS:
            continue
        happened = event.get('happened')
        happened = happened if isinstance(happened, int) else None
        action_id = event.get('action_id')
        if kind in CONFIRM_KINDS:
            previous = latest.get(item_id)
            # 同时刻的撤回已经生效时，迟到/重试的原确认不得复活线索。
            if (previous is not None and previous.state == WITHDRAWN
                    and previous.withdrawn_at is not None and previous.withdrawn_at == happened):
                continue
            latest[item_id] = ConfirmationClue(item_id, CONFIRMED, action_id=action_id,
                                               recorded_at=happened, sequence=sequence)
        elif kind in WITHDRAW_KINDS:
            previous = latest.get(item_id)
            latest[item_id] = ConfirmationClue(
                item_id, WITHDRAWN,
                action_id=previous.action_id if previous is not None else event.get('target_action_id'),
                recorded_at=previous.recorded_at if previous is not None else None,
                withdraw_action_id=action_id, withdrawn_at=happened, sequence=sequence)
    active = {item_id: clue for item_id, clue in latest.items() if clue.active}
    dispositions = tuple(latest[item_id] for item_id in sorted(latest))
    return active, dispositions


def clue_primary_flag(item_id, active):
    """排序主键：有生效确认线索的候选排在无线索候选之前。"""
    return 0 if item_id in active else 1


def build_selection_basis(events, lines):
    """构造写入裁决详情的排序依据（排序层视角）。

    ``lines`` 是最终答复行（``ParagraphAnswerLine``），携带各自命中的线索。
    """
    active, dispositions = resolve_confirmations(events)
    positioned = {line.candidate.section_ref: index for index, line in enumerate(lines)}
    applied = []
    for item_id, clue in sorted(active.items()):
        if item_id in positioned and getattr(lines[positioned[item_id]], 'clue', None) is not None:
            applied.append({'identifier': item_id, 'position': positioned[item_id], **clue.describe()})
    return {'clue_scope_events': len(tuple(events or ())),
            'dispositions': [clue.describe() for clue in dispositions],
            'active_identifiers': sorted(active), 'applied': applied}


def build_confirmation_report(events, lines, catalog_by_ref, accepted_refs, diagnose, demand=None):
    """结合现行准入结果，判清每条旧确认当前还能帮哪些查询。

    ``diagnose(item_id) -> reason_code | None`` 由编排层按现行限制/窗口/
    地区类别/功率带给出未准入原因；已通过准入但未进最终答复的，归为证据或
    展示上限原因。返回可直接写入回执 ``details['confirmation']`` 的字典。
    """
    active, dispositions = resolve_confirmations(events)
    lined = {line.candidate.section_ref: line for line in lines}
    applied = []
    not_applied = []
    for clue in dispositions:
        if clue.state != CONFIRMED:
            continue
        line = lined.get(clue.item_id)
        if line is not None and getattr(line, 'clue', None) is not None:
            applied.append({'identifier': clue.item_id,
                            'position': next(i for i, candidate_line in enumerate(lines)
                                            if candidate_line.candidate.section_ref == clue.item_id),
                            **clue.describe()})
            continue
        entry = catalog_by_ref.get(clue.item_id) if catalog_by_ref else None
        if entry is None:
            reason = 'clause_not_currently_published'
            band = None
        elif clue.item_id in accepted_refs:
            reason = 'not_selected_by_evidence_or_limit'
            band = getattr(entry, 'recognised_load_kw', None)
        else:
            reason = diagnose(clue.item_id) or 'not_admitted'
            band = getattr(entry, 'recognised_load_kw', None)
        row = {'identifier': clue.item_id, 'reason': reason, 'clause_load_kw': band,
               'requested_load_kw': getattr(demand, 'recognised_load_kw', None), **clue.describe()}
        not_applied.append(row)
    return {'active_count': len(active), 'applied': applied, 'not_applied': not_applied,
            'withdrawn': [clue.describe() for clue in dispositions if clue.state == WITHDRAWN]}
