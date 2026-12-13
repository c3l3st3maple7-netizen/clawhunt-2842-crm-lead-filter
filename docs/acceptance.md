# 验收对照（AC 1:1）

单子原文的三条验收标准逐条落到可执行的用例上。所有用例跑在真实 PostgreSQL **16.4** 上，`sh scripts/test.sh` 一条命令即可复现
（`docs/test-results.txt` 是它的原文输出）。

## AC1 — `view=pool / mine / overdue` 三个视图各有 ≥2 条用例，pytest 通过

| 视图 | 用例 | 断言要点 |
| --- | --- | --- |
| `pool` | `test_views.py::test_pool_is_unowned_new_and_recycled` | `total=4`；状态 ⊆ {new, recycled}；`owner_user_id` 全为 null |
| | `::test_pool_excludes_a_recycled_lead_that_has_an_owner` | 有负责人的 recycled 不进公海 |
| | `::test_pool_respects_the_site_filter` | `site_id=S2` → 2 条 |
| | `::test_views_combine_with_other_filters` | `pool + source=referral` → 1 条 |
| `mine` | `::test_mine_is_owned_work_in_progress` | `total=6`；负责人=当前用户；状态 ⊆ {assigned, contacting, qualified}；默认排序 `follow_up_due_at` |
| | `::test_mine_never_contains_another_agents_lead` | 别人名下的线索不出现 |
| | `::test_mine_orders_by_due_date_and_puts_a_lead_without_a_due_date_last` | 按 due 升序，无时限排最后 |
| | `::test_views_combine_with_other_filters` | `mine + status=qualified` → 1 条 |
| `overdue` | `::test_overdue_is_due_in_the_past_and_still_open` | `total=3`；`is_overdue=true`；`due_in_minutes<0` |
| | `::test_overdue_excludes_lost_leads_even_though_their_date_passed` | `lost` 不进超时 |
| | `::test_overdue_is_org_wide_and_combines_with_owner_filter` | 全租户口径；叠加 `owner=me` → 2 条 |
| | `::test_views_combine_with_other_filters` | `overdue + q` 命中 |

补充：没有 `view` 时返回该租户全部未删除线索（`test_no_view_returns_every_non_deleted_lead_of_the_tenant`，`total=13`）。

## AC2 — `follow_up_due_at` 恰好等于当前时间不算超时，早 1 秒算超时（冻结时间测试）

| 用例 | 断言要点 |
| --- | --- |
| `test_boundary.py::test_due_exactly_now_is_not_overdue` | `is_overdue=false`，`due_in_minutes=0`，且不在 `view=overdue` 的结果里 |
| `::test_one_second_earlier_is_overdue` | `is_overdue=true`，`due_in_minutes=-1` |
| `::test_one_microsecond_either_side_of_now` | 早 1 µs 在超时集合内，晚 1 µs 不在 |
| `::test_fifty_nine_seconds_left_reads_as_zero_minutes_but_is_not_overdue` | 还剩 59 秒：分钟数 0，但不算超时 |
| `::test_sixty_seconds_left_reads_as_one_minute` | 还剩 60 秒：1 分钟 |
| `::test_any_overdue_lead_has_a_strictly_negative_minute_count` | 任何超时线索 `due_in_minutes ≤ -1` |
| `::test_a_lead_without_a_due_date_has_no_minute_count` | 无时限：`null` / `false` |
| `::test_the_frozen_clock_makes_two_requests_identical` | 同一冻结时刻两次请求结果完全一致 |
| `::test_boundary_uses_the_injected_clock_not_the_wall_clock` | 时钟经由 `create_app(clock)` 注入（生产同一条路径） |

冻结时刻：`2026-12-12T04:00:00Z`。实现用 `due < now`（严格小于），并在序列化时向下取整分钟数，
所以「晚 1 秒」一定显示 `-1` 而不是 `0`。

## AC3 — 灌入 5 万条虚构线索后 `view=overdue` 的 EXPLAIN 命中 `(org_id, status, follow_up_due_at)` 索引，结果贴在 README

| 用例 | 断言要点 |
| --- | --- |
| `test_index.py::test_ac3_explain_overdue_uses_the_composite_index` | 灌 50,000 条（100 租户）→ `ANALYZE` → 对接口实际编译出的 SQL 执行 `EXPLAIN`；计划含 `ix_lead_org_status_due`，`Index Cond` 同时含 `status` 与 `follow_up_due_at`，且不含 `Seq Scan` |
| `::test_the_page_window_is_pushed_into_sql` | 编译出的 SQL 含 `LIMIT`/`OFFSET`，没有第二趟全量读 |
| `::test_over_fifty_thousand_rows_the_answer_is_still_one_page` | `total=25`，一页 20 条，耗时 < 1.5 s（实测约 20 ms） |
| `::test_facets_and_total_agree_over_fifty_thousand_rows` | 5 万行下 `facets == total == 475` |
| `::test_page_two_differs_from_page_one` | 分页窗口互不重叠 |

README §6 贴了同一份计划；完整原文见 `docs/explain.txt`（由 `scripts/seed_50k.py` 生成）。

## 本单范围的其他交付项

| 交付物 | 位置 |
| --- | --- |
| 列表接口代码 | `app/main.py`、`app/leads.py` |
| 视图参数实现 | `app/leads.py::view_conditions` |
| pytest 用例 | `tests/`（102 条） |
| 压测脚本与 EXPLAIN 结果 | `scripts/seed_50k.py`、`docs/explain.txt` |
| README（运行与测试方法） | `README.md` |
| 迁移 | `migrations/versions/2842a1c0ffee_crm_lead_list_schema.py` |
