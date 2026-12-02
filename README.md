# 铃距 · 单车车铃音色分档

石阶骑行工坊每周三在不同教室办维修课，需要主铃和回声铃听感接近的教学套件。录音员现在把测次填入表格，听完独立车铃再两两匹配。录音位错记、不同批次用同一套分档阈值和同枚铃重复占盒，都会让发到不同教室的成套教具出错。

本服务接收工坊的台架和走廊录测，每批封档后提取基频、延音与声压衰减，用参考批拟合音色簇。出库员据此将同档铃配盒，第二名员工确认后把交付记录交给教具领用人。

## 启动与访问

```sh
cp .env.example .env
docker compose up -d --build --wait
curl -fsS http://127.0.0.1:18423/health
curl -fsS http://127.0.0.1:18423/openapi.json
docker compose exec -T backend python -m scripts.seed_demo
```

| 角色 | 用户名 | 演示密码 | 权限 |
|---|---|---|---|
| 班长 | admin | admin-wangxu-demo | 录测、分档、配盒及第二人发车签名 |
| 操作工 | operator | operator-wangxu-demo | 登记、记录成对测次、封批、分档和配盒 |
| 教具领用人 | viewer | viewer-wangxu-demo | 查阅批次、音色档及发车结果 |

登录时向 `POST /auth/login` 提交用户名及密码。业务请求带返回的 Bearer JWT。体系支持更改环境变量中的 PostgreSQL 密码、JWT 密钥和三个演示账户密码，并可用 `SEED_DEMO=false` 关闭合成数据。首次运行演示默认填充 15 枚参考铃与 6 枚生产铃。

## 工坊交接剧本

1. 8:45 录音员在 `/bell-batches` 查阅参考批 `REF-TONE-09` 和生产批 `NORTH-LOT-18`。
2. 9:00 检查生产铃 `N-1-0` 的台架/走廊双测，其中台架比走廊高 14 dB。
3. 9:10 按 `POST /tone-runs` 提交两批，worker 按封存录测分到 3 档。
4. 9:20 从 `GET /tone-runs/{id}` 确认 `N-1-0` 与 `N-1-1` 同档。尝试混配 `N-3-0` 会收到 409。
5. 9:30 在 `POST /teaching-kits` 配装教具盒 `KIT-SPRING-07`。每枚铃只能占用一个盒位。
6. 9:45 班长核对后调用 `POST /teaching-kits/{code}/dispatch` 发车，领用人可查两个实物序列号。

批别和状态枚举见 `backend/migrations/010_bell_workshop.sql` 与 `backend/domain/intake_contracts.py`。盒内角色及状态约束见 `backend/migrations/030_kit_dispatch.sql` 与 `backend/domain/kits.py`。

## 生产铃验档：最近两组录测同档才出号

同一枚车铃换个时段再录，台架/走廊特征可能落到另一档。验档不改动封档原录测：`bell_readings` 照存，并在播种或首次验档时幂等登记为该铃最早的 `original` 录测组（测次，`seq=0`）。每个录测组含台架、走廊各一次读数，新组按收下顺序递增 `seq`；验档始终取该铃 `seq` 最大的两组，用同一个封存参考批拟合的三簇模型分别判档（一次拟合、两组同模型推断）。

- 两组同档：验档单 `status=issued`，发出档号 `band`（1–3，响应另带 `grade/grade_no/grade_code` 别名），并记录实际使用的两个测次 id。
- 缺组或两组异档：验档单 `status=pending`，`reason` 为 `missing_groups` 或 `band_mismatch`，即待复测，不发档号。
- 新补测在同一事务内收下时，该铃此前所有有效档号立即置为 `revoked`（撤下）。「补测 + 验档」由同一个提交请求原子完成；处理（含恢复）时重新选取当时已收下的最新两组重算，旧测次算出的档号不会再发出。
- 验档以 `verify-bell-grade` 任务走 `jobs`/worker；中断后 worker 重启会继续拾取队列，也可显式恢复：`POST /verifications/recover` 恢复全部排队单，或 `POST /verifications/{id}/process`（别名 `/resume`、`/retry`）重跑指定单。
- 查询每枚铃当前验档使用的测次：`GET /bells/{serial}/verification`（返回 `groups` 与 `group_ids/session_ids/test_session_ids`）；查询当前仍有效的档号：`GET /bells/{serial}/grade`（已撤或待复测时 `grade=null`）。

| 方法与路径 | 说明 |
|---|---|
| `POST /bells/{serial}/test-groups` | 只收下一个新录测组，体为 `{"bench":{...},"corridor":{...}}`；同时撤下该铃原有效档号。别名 `/bells/{serial}/recordings`、`POST /bell-test-groups`、`POST /bell-recordings`（顶层路径把 `serial` 放请求体） |
| `POST /bells/{serial}/verifications` | 补测与验档同时提交：体里带 `bench/corridor` 即先收新组再验；不带则只对当前最新两组验档。返回 `202` 与已处理的验档单。别名 `/bells/{serial}/rechecks`、`POST /verifications`、`POST /bell-verifications`（顶层路径需在体里带 `serial`） |
| `GET /bells/{serial}/verification` | 该铃最新一张验档单及其实际使用的两个测次 |
| `GET /bells/{serial}/grade`（别名 `/current-grade`） | 当前有效档号；撤档/待复测时为 `null` |
| `GET /bells/{serial}/verifications`、`GET /verifications?serial=` | 验档历史与列表 |
| `GET /verifications/{id}`（别名 `/bell-verifications/{id}`） | 验档单详情：每组档号、距中心距离、诊断与任务状态 |
| `GET /bells/{serial}/test-groups`（别名 `/recordings`、`/bell-test-groups?serial=`） | 该铃全部录测组 |
| `POST /verifications/{id}/process` | 中断恢复/重跑（按收下的最新两组） |
| `POST /verifications/recover` | 恢复所有排队中的验档单 |

写接口要求 `operator`/`admin`，读接口任意已登录角色（含 `viewer`）。读数沿用 `Reading` 约束（基频 300–9000 Hz、延音 10–3000 ms、声压 20–115 dB），并与封批一致要求声压衰减 4–34 dB、位置间基频差不超过 80 Hz。表结构见 `backend/migrations/040_bell_verification.sql`，领域逻辑与路由在 `backend/domain/verification.py`、`backend/domain/verification_contracts.py`、`backend/domain/verification_routes.py`。

示例（登录后给演示铃 `N-1-0` 补一组与原录测同档的读数，应回 `issued/band=1`，且 `groups` 依次为 `original` 原组与新补测组）：

```sh
curl -fsS http://127.0.0.1:18423/bells/N-1-0/verifications \
  -H "Authorization: Bearer $TOKEN" -H 'Content-Type: application/json' \
  -d '{"bench":{"pitch_hz":1225,"sustain_ms":278,"level_db":86},
       "corridor":{"pitch_hz":1225,"sustain_ms":278,"level_db":72}}'
curl -fsS http://127.0.0.1:18423/bells/N-1-0/verification -H "Authorization: Bearer $TOKEN"
```

## 模型与运行栈

`backend/domain/kmeans_model.py` 对参考数据做 z-score 标准化，再以固定种子 117 运行三簇 K-means。按照簇中心基频由低到高定档。生产铃只用于推断，结果包括到中心的标准化欧氏距离。双位漏测、声压衰减不在 4–34 dB、位置间基频差大于 80 Hz 时无法封批。配盒另限制基频差 180 Hz、延音差 90 ms 和各自距中心 1.25。工作流只用于合成示例。

Nginx、FastAPI、Python worker、PostgreSQL 与 Redis 运行于 5 个 Compose 服务。API 直连端口 19423。PostgreSQL 端口 17923。业务 SQL 位于 `backend/migrations`，路由及模型位于 `backend/domain`，共用认证和 worker 位于 `backend/core`。本地 Python 3.11 可安装 `backend/requirements.txt`，由 backend 目录以 `uvicorn main:app` 启动，运行时需提供 DATABASE_URL、REDIS_URL、PROJECT_ID、JWT_SECRET。关闭栈可运行 `docker compose down`。使用 MIT 许可证。
