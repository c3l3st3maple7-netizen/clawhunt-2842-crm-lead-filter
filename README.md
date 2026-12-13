# S2-CRM-029 · 会员空间平台 CRM · 线索列表：公海 / 我的线索 / 超时未跟进

`GET /api/crm/leads` 的实现：三种常用视图、多值筛选、关键字（完整手机号精确匹配 + 姓名/企业名 pg_trgm）、
白名单排序、分页与 facets。FastAPI + SQLAlchemy 2 + Alembic + **PostgreSQL 16**，102 条 pytest 用例全部跑在真实 PG16 上。

## 1. 一条命令验证

```sh
python3 -m pip install -e '.[dev]'
sh scripts/test.sh          # 起独立 PG16 集群 → 清空 schema → alembic upgrade/check → ruff → mypy → pytest
```

预期结尾：

```
postgres: PostgreSQL 16.4 ...
No new upgrade operations detected.
All checks passed!
Success: no issues found in 20 source files
102 passed
```

用已有数据库（CI 走这条）：

```sh
export DATABASE_URL='postgresql+psycopg://user:pass@127.0.0.1:5432/your_db'
python3 -m alembic upgrade head && python3 -m alembic check
python3 -m ruff check --force-exclude app tests && python3 -m mypy app tests && python3 -m pytest -v
```

原文证据：`docs/test-results.txt`（`pytest -v` 全量输出）、`docs/explain.txt`（5 万条 EXPLAIN）、
`docs/acceptance.md`（AC 1:1 对照）、`docs/qa-findings.md`（第三方对抗式 QA 记录）、`docs/reproduce.md`（复现指南）。

## 2. 接口

```
GET /api/crm/leads
X-Org-Id: <uuid>      # S2-IAM 桩：租户
X-User-Id: <uuid>     # S2-IAM 桩：当前用户（owner_user_id=me 用它）
```

| 参数 | 说明 |
| --- | --- |
| `view` | `pool` / `mine` / `overdue`；缺省或空串表示不套视图。其它值 → `422 invalid_view` |
| `status` | 多值，可重复或逗号形式 `status=new&status=recycled` / `status=new,recycled`；未知值按「无结果」处理，不报错 |
| `source` | 多值，同上 |
| `owner_user_id` | `me` / `none` / UUID；其它 → `422 invalid_owner_user_id` |
| `score_min` / `score_max` | 整数，闭区间；超出 int4 → `422 validation_error` |
| `due_from` / `due_to` | ISO-8601，闭区间；无时区的值按 **UTC** 解释 |
| `created_from` / `created_to` | 同上 |
| `site_id` | UUID |
| `q` | ≤ 64 字。规范化后的 11 位手机号精确匹配；否则姓名/企业名 `ILIKE` 子串 + `similarity() > 0.3` |
| `sort` | `follow_up_due_at` / `-created_at` / `-initial_score`，其它 → `422 invalid_sort` |
| `page` / `page_size` | `page ≥ 1`（上限 10,000,000），`page_size` 1..100，默认 20 |

响应：

```json
{
  "items": [{
    "id": "…", "company_name": "澄海数字科技", "contact_name": "王澄",
    "mobile_masked": "138****8000", "source": "exhibition", "initial_score": 64,
    "status": "assigned", "owner_user_id": "…", "follow_up_due_at": "2026-12-12T04:00:00+00:00",
    "is_overdue": false, "due_in_minutes": 0, "created_at": "2026-12-11T16:00:00+00:00"
  }],
  "total": 1, "page": 1, "page_size": 20,
  "facets": {"status": {"assigned": 1}},
  "sort": "-created_at"
}
```

- 手机号**只**以 `mobile_masked` 出现（保留前 3 位与后 4 位），响应里没有 `mobile` 字段，也没有明文号码。
- `follow_up_due_at` / `created_at` 一律以 UTC（`+00:00`）输出，前端不必猜服务器时区。
- `facets.status` 与 `total` 使用**完全相同**的条件（含 `status` 筛选），因此 `sum(facets.status.values()) == total` 恒成立。
- `sort` 是附加字段，告诉调用方本次实际生效的排序，便于前端保持分页一致。

## 3. 视图口径与时间边界

| view | 条件 |
| --- | --- |
| `pool` 公海 | `status ∈ (new, recycled)` 且 `owner_user_id IS NULL` |
| `mine` 我的 | `owner_user_id = 当前用户` 且 `status ∈ (assigned, contacting, qualified)` |
| `overdue` 超时 | `follow_up_due_at < now` 且 `status ∈ (assigned, contacting)` |

- **边界（AC2）**：`follow_up_due_at` **恰好等于当前时间不算超时**（`due_in_minutes = 0`）；早 1 秒算超时，
  且 `due_in_minutes = -1`。分钟数向下取整，于是「任何超时线索的分钟数都 ≤ -1」，不会出现「已超时但显示 0 分钟」。
  时间由 `create_app(clock)` 注入，测试冻结在 `2026-12-12T04:00Z`，与生产同一条代码路径。
- `overdue` 按单子原文**不带负责人条件**（经理视角，全租户）；要只看自己的，叠加 `owner_user_id=me`。
- 没有 `follow_up_due_at` 的线索 `due_in_minutes` 为 `null`、`is_overdue` 为 `false`（无时限即不超时）。

## 4. 关键字

- 手机号：`+86 138-0013-8000`、`8613800138000`、`138-0013-8000`、`0086 138 0013 8000` 都规范化为 `13800138000`，
  与库里「只存数字」的列精确相等。只输部分号码不会命中。
- 姓名/企业名：`ILIKE '%q%'`（`%`、`_`、`\` 已转义，`%` 不会变成通配符）**或** `similarity(...) > 0.3`（pg_trgm，容忍错别字）。
- **部署注意**：pg_trgm 能否切分中文取决于数据库的 `LC_CTYPE`。在 `LC_CTYPE=C` 的集群上 `show_trgm('澄海数字科技')`
  返回空数组，`similarity()` 恒为 0（子串查询仍然可用，走 ILIKE）。本仓库的 `scripts/pg_start.sh` 用
  `TEMPLATE template0 ENCODING 'UTF8' LC_COLLATE 'C.UTF-8' LC_CTYPE 'C.UTF-8'` 建库，CI 也显式设置了 `C.UTF-8`。
  迁移本身不建库，所以**接入客户的集群时请确认 `datctype` 是 UTF-8 区域**；`tests/test_keyword.py` 在该条件下会跳过并说明原因。

## 5. 排序与分页

- 默认排序：`view=mine` / `overdue` → `follow_up_due_at`（NULL 排最后），其余 → `-created_at`。
- 白名单之外的 `sort` 一律 422；调用方给的字符串从不进入 SQL。
- 每种排序都追加 `id` 作为**唯一 tie-breaker**：同分同日的线索在两页之间不会重复、也不会漏。
- `LIMIT`/`OFFSET`、`count(*)`、facets 的 `GROUP BY` 全部在数据库里完成；一页只返回该页的行。

## 6. 索引与 5 万条数据的 EXPLAIN（AC3）

索引（迁移 `2842a1c0ffee` 建立）：

| 索引 | 用途 |
| --- | --- |
| `ix_lead_org_status_due (org_id, status, follow_up_due_at)` | 三视图的主路径（AC3 指定） |
| `ix_lead_org_created (org_id, created_at)` | 默认排序 `-created_at` |
| `ix_lead_org_owner_due (org_id, owner_user_id, follow_up_due_at)` | `mine` 视图 |
| `ix_lead_org_site (org_id, site_id)` | `site_id` 筛选 |
| `ix_lead_company_trgm` / `ix_lead_contact_trgm`（GIN + `gin_trgm_ops`） | 关键字 ILIKE 与 pg_trgm |

灌入 50,000 条虚构线索（100 个租户，每租户 25 条已超时），对**接口实际发送的 SQL**做 `EXPLAIN (ANALYZE, BUFFERS)`：

```
Limit  (cost=12.63..12.63 rows=1 width=207) (actual time=0.072..0.075 rows=20 loops=1)
  ->  Sort  (cost=12.63..12.63 rows=1 width=207) (actual time=0.071..0.072 rows=20 loops=1)
        Sort Key: follow_up_due_at, id
        ->  Index Scan using ix_lead_org_status_due on crm_lead  (cost=0.29..12.62 rows=1 width=207) (actual time=0.024..0.059 rows=25 loops=1)
              Index Cond: ((org_id = 'a0000000-0000-4000-8000-000000000001'::uuid) AND ((status)::text = ANY ('{assigned,contacting}'::text[])) AND (follow_up_due_at IS NOT NULL) AND (follow_up_due_at < '2026-12-12 13:00:00+09'::timestamp with time zone))
              Filter: ((deleted_at IS NULL) AND (merged_into_id IS NULL))
Planning Time: 12.451 ms
Execution Time: 0.099 ms
```

`Index Cond` 同时包含 `org_id`、`status`、`follow_up_due_at`，扫描 25 行即返回，无 `Seq Scan`。完整原文与生成脚本见
`docs/explain.txt`、`scripts/seed_50k.py`。同一数据集上 `GET view=overdue&page_size=20` 实测 < 20 ms。

## 7. 错误约定

一种信封，`error.code` 可被程序判断：

```json
{"error": {"code": "invalid_sort", "message": "sort must be one of [...]", "allowed": ["follow_up_due_at", "-created_at", "-initial_score"]}}
```

| 状态 | `error.code` | 触发 |
| --- | --- | --- |
| 401 | `unauthenticated` | 缺 `X-Org-Id` 或 `X-User-Id` |
| 422 | `invalid_identity` | 身份头不是 UUID |
| 422 | `invalid_view` / `invalid_sort` / `invalid_owner_user_id` | 枚举/白名单不符（附 `allowed`） |
| 422 | `validation_error` | 类型/范围错误（含 FastAPI 自身的校验，附 `details[]`） |
| 404 | `http_404` | 未知路由 |

## 8. 验收对照

| AC | 原文要求 | 实现与证据 | 用例 |
| --- | --- | --- | --- |
| 1 | `view=pool/mine/overdue` 各有 ≥2 条用例，pytest 通过 | 三视图各 5 条以上，含组合筛选 | `tests/test_views.py`（11 条） |
| 2 | `follow_up_due_at` 恰好等于当前时间不算超时，早 1 秒算超时（冻结时间） | `due < now` 严格比较 + 注入时钟；另覆盖 ±1 微秒、59/60 秒 | `tests/test_boundary.py`（9 条） |
| 3 | 5 万条虚构线索后 `view=overdue` 的 EXPLAIN 命中 `(org_id, status, follow_up_due_at)` 索引，结果贴在 README | 见 §6 与 `docs/explain.txt` | `tests/test_index.py`（5 条，含 50,000 行实测） |

## 9. 目录

```
app/
  core.py       # 引擎（DSN 只从 DATABASE_URL 读）、可注入时钟、UTC 归一化
  models.py     # crm_lead 表、索引、CHECK、手机号脱敏与分钟数
  leads.py      # 条件构造、排序白名单、SQL 分页、facets、序列化
  iam.py        # S2-IAM 接口桩（X-Org-Id / X-User-Id → Principal）
  errors.py     # 统一错误信封
  main.py       # create_app(clock)
migrations/     # Alembic：2842a1c0ffee（建表 + 索引 + pg_trgm）
tests/          # 102 条：视图、边界、索引、筛选、关键字、排序分页、错误、租户/隐私、迁移、模糊测试
scripts/        # pg_start.sh / pg_stop.sh / test.sh / seed_50k.py（压测 + EXPLAIN）
docs/           # acceptance / qa-findings / reproduce / test-results / explain
```

## 10. 对接点与统一约定

- **IAM（S2-IAM）**：本单用请求头桩。接入真实 IAM 时只替换 `app/iam.py::parse_principal`，下游一律接收 `Principal`；
  数据范围（角色/部门）应在 IAM 侧折算成 `org_id` + 可见 `owner_user_id` 集合后传入，列表接口本身不做权限推断。
- **组织与站点**：所有查询强制 `org_id = 当前租户`，`site_id` 只是筛选条件。
- **软删除与合并**：`deleted_at IS NOT NULL` 与 `merged_into_id IS NOT NULL` 的记录不出现在 `items`、`total`、`facets` 中。
- **金额**：`amount_fen` 为整数分（本单列表不展示，保留列以符合统一约定）。
- **配置**：数据库 DSN 只从环境变量 `DATABASE_URL` 读取，仓库内不含真实凭据。
- **第三方 SDK**：无；不向境外发送任何数据。数据全部为虚构样例（手机号固定为 13x 段），仓库内不含真实个人信息。

## 11. 数据与安全

- 响应从不返回明文手机号；`mobile_masked` 对短号（< 8 位）整体打码，避免「前 3 + 后 4」重叠反推出原值。
- 所有查询参数都走绑定变量；`sort`/`view` 只接受白名单；`q` 的 LIKE 元字符已转义。
- 越权不可达：租户由请求头决定，且没有接口能改变 `org_id`；并发读（8 线程交替两租户）在 `tests/test_tenancy_privacy.py` 验证。
- `tests/test_privacy_scan.py` 扫描仓库，禁止出现 token/邮箱/身份证形态的字符串。
