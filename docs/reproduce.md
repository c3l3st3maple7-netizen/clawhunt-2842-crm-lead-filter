# 复现指南（评审可自行验证，不必相信本仓库的任何自述）

三个层次任选其一，都不需要账号、密钥或外部服务。数据全部虚构，仓库里不含真实个人信息。

## 0. 环境

- Python **3.11** 或 **3.12**
- PostgreSQL **16**（本单要求的版本；只用 `pg_trgm` 这一自带扩展）
- 依赖：`python3 -m pip install -e '.[dev]'`（版本全部精确固定，见 `pyproject.toml`）
- 数据库需为 UTF-8 区域（`datctype` 为 `C.UTF-8` 等），否则中文的 pg_trgm 分支会静默失效，见 `docs/qa-findings.md` E1

## 1. 一条命令跑完整门禁

```sh
python3 -m pip install -e '.[dev]'
sh scripts/test.sh
```

`scripts/test.sh` 依次做：起独立集群（`PG_BASE`，默认 `.pgdata-2842`，端口 `55809`，不碰系统库）
→ 清空 `public` schema → `alembic upgrade head` → `alembic check` → `ruff check --force-exclude app tests`
→ `mypy app tests` → `pytest`，退出时关库并确认没有残留 postmaster。

预期结尾：

```
postgres: PostgreSQL 16.4 ...
locale: C.UTF-8 / C.UTF-8
No new upgrade operations detected.
All checks passed!
Success: no issues found in 20 source files
102 passed
```

`pg_config` 不在 `PATH` 时，用 `PG_BIN=/path/to/postgresql/16/bin sh scripts/test.sh` 指定二进制目录
（`PG_LIB` 可选，用于非系统安装）。

## 2. 用已有数据库（CI 走这条）

```sh
export DATABASE_URL='postgresql+psycopg://user:pass@127.0.0.1:5432/your_db'
python3 -m alembic upgrade head
python3 -m alembic check
python3 -m ruff check --force-exclude app tests
python3 -m mypy app tests
python3 -m pytest -vv
```

`tests/test_migration.py` 会自己 `CREATE DATABASE` 一个临时库做 `upgrade → check → downgrade → upgrade` 往返；
角色没有建库权限时该用例 `skip`，其余用例照常跑。

## 3. 手工验证三条 AC（不跑测试）

```sh
export DATABASE_URL='postgresql+psycopg://user:pass@127.0.0.1:5432/your_db'
python3 -m alembic upgrade head
python3 -m uvicorn app.main:app --port 8099 &
```

写入三条线索（一条公海、一条我的、一条恰好在当前时刻到期，一条早 1 秒到期）：

```sh
python3 - <<'PY'
import os, uuid
from datetime import datetime, timedelta, timezone
import psycopg

ORG, USER, SITE = (uuid.UUID(x) for x in (
    "a0000000-0000-4000-8000-000000000001",
    "e0000000-0000-4000-8000-000000000001",
    "51000000-0000-4000-8000-000000000001",
))
now = datetime.now(timezone.utc)
rows = [
    (uuid.uuid4(), "公海企业", "13900000001", "new", None, None, 40),
    (uuid.uuid4(), "我的企业", "13900000002", "assigned", USER, now + timedelta(hours=2), 60),
    (uuid.uuid4(), "正好到期", "13900000003", "contacting", USER, now, 70),
    (uuid.uuid4(), "早一秒", "13900000004", "contacting", USER, now - timedelta(seconds=1), 80),
]
dsn = os.environ["DATABASE_URL"].replace("postgresql+psycopg", "postgresql")
with psycopg.connect(dsn) as conn:
    for lead_id, company, mobile, status, owner, due, score in rows:
        conn.execute(
            "INSERT INTO crm_lead (id, org_id, site_id, company_name, contact_name, mobile, source,"
            " initial_score, status, owner_user_id, follow_up_due_at) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)",
            (lead_id, ORG, SITE, company, "联系人", mobile, "website", score, status, owner, due),
        )
print("seeded")
PY
```

```sh
H=(-H "X-Org-Id: a0000000-0000-4000-8000-000000000001" -H "X-User-Id: e0000000-0000-4000-8000-000000000001")

curl -s "${H[@]}" 'http://127.0.0.1:8099/api/crm/leads?view=pool'            | python3 -m json.tool   # 公海 1 条
curl -s "${H[@]}" 'http://127.0.0.1:8099/api/crm/leads?view=mine'            | python3 -m json.tool   # 我的 3 条，due 升序
curl -s "${H[@]}" 'http://127.0.0.1:8099/api/crm/leads?view=overdue'         | python3 -m json.tool   # 只有「早一秒」，due_in_minutes=-1
curl -s "${H[@]}" 'http://127.0.0.1:8099/api/crm/leads?view=overdue&q=13900000003'   # 正好到期的不在超时里
curl -s "${H[@]}" 'http://127.0.0.1:8099/api/crm/leads?sort=company_name'    # 422 invalid_sort
```

AC2 的「恰好现在」依赖 `datetime.now()` 与插入时刻一致，因此正式证据是套件里的冻结时钟用例
（`tests/test_boundary.py`），手工步骤只用来看「早 1 秒 → -1、正好到期 → 0」的形状。

## 4. 5 万条与 EXPLAIN（AC3）

```sh
export DATABASE_URL='postgresql+psycopg://user:pass@127.0.0.1:5432/your_db'
python3 scripts/seed_50k.py        # COPY 灌 50,000 条（100 租户），ANALYZE 后打印线上 SQL 的 EXPLAIN
```

预期：`Index Scan using ix_lead_org_status_due`，`Index Cond` 同时含 `status` 与 `follow_up_due_at`；原文见
`docs/explain.txt`。

## 5. 交付物对照

| 单子要求 | 位置 |
| --- | --- |
| 列表接口代码 / 视图参数 | `app/leads.py`、`app/main.py` |
| pytest 用例 | `tests/`（102 条，全部跑真实 PG16） |
| 压测脚本与 EXPLAIN 结果 | `scripts/seed_50k.py`、`docs/explain.txt` |
| README（运行与测试方法） | `README.md` |
| 迁移 | `migrations/versions/2842a1c0ffee_crm_lead_list_schema.py` |
