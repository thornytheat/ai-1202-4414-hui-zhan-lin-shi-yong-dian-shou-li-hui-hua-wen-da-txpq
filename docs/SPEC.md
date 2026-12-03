# 会展临时用电受理会话问答接口约定

## 查询

请求使用 JSON 对象。`request_id` 在同一读者下唯一，完全相同的重试读取已签发回执。`subject` 关联同一次业务，`text` 是原始查询。`district`、`category` 可限制地区与用电等级，`load_kw` 描述请求规格。`amount` 与 `limit` 为正整数。`from_request` 关联本读者同一业务的前序回执。`booth` 可选，标识展位；受理员确认线索按展位作用域隔离，未提供时回退到 `subject`。

`at` 是 UTC Unix 秒，可省略。目录、词典和观测取当时版本。历史请求仍需通过现在的授权和禁令。目录条目、关闭令和有效期均使用 `[opens, closes)`。

## 目录与限制

一个目录条目由 `identifier`、`title`、`detail`、`source`、`district`、`category`、`tags`、`audience`、`opens`、`closes`、`capacity`、`load_kw`、`quality`、`fallback`、`flags` 和 `partner` 给出。`sequence` 为来源端单调游标，`upsert` 替换条目，`withdraw` 保留游标并移出当前目录。`fallback` 的单位为 min，在没有可用观测时使用。过期的受理模板和不足以覆盖申请功率的条文不入答案。

`POST /api/admin/stage` 使用 `draft, expected_generation, changes` 准备增量，`publish` 使用 `draft, effective_at` 签发，`restore` 使用 `target_generation, expected_generation, effective_at` 恢复旧内容并保留当前游标。相同编号和版本的相同操作可重试，提交到旧世代会得到 409。`restrictions` 用 `rules` 全量替换现行限制，包含 `kind, selector, subject, opens, closes, reason`。授权的 `subject` 为 `principal:role`，角色须出现在条目 `audience`。

## 检索与在线特征

主通道采用BM25L 长文修正，只统计可见且通过准入的目录。第二候选来源为 `part_tokens`。系统以 `weight / (rrf_floor + rank)` 合并两个通道，原始分数不跨通道直接比较。名次和平分按标识稳定打破。

`observations` 用 `rows` 追加 `verified_minutes`，包含 `identifier, field, sampled, received, schema, unit, value, origin`。`lexicon` 用 `entries` 提交 `source, target, priority, scope`。两者均带 `expected_generation` 与 `effective_at`。第 2 版使用 min，第 1 版的 s 按 `legacy_factor` 转换。采样与交付两时刻都不晚于查询时才可用，并受 `feature_ttl` 约束。在最近一次巡检的同采样分钟内用中位数降低误测影响。

## 签发与反馈

`application_quotes` 是最终列表，`selection` 是给展务临电受理员的业务摘要。`rejected` 给出过滤原因汇总，未授权条目不参与候选统计。`binding` 记录目录、词典、限制和观测版本。上游换版后旧回执返回 `edition_changed`，客户端以新请求编号重新查询。反馈字段为 `request_id, action_id, kind, item_id, note`，同一 `action_id` 可安全重试。`kind` 取值含既有 `acknowledge` 与确认类 `confirm`（别名 `endorse/approve/recognize`）、撤回类 `withdraw`（别名 `revoke/retract/cancel`）；撤回可带 `target_action_id` 指向原确认。`POST /api/power/confirmation` 是同一反馈管线的别名入口。
摘录返回原文的半开字符区间。按条文编号引用，后续轮次重新核验现时许可。

## 受理员确认排序

受理员对某展位答复中的条文提交 `confirm` 后，该条文成为本展位（`booth`，缺省为 `subject`）的排序线索：在同一作用域后续查询中，仍通过证据与全部准入的已确认条文排在无确认线索的候选之前，同组内沿用证据、时效与标识的稳定次序。确认是 `actions` 日志中的幂等事件，按提交顺序折叠为每条文的最新处置；`withdraw` 撤销线索。确认与撤回同一逻辑时刻提交时撤回优先，撤回成功后，原确认的重试（相同 `action_id` 去重）或迟到投递不能再抬高排名；之后以新 `action_id` 重新确认可再次生效。

确认事件只对查询时刻不早于其登记时刻的答复可见，因此补录只影响补录之后的新答复；已签发回执原样保存当时的排序依据，`GET /api/power/receipt` 回读复现原次序，不按新事件重算。

线索不绑定目录世代，而在每次查询时按现行版本复核：条文仍在目录、窗口有效、受众有权、地区/类别匹配、未被限制暂停、且现行 `load_kw` 不小于申请功率时才生效。通告换版使办事条件变化（地区、类别、窗口、限制或功率带缩窄）后，不再满足条件的查询不沿用旧确认，线索在答复 `details.confirmation.not_applied` 中给出原因（如 `district_mismatch`、`category_mismatch`、`window_closed`、限制原因如 `power_notice_revoked`、`load_band_mismatch`）及条文/请求功率。原文未改而适用功率缩窄时，旧确认仅对功率不超过新带宽的查询继续有效。每条命中线索的答复行带 `confirmation`（含确认 `action_id` 与时刻），`details.confirmation` 汇总 `applied`、`not_applied` 与 `withdrawn`，`details.confirmation_basis` 记录排序层折叠结果。
