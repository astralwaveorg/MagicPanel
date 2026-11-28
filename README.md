# MagicPanel Studio（v2）

MagicPanel Studio 把节点、分流规则和平台模板编译成设备能直接使用的订阅。维护者发布一次，设备沿用原地址更新。Mihomo、Stash、Surge 和 Shadowrocket 各自生成配置；节点链接在内网的自部署 [OmniSub](https://github.com/astralwaveorg/OmniSub) 中转换。

**给设备用：** 管理员登录「订阅」，选平台、客户端和线路，复制地址、扫码或直接导入。比如 Android 上的 FlClash 选 Mihomo；Apple TV 上的 Stash 在电视端添加订阅。**临时合并机场或换格式：** 进「订阅转换」，生成可单独刷新和撤销的地址。

[Studio 使用与开发手册](studio/README.md) · [客户端兼容与验收](studio/docs/生产交付与兼容矩阵.md) · [自部署、备份与回滚](studio/docs/delivery.md)

![图 1：正式订阅从工作区发布，临时转换有自己的更新地址，不修改模板或发布记录。](studio/docs/preview/capabilities/subscriptions.png)

## 九个页面分别管什么

| 页面 | 能做什么 | 什么会生效 |
| --- | --- | --- |
| 订阅 | 按平台、客户端、线路取配置；复制、扫码或唤起应用；查看节点数、筛除和空组提示 | 只读已发布版本。统一地址可带参数，名称只改下载文件名；轮换共享密钥会影响所有使用它的设备。 |
| 订阅转换 | 合并 HTTPS 订阅、节点链接或 YAML，筛选、改名、排序，生成 17 种格式的独立地址 | 不写正式节点库，也不经过正式发布的逐节点联网检测。客户端取用超过一小时的缓存时尝试更新，失败保留上次结果。 |
| 平台模板 | 复制已有模板，或导入完整 Mihomo/Stash YAML；调整平台设置、组和规则，预览差异 | 初始模板按 Windows、macOS、iOS、Android、Apple TV 区分。同一模板可服务多台设备，无需为每家运营商复制一份。 |
| 分类策略 | 维护业务组，选择手选、故障切换、延迟优选等方式；增删成员、调整顺序、查引用 | 候选顺序属于策略组。把节点移到节点列表第一行，不会让流量优先走它。 |
| 线路方案 | 从默认值或现有方案开始，调整某家运营商的候选顺序、规则先后和去向 | 设备通过订阅参数选择线路。没有覆盖项就继承默认策略，不根据来访 IP 自动改路。 |
| 规则管理 | 按「客户端规则 → 远程规则 → 规则条目 → 仓库规则集」维护；批量移动、查引用、启停、检查冲突、导入导出、核对客户端生效顺序 | 排目录只整理显示；移动匹配条目才改变优先级。仓库文件提交后，还要应用到草稿、确认规则引用并发布。 |
| 节点来源 | 绑定和刷新机场，手动录入 VPS 或粘贴节点，处理别名、引用、排序、启停和复检；按客户端指定替代节点 | 来源节点跟随快照，独立节点可自行改密。凭据或握手参数变化后，原来的通过记录不能继续使用。 |
| 发布记录 | 预览差异、试构建全部组合、手动或自动发布、恢复合格的历史版本 | 试构建不影响正式订阅。发布会同时固定配置与所引用的规则资源。 |
| 运行状态 | 查看来源异常、备份、空组及操作记录；管理员可管理账号、角色，恢复最近 30 次编辑中的一版草稿 | 恢复草稿会暂停自动发布；不会立即替换设备订阅。服务器已提供文件，也不代表客户端已经应用。 |

面板默认暗色，可切浅色。配置助手能起草域名规则、建议节点分组并解释校验结果；建议须经人确认才写入草稿。账号分为管理员、编辑者、发布者和只读四类，只有管理员能取统一订阅密钥。详见[各页面与权限](studio/docs/生产交付与兼容矩阵.md)。

## 节点怎样进入正式订阅

新增或修改来源地址会排队首抓。**立即刷新**会重新请求上游；新名单有效且引用完整，即使节点数明显减少也接受。空响应、解析失败或关键引用断开时，保留上次快照。**解除绑定**保留节点并停止更新；**删除来源**会清理所属节点和组成员，再排队刷新其他来源。有直接依赖时，需先更换引用。

手动录入支持 Hysteria2、Trojan、Shadowsocks、VLESS Reality、AnyTLS 和 SOCKS5。服务端通过指定节点请求固定 HTTPS 地址，收到 204 才记为通过。通过的节点通常每 6 小时复查，失败节点每小时重试；新发布只接受 24 小时内的结果。客户端随后按自身能力筛选：例如 Hysteria2 在 Stash 使用 `auth`，在 Mihomo 使用 `password`，不能把同一份 YAML 原样下发给两个引擎。

![图 2：发布 #8 验收时，294 组公网连接参数中，246 组通过、47 组失败、1 组无法检测。2 条专用 WireGuard 路径单列。](studio/docs/preview/capabilities/node-checks.png)

发布会保留其余合格成员原有的顺序；空组拒绝连接，不会悄悄改走直连。服务端的 204 只证明当次从部署网络经该节点能够连接，不证明移动网络上的速度、某项业务的可用性或 WireGuard 能否回家。见[检测与发布条件](studio/docs/节点检测与发布验收.md)。

## 怎样做运营商分流

比如，同一业务在电信上适合节点 A，在移动上适合节点 B：先在「规则管理」把域名指向业务组，再在「分类策略」设置默认候选 A → B，最后只在「线路方案 → 移动」改为 B → A。发布后分别取默认与移动两份订阅，检查这个组的顺序。节点列表排序、订阅参数 `sort`、下载文件名都不会改变故障切换优先级。

![图 3：域名规则指向业务组；默认候选为 A、B，移动线路单独覆盖为 B、A，发布后核对两个结果。](studio/docs/preview/capabilities/routing.png)

规则按首条命中生效，兜底留在末尾。批量移动保留选中条目之间的顺序。调整远程规则目录、调整模板中的 `RULE-SET` 引用、修改规则集正文分别影响不同对象；MRS 可调整引用位置，不能在面板逐条编辑二进制正文。见[规则和顺序管理](studio/docs/界面与规则管理验收.md)。

## 平台、客户端与导入方式

![图 4：Windows、Android、Apple TV 支持 Mihomo 和 Stash；macOS 另有 Surge；iOS 再加 Shadowrocket；Linux 和 OpenWrt 使用 Mihomo。](studio/docs/preview/capabilities/client-matrix.png)

| 平台 | 正式订阅格式 | 导入方式举例 |
| --- | --- | --- |
| Windows | Mihomo、Stash | Clash Verge Rev、FlClash 或 Stash 可从面板打开；也可复制地址。 |
| macOS | Mihomo、Stash、Surge 6、Surge 5 兼容 | 按安装的客户端选择，如 ClashX.Meta、Stash 或 Surge。 |
| iOS / iPadOS | Mihomo、Stash、Surge 6、Surge 5 兼容、Shadowrocket | Shadowrocket 应导入远程**配置**；与独立工具的纯节点订阅区分。 |
| Android | Mihomo、Stash | FlClash、Clash Meta for Android 等可直接导入；Stash 使用复制地址。 |
| Apple TV | Mihomo、Stash | 在电视端添加远程配置。 |
| Linux / OpenWrt | Mihomo | Linux 可按客户端唤起；OpenWrt 在 OpenClash 或 Nikki 内添加，DNS 和透明代理仍由路由器管理。 |

统一订阅使用 `platform`、`type`、`network` 选配置，例如 `?platform=windows&type=mihomo&network=telecom`。YAML 可按需使用 `list`、`sort`、`scv`；`tfo` 只适用于 Mihomo。Surge 和 Shadowrocket 使用各自的原生配置，不接受 YAML 专用开关。独立工具还有 sing-box、Quantumult X、Loon 等输出，但它们不属于上表的正式发布矩阵。见[统一订阅参数](studio/docs/订阅与分流设计报告.md)和[独立转换工具](studio/docs/独立订阅转换工具.md)。

## 发布、验收与后续优化

![图 5：从草稿到候选检查、正式版本、客户端更新。阻断性错误保留上一版，设备是否真正应用仍需设备侧证据。](studio/docs/preview/capabilities/release.png)

**验收快照：2026-11-29 03:39（北京时间），订阅发布 #8。** 以下是一次部署的脱敏汇总，不是新安装的默认值。草稿修订、应用提交和订阅发布号分别计数：节点健康变化也可能触发新的自动发布，而不需要用户再编辑一次。

| 核对项 | 当次结果 |
| --- | --- |
| 配置与资源 | 从正式入口下载了 17 个平台与格式组合 × 4 条线路，共 68 份配置；均来自 #8，无旧版回退。140 份被引用资源的 SHA-256 全部吻合。 |
| 节点可用性 | 按连接参数去重，294 组公网候选中 246 组通过、47 组失败、1 组无法检测。另有 2 条专用 WireGuard 路径，未计为公网通过。 |
| 运营商差异 | 产品支持覆盖，隔离演练也读回过不同的候选顺序；此次生产的三个运营商均继承默认。17 个组合中，每组四条线路的基础配置摘要都相同。 |
| 来源更新 | 自动发布开启，5 个来源在 Studio 中均为手动刷新；另有独立任务跟随已发布的来源构建。自动发布、来源刷新和节点复检是三件事。 |
| 客户端边界 | 12 份 Apple 配置中含无候选的组：Shadowrocket 的「低配备用」，Surge 5 兼容的「低配备用」「德国自动」。这些组拒绝连接，同一配置里的其他可用组不受影响。 |
| 尚待真机确认 | 配置下载、字段检查和资源校验通过；没有据此认定每台设备均已应用配置，也未将公网检测当作运营商体验或内网回家验收。 |

下一轮建议继续迭代 v2，按以下顺序验证：

1. **先做一组电信与移动对照。** 根据两网真实业务结果设置候选，读回两份订阅，核对只有目标组改变，再在真机确认首选和故障切换。联通没有实测数据时保留继承。
2. **明确各来源由谁更新。** 区分 Studio 定时刷新、人工刷新和跟随既有构建。先接管一个来源，验证新增、删除、改密和组归属，再处理其余来源。
3. **处理 Apple 空组。** 为实际使用的组指定符合地区和认证要求的替代节点；确需拒绝的组写明原因，不降低证书或认证要求来补数量。
4. **补设备回执。** 记录平台、客户端版本、运营商、订阅版本、命中规则和业务结果；WireGuard 单独验证能否访问预期内网服务。

<details>
<summary>旧版 MagicPanel 使用与开发说明（仅供查阅）</summary>

一份策略，编译成各家客户端能直接用的订阅配置。

MagicPanel 是个自托管的代理订阅配置服务：把机场订阅、规则集、分流规则、策略组、节点来源统一维护在一处，按客户端（Stash / Mihomo）编译成产物，发布出去，每台设备拿一个固定地址自动更新。

**文档**：[使用文档](docs/使用文档.md) ·
[开发文档](docs/开发文档.md) ·
[配置文档](docs/配置文档.md) ·
[部署文档](docs/deployment/1Panel-Docker-部署.md) ·
[在线阅读](https://astralwaveorg.github.io/MagicPanel/)（推 main 自动发布，配置见 `.github/workflows/pages.yml`）

## 它是什么

- **一个容器**：FastAPI + SQLite，前端 Vue3 编译进镜像，运行时只管数据目录。
- **两个入口**：根路径 `/` 是门户页（输 4 位 PIN 就能看订阅地址），`/admin` 是管理端。
- **一条流水线**：抓取上游 → 编译产物 → 校验 → 发布 → 设备按地址拉取。
- **一份数据**：多位维护者共享同一套策略，账号只决定谁能改。

## 它不做什么

- 不开发代理内核，不做流量中转。
- 不提供旁路由，不做透明代理。
- 不做公网 SaaS：设计前提是自托管、数据不出门。

它产出的是**给 Stash / Mihomo / OpenClash 消费的配置**。家庭部署里，路由器上的
OpenClash 拿这份配置做全屋透明代理与分流——那是消费方，不是本服务的一部分。

## 多套分流方案

策略组与分流规则支持**多套「方案」（variants）**：每个方案是一套完整、独立的
组与规则副本，构建时每个方案各出一份产物，订阅地址用 `?variant=<方案名>` 选择。

- 未指定方案时使用默认方案。修改或停用其他方案前，先核对现有设备的订阅选择；
- 门户页设备卡片上复制地址 / 下载文件 / 一键导入 / 二维码 / 预览源码
  全部联动；不带参数的地址永远是默认方案，老订阅不受影响。

设计与约束见 [方案设计](docs/reference/方案设计-多套分流方案.md)。

## 有什么

| 页面 | 干什么 |
| --- | --- |
| 系统概览 | 生产版本、节点可用率、设备、策略规模、连接状态五块瓦片 + 运行状态自检 |
| 节点来源 | 机场订阅抓取与快照留存（支持自定义请求头、上传订阅文件、从 curl 导入）；本地单节点（自建、家宽、机房、专线）手动录入 |
| 规则来源 | 远程或内联的规则集，独立抓取与验收 |
| 策略组 | select / url-test / fallback / load-balance / relay，按来源聚合节点；支持多套**分流方案**，页头切换 |
| 分流规则 | 域名、IP、进程、规则集，按序匹配；可限定引擎平台、具体设备与所属方案 |
| 基础配置 | 引擎平台（tab 1）+ 产物配置（tab 2）：引擎默认配置 → 引擎平台配置 → 设备独立配置三层；平台扩展在平台卡片里 |
| 拓展模块 | 可复用的 YAML 片段（Stash 磁贴、Mihomo TUN、DNS 策略、脚本改写……） |
| 设备管理 | 每台设备一个固定订阅地址，一个订阅环境；拖拽排序；标注配置是否已更新；**点设备标题可预览配置源码**（YAML 语法高亮，走 `?preview=1`，不记拉取、不加 `#SUBSCRIBED`） |
| 自主维护 | magic-sets 仓库的文件管理器：语法高亮编辑、YAML 校验、提交与同步 |
| 构建发布 | 产物快照、校验结果、发布与回滚、版本对比；「自动构建发布」是页内第二个 tab（定时抓取、测速，策略有变化就自动构建并发布） |
| 审计日志 | 谁在什么时候改了什么 |
| 设置 | 账号与 PIN、头像、备份与恢复、WebDAV、测速核心 |

每个页面的按钮、字段和边界条件都写在 [使用文档](docs/使用文档.md) 里。

## 快速开始

### Docker（推荐）

```bash
git clone git@github.com:astralwaveorg/MagicPanel.git /opt/magicpanel
cd /opt/magicpanel
docker compose up -d --build
docker compose ps          # STATUS 应为 healthy
```

编排文件把数据目录 `./data` 挂到容器 `/app/data`，里面是数据库、主密钥、构建产物和测速核心，**记得纳入备份**。容器只监听 `127.0.0.1:47100`，对外由反向代理接管 TLS。

完整步骤（1Panel、反向代理、备份、升级）见 [部署文档](docs/deployment/1Panel-Docker-部署.md)。

### 裸机运行

```bash
npm install && npm run build                  # 前端产物要编进包里
./scripts/package.sh                          # 产出 dist/magicpanel-<时间戳>.tar.gz
tar xzf dist/magicpanel-*.tar.gz && cd magicpanel
./run.sh                                      # 自动建虚拟环境装依赖，监听 127.0.0.1:8000
```

生产环境请放在反向代理之后启用 HTTPS，并在「设置」里填对外基础地址。

### 本地开发

```bash
python3 -m venv .venv && .venv/bin/pip install -r server/requirements.txt
npm install
npm run dev        # 前端 127.0.0.1:7100，API 127.0.0.1:8000，已代理 /api 与 /feed
```

打开 <http://127.0.0.1:7100/admin>，第一次访问会引导创建第一位维护者账号。

### 测试与检查

```bash
((cd server && ../.venv/bin/python -m pytest tests -q))   # 后端测试
npm run test:ui                                        # 前端测试（vitest，含 16 视图冒烟）
npm run build                                          # 前端构建
python3 scripts/check_secrets.py                       # 凭据扫描
python3 scripts/gen_api_docs.py --check                # 接口清单是否过期
```

CI（`.github/workflows/ci.yml`）跑后端测试 + 前端测试 + 前端构建 + 凭据扫描；
本地提交前钩子（`git config core.hooksPath scripts/hooks`）跑凭据扫描与空白检查。

## 订阅长什么样

设备拉到的 `config.yaml` 由四层合并而成，优先级由低到高：

1. **基础配置** —— 引擎默认配置 → 引擎平台配置 → 设备独立配置，三层各自只存改动过的部分
2. **结构化内容** —— 节点、策略组、分流规则，由各自页面维护，任何配置层都不许覆盖
3. **拓展模块** —— 启用的 YAML 片段，与引擎匹配后深度合并（字典递归、列表追加）
4. **平台扩展** —— 单个引擎平台自己的片段，最后应用

订阅地址带令牌，令牌可随时轮换；旧地址立即失效，客户端换新地址即可。
带 `?variant=<方案名>` 时下发对应方案的产物，不带就是默认方案。

## 仓库结构

```text
server/app/            后端
  routers/              HTTP 接口（按业务分文件）
  services/             抓取、测速、发布、调度、备份
  compiler/             产物编译与校验
  db.py                 表结构与迁移
src/                    前端（Vue3 + Element Plus），views/ 里一个页面对应一个文件
scripts/                部署、备份、自检、策略快照脚本
policy/snapshots/       线上策略的无凭据快照（规则顺序 / 策略组 / 规则来源）
docs/                   文档
android/                管理端的安卓壳
official-example/       官方配置样例，核对引擎默认配置用
```

旧版策略快照属于部署数据。通用导入、导出与恢复边界见[快照说明](policy/snapshots/README.md)。

## 开发与发布

**开工前先对齐代码**：仓库是唯一事实源，NAS 上的 `/opt/magicpanel` 是部署副本。

```bash
git pull --ff-only                              # 拉最新
git status --short                              # 应为空，脏工作区会把半成品发上去
```

本地自检与发布：

```bash
(cd server && ../.venv/bin/python -m pytest tests -q)     # 后端测试
npm run build                                            # 前端产物（输出到 server/app/static）

./scripts/deploy.sh            # 测试 → 同步代码 → 重建容器 → 健康检查 → 数据自检 → 域名验证
./scripts/deploy.sh --fast     # 跳过测试，适合只改前端时快速验证
./scripts/release.sh [版本]    # 打包 → 打标签推送 → 配了 GITHUB_TOKEN 时自动建 Release
```

`release.sh` 要求工作区是干净的（改动先提交），并会自己跑一遍后端测试。

### 两类改动，生效方式不同

| 类型 | 内容 | 怎么生效 |
| --- | --- | --- |
| 代码 | `server/`、`src/`、`scripts/` | `deploy.sh` 重建容器后立即生效 |
| 策略数据 | 规则、策略组、规则来源（数据库里） | 必须再走一次「创建构建 → 发布测试 → 发布生产」 |

**代码改完只是让面板跑新代码，订阅内容要生效还得发一版。** 渲染器（`compiler/render.py`）
的改动也算策略侧——自动构建的指纹只看策略快照，不看渲染器代码，必须手动发一次。

### 部署后怎么确认

在部署主机运行 `docker compose ps`，核对实际运行镜像修订，并通过自己的反向代理访问管理端或受影响接口。若改动影响订阅，另用测试设备核对产物；普通健康检查不验证分流。

更细的流程、约束与核对清单见 [AGENTS.md](AGENTS.md)（Agent 必读）与
[开发文档](docs/开发文档.md)。

## 安卓客户端

管理端的 Android 原壳（Kotlin + WebView），源码在 `android/`，产物 `dist/MagicPanel-1.0.2.apk`（`dist/` 不入库，需自行构建）。

- 回到门户首页：点侧边栏的 logo 标题
- 刷新走工具栏按钮，不用下拉手势
- 包名 `top.magichub.panel`，minSdk 24 / targetSdk 35，已签名
- App 内「⋮ → 面板地址」可切换部署地址，不用重新打包

构建与签名说明见 [android/README.md](android/README.md)。

## 文档

| 文档 | 给谁看 | 内容 |
| --- | --- | --- |
| [使用文档](docs/使用文档.md) | 使用者 | 每个页面的完整操作说明 |
| [开发文档](docs/开发文档.md) | 维护者、Agent | 架构、改动落点、测试与发布流程 |
| [配置文档](docs/配置文档.md) | 维护者、Agent | 配置的数据结构与修改路径 |
| [开发规格](docs/development/MagicPanel-开发规格.md) | 维护者 | 已实现细节的完整规格 |
| [产物构成](docs/development/MagicPanel-构建与发布-产物构成.md) | 维护者 | 一次构建固化了什么 |
| [接口清单](docs/development/接口清单与安卓客户端说明.md) | 维护者 | 全部接口与安卓壳约定 |
| [部署文档](docs/deployment/1Panel-Docker-部署.md) | 部署者 | 1Panel + Docker 上线步骤 |

## 说明

仅供个人与家庭内部使用。仓库里的机场订阅、节点凭据与设备令牌属于使用者自己的数据，别提交到公开仓库——`scripts/check_secrets.py` 会在推送前拦一次。

</details>
