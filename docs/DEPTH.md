# 会展临时用电受理会话问答的数据处理

- 领域 AI/ML / 搜索与推荐

## 功能模块

| 模块 | 操作 | 对外入口 | 核心文件 | 测试 |
|---|---|---|---|---|
| M1 词典与上下文 | 输入“加电申请”，查找当前有效叫法“临电开户”并保留位置。 | lexicon | `src/exhibitpower/power_glossary/contracts.py` `src/exhibitpower/power_glossary/phrases.py` `src/exhibitpower/power_glossary/service.py` | `tests/test_power_glossary.py` |
| M2 目录增量与签发 | 展务条文发行员隔离坏行，签发或恢复会展临电开户操作规定相关名册。 | stage、publish、restore | `src/exhibitpower/service_circulars/contracts.py` `src/exhibitpower/service_circulars/changes.py` `src/exhibitpower/service_circulars/service.py` | `tests/test_service_circulars.py` |
| M3 准入和限制 | 过期的受理模板和不足以覆盖申请功率的条文不入答案。窗口与限制版本按请求时刻读取。 | restrictions | `src/exhibitpower/exhibitor_access/contracts.py` `src/exhibitpower/exhibitor_access/eligibility.py` `src/exhibitpower/exhibitor_access/service.py` | `tests/test_exhibitor_access.py` |
| M4 候选发现 | 在可见条目上构建倒排表，结合当前业务的第二个候选来源。 | power | `src/exhibitpower/document_lookup/contracts.py` `src/exhibitpower/document_lookup/matching.py` `src/exhibitpower/document_lookup/service.py` | `tests/test_document_lookup.py` |
| M5 特征兼容 | 按采样和到达双时点读取复看间隔分钟，并提供明确的目录兜底。 | observations | `src/exhibitpower/circular_age/contracts.py` `src/exhibitpower/circular_age/history.py` `src/exhibitpower/circular_age/service.py` | `tests/test_circular_age.py` |
| M6 业务裁决 | 按照目录、匹配证据和实测信号编排附有效条文的临电开户资料答复。 | power | `src/exhibitpower/paragraph_answer/contracts.py` `src/exhibitpower/paragraph_answer/selection.py` `src/exhibitpower/paragraph_answer/service.py` | `tests/test_paragraph_answer.py` |
| M7 签发和回读 | 生成附有效条文的临电开户资料答复的可追溯摘要，根据实时生效版本校验反馈与回读。 | receipt、feedback | `src/exhibitpower/reference_ticket/contracts.py` `src/exhibitpower/reference_ticket/audit.py` `src/exhibitpower/reference_ticket/service.py` | `tests/test_reference_ticket.py` |
| M8 受理员确认排序 | 受理员在同一展位确认/撤回条文，确认线索前置后续答复，并按现行版本与功率带复核适用性。 | feedback、confirmation | `src/exhibitpower/confirmation/ranking.py` `src/exhibitpower/reference_ticket/audit.py` `src/exhibitpower/paragraph_answer/selection.py` `src/exhibitpower/desk.py` | `tests/test_operator_confirmations.py` |

## 边界与回归验证

| 编号 | 场景 | 常见错误 | 处理方式 | 实现 | 用例 |
|---|---|---|---|---|---|
| TRAP-19 | 同一短语有多个词条 | 解析顺序左右最终词 | 显式优先级和稳定平局规则 | `src/exhibitpower/power_glossary/service.py` | `tests/test_power_glossary.py::TestGlossary::test_competing_rules_have_deterministic_priority` |
| TRAP-23 | 相邻窗口共用边界 | 边界时刻重复放行 | 按半开区间读取有效窗口 | `src/exhibitpower/exhibitor_access/eligibility.py` | `tests/test_exhibitor_access.py::TestEligibility::test_adjacent_windows_are_half_open` |
| TRAP-26 | 两位审核员准备同一版增量 | 迟到签发覆盖新目录 | 发布时比较目录世代 | `src/exhibitpower/service_circulars/service.py` | `tests/test_service_circulars.py::TestEdition::test_concurrent_review_cannot_overwrite_newer_generation` |
| TRAP-35 | 准入条件过滤全部候选 | 空候选仍计算相关性或回退旧结果 | 掩码后无结果直接返回原因 | `src/exhibitpower/document_lookup/service.py` | `tests/test_service_entry.py::TestBusinessEntry::test_rollback_must_not_resurrect_suspended_result` |
| TRAP-42 | 特征已采集但请求时尚未交付 | 事后看到的读数改变历史顺序 | 同时检查采样与接收时刻 | `src/exhibitpower/circular_age/history.py` | `tests/test_circular_age.py::TestSignal::test_future_and_late_arrival_never_enter_early_decision` |
| TRAP-43 | 可见目录为空或没有相关条目 | 空集上错误打分 | 为全过滤与无召回分别编码 | `src/exhibitpower/document_lookup/service.py` | `tests/test_document_lookup.py::TestRecall::test_empty_corpus_and_zero_relevant_terms_are_distinct` |
| TRAP-45 | 混用全角标识、组合重音与符号 | 替换时偏移落在相邻词 | 每个词保留原文位置范围 | `src/exhibitpower/power_glossary/phrases.py` | `tests/test_power_glossary.py::TestGlossary::test_original_offsets_with_fullwidth_and_combining_mark` |
| TRAP-50 | 两个通道原始分数尺度不同 | 原始分值较大的路线盖过其他候选 | 按名次融合并用固定输入对账 | `src/exhibitpower/document_lookup/matching.py` | `tests/test_document_lookup.py::TestRecall::test_reciprocal_rank_resists_raw_score_scale` |
| TRAP-53 | 无关的长查询和当前请求混跑 | 跨请求状态影响当前分数 | 每个查询用自己的词集合与上下文 | `src/exhibitpower/document_lookup/service.py` | `tests/test_document_lookup.py::TestRecall::test_prior_query_does_not_change_scores_for_current_request` |
| TRAP-54 | 更新词典、目录或权限后继续使用旧回执 | 新版本仍返回旧候选或旧证据 | 为索引键和回执绑定上游版本 | `src/exhibitpower/reference_ticket/audit.py` | `tests/test_reference_ticket.py::TestReceipt::test_stale_receipt_rejected_even_on_repeat` |
| TRAP-55 | 受理员确认过的条文要排到同一展位后续答复前面 | 确认只落反馈事件，排序仍只看证据分 | 把确认事件折叠成排序主键，同展位生效线索前置，组内保持原稳定次序 | `src/exhibitpower/paragraph_answer/selection.py` `src/exhibitpower/confirmation/ranking.py` | `tests/test_operator_confirmations.py::ConfirmationDeskCase::test_confirmed_clause_ranks_ahead_of_later_replies_in_same_booth` |
| TRAP-56 | 撤回与原确认同时提交，撤回后迟到或重试的原确认 | 重试/迟到确认把已撤回的排名重新抬高 | `action_id` 主键幂等去重，事件按提交顺序折叠且同时刻撤回优先 | `src/exhibitpower/confirmation/ranking.py` `src/exhibitpower/reference_ticket/service.py` | `tests/test_operator_confirmations.py::ConfirmationDeskCase::test_withdraw_cancels_confirmation_and_retried_original_cannot_restore_rank`、`test_simultaneous_confirm_and_withdraw_race_keeps_withdrawal` |
| TRAP-57 | 补录只影响之后的答复，回读旧回执要复现当时依据 | 补录事件重算历史次序，或晚到事件进入早期决策 | 确认事件按查询时刻上界读取；排序依据随回执快照保存，回读不重算 | `src/exhibitpower/reference_ticket/audit.py` `src/exhibitpower/reference_ticket/service.py` | `tests/test_operator_confirmations.py::ConfirmationDeskCase::test_backfill_only_changes_later_answers_and_receipt_keeps_historical_basis` |
| TRAP-58 | 通告换版后办事条件已变的查询沿用旧确认 | 线索绑定旧世代，换版后仍给已不适用条文前置 | 每次查询按现行目录、窗口、受众、地区/类别与限制复核线索，不适用写入 `not_applied` 原因；仍适用的展位保留线索 | `src/exhibitpower/desk.py` `src/exhibitpower/exhibitor_access/eligibility.py` | `tests/test_operator_confirmations.py::ConfirmationDeskCase::test_edition_change_stops_old_clue_for_changed_conditions_but_keeps_it_where_still_valid` |
| TRAP-59 | 引用原文没改，适用功率却缩窄 | 文本引用仍校验通过就认为旧确认覆盖全部功率 | 用现行 `load_kw` 带宽复核：旧确认只帮功率不超过新带宽的查询，越带查询判 `load_band_mismatch` 且不复活条文 | `src/exhibitpower/confirmation/ranking.py` `src/exhibitpower/exhibitor_access/eligibility.py` | `tests/test_operator_confirmations.py::ConfirmationDeskCase::test_unchanged_text_but_narrowed_power_band_defines_which_queries_keep_clue` |

版本、金额和数量均以响应中的来源数据复核。单候选倒排分数与解析式对账，放大一路分数后名次融合结果须保持稳定。
