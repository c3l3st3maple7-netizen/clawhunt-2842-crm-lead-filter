# 第三方对抗式 QA 记录

对象：本仓库第一版（`bounty-work/poc-2842` 初稿：无迁移、无 CI、内存分页）。环境：独立 PostgreSQL **16.4** 集群
（`127.0.0.1:55809`，TCP + SCRAM-SHA-256，`C.UTF-8`，集群目录在工作区之外），Python 3.12.16。
本轮不改需求，只找「会让验收方拿到 500、被规则绕过、或让索引形同虚设」的缺陷。共 **13 项**，全部修复并补了回归用例
（102 条全绿）。下面每条都可在初稿上复现。

| # | 缺陷（初稿行为） | 触发方式 | 影响 | 修复 | 回归用例 |
| --- | --- | --- | --- | --- | --- |
| D1 | **分页在 Python 里做**：`session.execute(query).scalars().all()` 跑两遍，再切片；SQL 没有 `LIMIT` | 任意列表请求 | 一页要读全量行，50,000 行时内存与耗时随表增长；`(org_id, status, follow_up_due_at)` 索引只用来过滤，不能用于分页 | `count(*)`、`GROUP BY` facets、`LIMIT/OFFSET` 全部下推到 SQL | `test_index.py::test_the_page_window_is_pushed_into_sql`、`::test_over_fifty_thousand_rows_the_answer_is_still_one_page` |
| D2 | `owner_user_id` 非 UUID → `ValueError` 未捕获 | `?owner_user_id=x` | **500** | 显式 422 `invalid_owner_user_id` | `test_errors.py::test_a_malformed_owner_id_is_422_not_a_500` |
| D3 | 身份头非 UUID → `ValueError` 未捕获 | `X-Org-Id: org-a` | **500** | 422 `invalid_identity` | `::test_a_malformed_identity_is_422_not_a_500` |
| D4 | 未知 `view` 被静默忽略 | `?view=everything` | 返回整租户全部线索；「我的线索」页会显示所有人的线索 | 422 `invalid_view` + `allowed` | `::test_an_unknown_view_is_422_instead_of_silently_returning_everything` |
| D5 | `q` 的 LIKE 元字符未转义 | `?q=%` | `ILIKE '%%%'` 命中整表（13/13），关键字搜索变成「全部」 | 转义 `\`、`%`、`_` 并显式 `ESCAPE` | `test_keyword.py::test_percent_sign_is_a_character_not_a_wildcard`、`::test_like_metacharacters_are_escaped_before_the_pattern_is_built` |
| D6 | 排序没有 tie-breaker | 同 `created_at`/同 due 的批量线索，翻页 | 第 2 页重复第 1 页的行、并漏掉别的行 | 每种排序追加 `id` 作为唯一次序 | `test_sort_pagination.py::test_paging_through_ties_neither_repeats_nor_drops_a_row` |
| D7 | 无时区的时间参数直接和 `timestamptz` 比较 | `?due_from=2026-12-12T04:00:00` | PostgreSQL 按会话时区解释（实测 `Asia/Seoul`），窗口整体偏移 9 小时 | `to_utc()`：无时区按 UTC 解释，再比较 | `test_filters.py::test_a_naive_datetime_is_read_as_utc` |
| D8 | **没有 Alembic**：表由 `create_all` 建出 | `alembic upgrade head` | 单子要求 Alembic，且无法 `alembic check`，交付方与客户的库结构会漂移 | 新增 `migrations/`（建表 + 6 个索引 + pg_trgm）与 `alembic check` 门禁 | `test_migration.py::test_migration_upgrade_check_downgrade_upgrade`、`::test_the_schema_the_models_expect_is_the_schema_the_migration_creates` |
| D9 | 没有 CI | — | 交付的「全绿」只能靠本地口述 | `.github/workflows/ci.yml`：PG16 service + alembic + ruff + mypy + pytest，Python 3.11/3.12 双版本 | CI run（见交付说明） |
| D10 | `score_min` 无范围限制 | `?score_min=2147483648` | 超出 int4 的绑定值 → **500** | Query 约束 `ge=-2^31, le=2^31-1` → 422 | `test_errors.py::test_a_score_outside_int4_is_422_not_a_500` |
| D11 | `page` / `page_size` / `q` 无上限 | `?page=0`、`?q=` 一万字 | `page=0` 产生负偏移切片；超长关键字让 trgm 计算失控 | `page ≥ 1`（≤1e7）、`page_size ≤ 100`、`q ≤ 64` 字 | `test_sort_pagination.py::test_page_size_bounds`、`test_keyword.py::test_keyword_longer_than_64_characters_is_refused` |
| D12 | 短号码脱敏会重叠 | 存 7 位号码 | 「前 3 + 后 4」重叠，等于把原值拼回来 | 少于 8 位整体打码 `***` | `test_tenancy_privacy.py::test_a_lead_with_an_unexpectedly_short_number_is_fully_masked` |
| D13 | 字符串参数里的 NUL（0x00）直达绑定变量 | `?q=%00`、`?status=%00`、`?source=%00` | PostgreSQL 拒绝含 0x00 的 text → `DataError` → **500** | 入口统一 `_no_nul()` → 422 `validation_error` | `test_fuzz.py::test_no_parameter_value_produces_a_server_error[q|status|source]` |

## 语义收紧（不是崩溃，但会让验收方看到错的数字）

| # | 问题 | 处理 | 用例 |
| --- | --- | --- | --- |
| S1 | 时间戳按会话时区输出（实测 `+09:00`），同一份数据两次部署不同 | 序列化统一转 UTC（`+00:00`） | `test_sort_pagination.py::test_created_at_is_iso8601_with_a_zone`、`test_boundary.py::test_due_exactly_now_is_not_overdue` |
| S2 | 分钟数用截断取整：晚 1 秒显示 0，像「还没超时」 | 改为向下取整，超时必然 ≤ -1 | `test_boundary.py::test_any_overdue_lead_has_a_strictly_negative_minute_count` |
| S3 | facets 与 total 可能用不同条件（一处带 status 筛选、一处不带），两数对不上 | facets 与 total 共用同一组条件，`sum(facets) == total` 恒成立 | `test_tenancy_privacy.py::test_total_and_facets_count_the_same_set` |
| S4 | `mine` 视图里无时限的线索按 due 升序会排在最前（NULL 默认在前） | 显式 `NULLS LAST` | `test_views.py::test_mine_orders_by_due_date_and_puts_a_lead_without_a_due_date_last` |
| S5 | 数组形式的 `status=new&status=` 会带进空串条件 | 归一化时丢弃空值、支持逗号形式、去重、限制 50 个值 | `test_errors.py::test_too_many_multi_values_is_422`、`test_filters.py::test_status_multi_value_and_the_comma_form_agree` |

## 环境缺陷（部署时才暴露，客户集群上同样会遇到）

**E1 — `LC_CTYPE=C` 会让 pg_trgm 完全失去中文能力。** 在 `LC_CTYPE=C` 的数据库里
`show_trgm('澄海数字科技')` 返回 `[]`，`similarity()` 恒为 0，于是「姓名/企业名（pg_trgm）」这条需求在
不报错的情况下退化成只有 ILIKE 子串。本机 `initdb` 默认 `C`，实测：

```
qa_2842  datcollate=C        datctype=C        show_trgm('澄海数字科技') = []      similarity(...) = 0.0
locprobe datcollate=C.UTF-8  datctype=C.UTF-8  show_trgm('澄海数字科技') = 7 个   similarity(错 1 字) = 0.4
```

处理：`scripts/pg_start.sh` 用 `TEMPLATE template0 ENCODING 'UTF8' LC_COLLATE 'C.UTF-8' LC_CTYPE 'C.UTF-8'` 建库；
CI 的 `POSTGRES_INITDB_ARGS` 固定 `--encoding=UTF8 --locale=C.UTF-8`，并加一步断言 CJK 能切 trigram；
`tests/test_keyword.py` 在没有 CJK trigram 的集群上跳过并打印原因（ILIKE 子串用例照常跑）。

## 模糊测试

`tests/test_fuzz.py` 对 15 个查询参数各喂 19 种值（空串、空格、300 字、负数、0、int4 上/下界、20 位整数、浮点、
布尔、`[]`、`{}`、非法日期、非法 UUID、`%`、`_`、SQL 片段、emoji、NUL），共 **285 组**，断言状态码只可能是
200/400/401/404/422 —— 修复前 D2/D3/D10 会在这里暴露成 500。另有一组「所有参数同时给值」的请求。

另外手工探查（未入套件）：`/openapi.json` 200、`HEAD /api/crm/leads` 405 且信封一致、`page=10,000,000`
200 空页且 20 ms 内返回、`due_from=2026-12-12T13:00:00+09:00` 与 `…T04:00:00Z` 等价、空结果的
facets 为 `{"status": {}}`。

## 未解决 / 已知边界

1. `similarity()` 分支不可索引（`%` 操作符可索引但会把阈值交给会话变量）。企业名结构高度相似时（样例里
   `联系人01`…`联系人16`）会一起命中——这是 pg_trgm 的既定行为，子串命中一定在结果里。真实企业名彼此差异大，
   不构成问题；若要「只出子串」，把 `q` 的模糊分支去掉即可（一行）。
2. `overdue` 按单子原文是**全租户**口径，不按负责人过滤；只看自己的需叠加 `owner_user_id=me`。
3. IAM 是桩：角色与数据范围（例如「区域经理只看本区域」）需要真实 IAM 折算成可见 `owner_user_id` 集合后传入，
   本单没有实现权限推断。
4. 迁移不建库、不设 locale：`LC_CTYPE` 属于实例级配置，已在 README §4 写明接入检查项。
