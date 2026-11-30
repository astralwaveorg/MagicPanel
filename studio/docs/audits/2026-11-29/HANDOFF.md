# 候选交接：个人多设备自动维护与调优（返工轮）

**当前候选：`dev/device-journey` 的代码提交 `7093b51`。** N01–N09 已修正，复跑命令、发布物证据和未验项见[本轮修复与复验](验证记录.md)。真机和指定核心 / 容器仍待验证。以下保留上一候选 `164619d` 的交接记录；同目录的旧截图和交接压缩包也属于上一轮。

写给独立终验者。基线 `v2@c50e9f16b517ad8bee7076fa8848a8f9ee51743a`；开发分支 `dev/device-journey`。本文只记录实际执行过的检查，未执行项单列。任务书见[自主开发任务书](自主开发任务书.md)，审计见[README](README.md)，真机项见[E3 真机验收卡](E3-真机验收卡.md)，上一轮终验见 `docs/local/终验-e03bb55/终验报告.md`（本地忽略目录，不属于候选提交）。

## 1. 精确候选

| 项目 | 值 |
| --- | --- |
| 仓库 / 工作树 | `/Users/astral/Workspaces/MagicPanel`（无额外 worktree） |
| 开发分支 | `dev/device-journey`（从 `v2` 基线创建） |
| 代码提交 | `af2e801`：全部后端、前端、测试、CI 与文档改动（含本轮 R01–R12 返工） |
| 候选文档提交 | `164619d`，父提交为 `af2e801`；只新增审计输入、候选截图、本文件、E3 卡与兼容矩阵说明 |
| 基线 | `c50e9f16b517ad8bee7076fa8848a8f9ee51743a` |
| 未提交差异 | 无；`docs/local/` 下的终验报告与压缩包被 `.gitignore` 排除，不属于候选 |
| 复现 | `git diff --stat c50e9f16..HEAD`；代码差异 `git diff c50e9f16..af2e801` |
| 归档摘要 | `git archive af2e801 studio \| shasum -a 256` 实跑 = `035dcb133ba9abe7ef12436a50e5cd110aa2d7fe394ab5a968be714b7ccc5b8b` |

没有收录真实订阅地址、节点凭据、生产数据库、会话或个人账户。截图来自隔离回环实例，使用合成节点和临时管理员。

## 2. 依赖与隔离启动

| 组件 | 版本 |
| --- | --- |
| Python | 3.14.10（仓库 `.venv`） |
| 后端依赖 | `studio/requirements.txt` 固定：fastapi 0.161.0、httpx 0.28.1、pyyaml 6.0.3、cryptography 50.0.2、uvicorn 0.54.0、google-re2 1.1.20251105；测试另用 pytest |
| Node / npm | 26.13.1 / 11.20.0；前端依赖按 `studio/client/package-lock.json`（svelte 5.59.2、vite 8.4.0、svelte-check 4.7.8） |
| 浏览器 | 本机 Chrome（Playwright `channel: chrome`） |
| 容器 / 核心 | 本机没有 Docker、Mihomo 核心与 OmniSub；相关项未执行，见第 6 节 |

从空目录启动隔离实例（回环、临时库、仓库内网页产物）：

```sh
cd /Users/astral/Workspaces/MagicPanel
export STUDIO_DATA=$(mktemp -d)/data
export STUDIO_WEB="$PWD/studio/client/dist"
export STUDIO_ORIGIN=http://127.0.0.1:8765
python -m studio.init --admin qa <<<"$(python -c 'import secrets;print(secrets.token_urlsafe(24))')"
python -m uvicorn studio.api:app --host 127.0.0.1 --port 8765
```

测试凭据一律运行时生成：`python -c 'import secrets;print(secrets.token_urlsafe(24))'` 经标准输入交给 `studio.init`；`studio.ops.browser-check.sh` 与 `studio.journey` 都这样做。

## 3. 复跑命令与实测结果

| 门禁 | 命令 | 结果 |
| --- | --- | --- |
| 后端契约与回归 | `.venv/bin/python -m pytest -q studio/tests` | **88 passed**（旧 44 项保留，其中 3 项按新契约更新断言；新增 30 项，含 `test_regressions.py` 14 项） |
| 发布矩阵 | `.venv/bin/python -m studio.qualify` | 7 个交付平台、5 种格式、**68 个组合**，恢复集 14 个对象；本机无 Mihomo 核心，核心校验未参与 |
| 产品任务门禁 | `.venv/bin/python -m studio.journey` | **255 项断言、7 个任务**：first-device（经调度入口）、target-context、rules-and-evidence、compatibility、review-regressions、failures、restart-and-recovery |
| 类型检查 | `cd studio/client && npx --no-install svelte-check --no-tsconfig` | 0 errors, 0 warnings |
| 前端单元 | `node --test tests/*.test.mjs` | 3 passed |
| 生产构建 | `npm run build` | 成功 |
| 真实浏览器 | `STUDIO_TEST_PYTHON="$(command -v python)" bash studio/ops/browser-check.sh` | 320 / 390 / 768 / 1366 px 各自一个**全新工作区**，全部通过 |
| 截图 | 同上，`STUDIO_QA_SHOTS=<目录>` | 390 与 1366 各 5 张，见[候选截图](candidate/) |

`studio.journey` 在随机临时目录启动真实 uvicorn 回环服务，用 HTTP 客户端操作；首次来源经过**队列 + 自动发布入口**（`sync.due()` 与 `api.tick()`）完成，而不是手工调用刷新和发布。唯一被替换的外部依赖是订阅/规则的上游抓取（合成响应）；SQLite、编译器、发布事务、交付适配、设备 feed、版本资源、转换、备份恢复都是真实代码。输出只含脱敏摘要，失败退出码非零。

## 4. 上一轮终验 R01–R12 的返工对照

每个编号都有断言正确行为的回归（`studio/tests/test_regressions.py`），并已用终验报告的复验脚本复跑观察。

| 编号 | 修复 | 回归测试 | 复跑后的观察 |
| --- | --- | --- | --- |
| R01 设备拿到旧密码 | Apple 目标统一按客户端能力筛掉无法表达的节点（`delivery.apple_output`），改密后的新凭据随新发布到达设备；沿用前校验凭据 | `test_r01_device_receives_the_rotated_credential` | `retention.py`：`retained: None`、`old_credential_reissued: False`、新密码在共享与设备产物中 |
| R02 正常发布使旧订阅失效 | 所有上一版可交付地址受保护；沿用必须通过凭据、撤销、资源与“不放宽去向”检查（拒绝 > 代理 > 直连） | `test_r02_direct_only_legacy_address_survives_an_untranslatable_rule`、`test_r02_retention_is_refused_when_it_would_loosen_the_destination` | `legacy_target.py`：发布后同一 URL 仍 200；换成 REJECT 规则时本次发布 422 |
| R03 新地址返回旧语法 | `feed_entry` 比对设备当前格式与已发布目标，不匹配返回 409；生命周期按内容版本与格式归因 | `test_r03_a_reissued_format_is_not_served_before_publishing_it` | `devices.py`：`new_status: 409`、`body_is_yaml: false`、`stage: draft` |
| R04 原样保存撤销线路拒绝 | `intent_save` 复用未改动的受管规则 ID，保留线路覆盖、排序与默认组成员 | `test_r04_resaving_an_unchanged_business_keeps_ids_and_carrier_overrides` | `policy.py`：移动仍 `REJECT`、默认仍 `会议`、`stable rule id: True` |
| R05 声称全部直连 | 领取页用**已发布**的意图与产物计算；存在明确指向代理的规则时返回 `direct_with_exceptions` 且不可领取 | `test_r05_claim_state_follows_the_published_content_not_the_draft`、`test_r05_an_explicit_direct_intent_is_claimable_when_it_is_really_direct` | `readiness.py`：草稿阶段仍 `ready`；发布后 `direct_with_exceptions`、`claimable False` |
| R06 首次接入选偏好丢表单 | 向导内切换偏好不导航；纯直连可无来源提交；失败保留表单与原因 | 浏览器门禁（三种偏好切换、失败保留、取消重进） | 首条提交路径使用非默认的“按业务分流” |
| R07 未就绪设备仍显示导入 | 设备状态、复制、导入、地址链接全部由该设备已发布产物计算，并在卡片写明原因 | 浏览器门禁（无节点 macOS 设备） | `state=no_proxy`、复制禁用、无导入、原因可见 |
| R08 历史确认当作当前 | 生命周期按设备实际内容版本归因；旧确认标为“上次确认 #N，当前 #M 未知”；列表与详情一致 | `test_r08_an_older_confirmation_is_not_the_current_one` | `stage=published`、`stale_confirmation=true`、未发布设备两处都是 `draft` |
| R09 派生目标刷新丢失 | `/api/state` 公布已发布交付目录；加载时按可编辑或已发布目标校验，不回落 | `test_r09_read_only_delivery_profiles_are_part_of_the_known_targets` + 浏览器深链/刷新 | Linux、OpenWrt 刷新后仍在原目标 |
| R10 不能选择同引擎应用 | 设备记录应用 ID 与内核；同一格式换应用保留地址，导入链接按应用生成 | `test_r10_the_device_remembers_its_application_and_keeps_a_stable_address` + 浏览器 FlClash ↔ Clash Meta | 地址不变，导入协议跟随应用 |
| R11 长连接重复计数 | 按连接身份去重（只存加盐摘要），重叠快照只算一次 | `test_r11_overlapping_snapshots_count_each_connection_once` | 12 + 13（重叠 12）→ 接受 12 + 1，样本 13，无建议 |
| R12 回放内容与位置 | YAML `ipcidr` 规则集转成 `IP-CIDR`；假设命中按最终产物实际行号 | `test_r12_parseable_ip_cidr_rule_sets_and_real_positions` | 10.1.2.3 命中 `RULE-SET`；假设兜底位置为 3 |

## 5. 需求对照（A–E）

状态：**已实现且验证** = 有自动化断言并实际跑过；**已实现待环境验证** = 代码完成但缺容器/核心/真机；**阻塞** = 缺设施。

| ID | 状态 | 主要证据 |
| --- | --- | --- |
| A1 规则去重 | 已实现且验证 | `test_dedupe_*`、journey A1-a/A1-b；服务端 `rule_dedupe` 再证明 |
| A2 托管值往返 | 已实现且验证 | `test_managed_resource_setting_survives_an_unchanged_save` + 浏览器原样保存读回 |
| A3 顺序差异 | 已实现且验证 | `test_preview_reports_positions_and_sample_changes_for_a_pure_reorder`、journey A3 |
| A4 初始出口 | 已实现且验证 | `test_first_source_snapshot_becomes_the_default_exit`、`test_empty_workspace_is_not_proxy_ready_but_direct_intent_is_claimable`、journey |
| B1 首次接入 | 已实现且验证 | 浏览器：冷启动、向导内切换偏好、失败保留、纯直连无来源 |
| B2 合理默认值 | 已实现且验证 | `test_intent_compiles_explainable_direct_proxy_and_reject_samples`、`test_must_proxy_business_rejects_...`、R04/R05 |
| B3 统一目标 | 已实现且验证 | 浏览器跨页/刷新/后退、R09、`test_device_token_reads_only_its_own_target_...` |
| B4 导航与应用切换 | 已实现且验证 | 浏览器四宽度、R10、可选目标逐目标报告 |
| B5 实际用网应用 | 已实现且验证 | `test_business_process_rule_is_reported_unsupported_where_it_cannot_run`、journey 手机无进程规则 |
| C1 设备身份与地址 | 已实现且验证 | `test_device_binding_...`、`test_network_change_...`、`test_one_device_exception_...`、R03/R10 |
| C2 发布目标与原子性 | 已实现且验证 | `test_optional_client_failure_...`、`test_a_previously_working_optional_target_is_protected`、R01/R02、journey 保护用例 |
| C3 托管与故障 | 已实现且验证 | `test_managed_source_survives_...`、`test_external_source_...`、journey 超时/空响应/重启（上游为合成替身） |
| C4 生命周期与回退 | 已实现且验证 | `test_download_and_confirm_...`、`test_version_locked_resources_...`、`test_schema_initialization_is_idempotent`、R08、journey 重启与配对恢复 |
| D1 解释与回放 | 已实现且验证 | `test_replay_explains_...`、`test_replay_compares_networks_...`、R12 |
| D2 真实反馈入口 | 已实现且验证 | `test_feedback_requires_...`、`test_feedback_rejects_...`、R11；解析与归因为真实代码 |
| D3 建议与撤回 | 已实现且验证 | `test_evidence_suggests_...`、`test_hot_broad_rule_...`、`test_zero_hits_...`、journey 建议→发布→撤回 |
| E1 基础门禁 | 本地项通过；容器/核心待环境 | 第 3 节；复跑 `docker build`、`offline-conversion-check.sh`、`image-check.sh` |
| E2 产品任务门禁 | 通过并接入 CI | `python -m studio.journey` 255 项断言；四宽度浏览器 |
| E3 真机边界 | 卡片已交付，全部待验证 | [E3 真机验收卡](E3-真机验收卡.md) |

**旧用例的契约更新**（保留断言强度，按本轮需求改变期望）：

- `test_pinned_native_...`：无法表达的节点被筛掉并重新构建（不再沿用旧文件），改密后的凭据进入新文件；删除来源的节点不会被沿用文件重新签发。
- `test_optional_client_failure_...`：不可表达节点的可选格式仍然可交付（直连兜底、`incompatible` 计数），领取页显示 `no_proxy` 而不是误报就绪。
- `test_publish_keeps_working_client_...`：无法表达的规则在“不放宽去向”时沿用旧文件并注明版本；放宽时阻断（R02）。

## 6. 状态与限制

- 必须自动项**全部通过**：pytest 88、qualify 68 组合、journey 255 断言、svelte-check 0/0、前端 3 项、构建成功、四宽度真实浏览器。
- 本机没有 Docker、Mihomo 核心与 OmniSub：候选镜像构建、离线转换校验、`STUDIO_REQUIRE_CORE=1` 严格矩阵、`image-check.sh` 容器回放**未执行**，不能记为通过。生产发布前必须在具备容器的隔离环境复跑。
- 所有真机项**待验证**；没有用户手机、桌面客户端或真实订阅的证据。
- 反馈入口的信任边界：提交者是已认证的编辑者，Studio 用设备令牌的下载记录和内容版本归因，但没有客户端签名；不可信提交会被版本、连接去重与时间窗拒绝，仍不能证明设备真实运行过。
- `qualify` 与 `journey` 在无核心环境下跳过 Mihomo 核心校验（缺少二进制时放行，`STUDIO_REQUIRE_CORE=1` 才强制失败），交接不把它算作已校验。
- 跨代码版本的升级用例由终验报告的 `upgrade.py`、`legacy_target.py` 覆盖；本仓库的门禁用“旧形态的发布记录”（无 `rule_ids`、无 `egress`）模拟旧库，未在真实历史库上演练。

## 7. 给终验者的一行接手说明

`请对 dev/device-journey 的候选 HEAD（代码提交 af2e801 + 本文档提交）独立终验；工作树 /Users/astral/Workspaces/MagicPanel，交接 /Users/astral/Workspaces/MagicPanel/studio/docs/audits/2026-11-29/HANDOFF.md，从 python -m studio.journey 开始，真机待验：Android/桌面导入、两条网络、Surge/Shadowrocket 实际安装、Mihomo 本地反馈导出。`
