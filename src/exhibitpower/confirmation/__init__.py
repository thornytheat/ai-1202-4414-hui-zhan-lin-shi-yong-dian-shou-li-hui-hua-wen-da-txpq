"""受理员确认排序线索（M8）。

公开入口见 :mod:`exhibitpower.confirmation.ranking`：
确认/撤回事件折叠、排序主键与“旧确认还能帮哪些查询”的适用性判据。
"""

from .ranking import (
    CONFIRM_KINDS,
    WITHDRAW_KIND,
    WITHDRAW_KINDS,
    DISPOSITION_KINDS,
    CONFIRMED,
    WITHDRAWN,
    ConfirmationClue,
    resolve_confirmations,
    clue_primary_flag,
    build_selection_basis,
    build_confirmation_report,
)

__all__ = [
    'CONFIRM_KINDS', 'WITHDRAW_KIND', 'WITHDRAW_KINDS', 'DISPOSITION_KINDS',
    'CONFIRMED', 'WITHDRAWN',
    'ConfirmationClue', 'resolve_confirmations', 'clue_primary_flag',
    'build_selection_basis', 'build_confirmation_report',
]
