# MagicPanel Studio

当前工作区使用六个主菜单。入口与数据模型见[配置管理改版验收](docs/配置管理改版验收.md)。

独立的订阅、平台模板与分流管理应用。前端使用 Svelte、TypeScript 和 Vite，后端使用 FastAPI 与 SQLite。平台模板、客户端适配与线路方案分别维护，发布时生成完整配置。

[v2 功能总览与五张图](../README.md)介绍早期版本的页面、各平台支持的客户端、一次发布的验收结果，以及下一轮优化建议。

| 你想做的事 | 从哪里开始 |
| --- | --- |
| 第一次让手机按预期上网 | 在「节点管理」接入机场或添加手动节点，到「配置管理 → 生成订阅」选平台和客户端即可复制地址；需要独立线路时另存个性配置。 |
| 给使用自有模板的 OpenClash 提供节点 | 在「配置管理 → 我的配置 → 纯节点订阅」选 Mihomo，复制纯节点地址。只输出已发布且近 24 小时通过检测的适配节点。 |
| 清理旧记录 | 「系统维护」的发布记录和操作记录每页 10 条；管理员可分别清空，生效发布记录保留。 |
| 让某类业务或某家运营商走另一个出口 | 「分流策略」填写业务域名/进程与线路例外；设备自己的例外在设备行的「更多 → 线路例外」里。 |
| 确认一条请求会走哪里、修改后会不会变 | 「规则管理 → 回放与解释」选设备、应用、线路和版本，输入域名/IP/端口/进程查看首个可判定的命中。 |
| 确认修改是否已经送达 | 「系统维护」发布后在设备行查看「已发布 → 设备已拉取 → 设备已确认」；打开「更多 → 回执与反馈」可导入 Mihomo 本地连接快照，用于有证据的调序建议。 |

![订阅页面](docs/preview/订阅-桌面暗色.png)

- [节点检测、分类策略与发布验收](docs/节点检测与发布验收.md)
- [候选版本交接：实现、证据与复跑命令](docs/audits/2026-11-29/HANDOFF.md) · [真机验收卡](docs/audits/2026-11-29/E3-真机验收卡.md)
- [个人多设备体验全域审计：问题复现与重构建议（2026-11-29）](docs/audits/2026-11-29/README.md)
- [自主开发任务书与终验标准](docs/audits/2026-11-29/自主开发任务书.md) · [给开发 Agent 的启动提示词](docs/audits/2026-11-29/开发启动提示词.md)
- [生产交付与四引擎兼容矩阵](docs/生产交付与兼容矩阵.md)
- [用户任务与页面](docs/product.md)
- [架构、数据与恢复](docs/architecture.md)
- [开发验证、安装与发布](docs/delivery.md)
- [统一订阅使用说明](docs/订阅与分流设计报告.md)
- [平台模板与线路方案](docs/platform-experience.md)
- [客户端导入与规则管理](docs/界面与规则管理验收.md)
- [客户端适配与协议字段](docs/客户端交付与界面二期.md)
- [独立订阅转换工具](docs/独立订阅转换工具.md)

## 界面预览

截图使用演示数据；支持范围以当前客户端目录及发布校验结果为准。

| 手机订阅 | 手机转换 |
| --- | --- |
| ![手机订阅](docs/preview/订阅-手机暗色.png) | ![手机转换](docs/preview/转换-手机浅色.png) |

[桌面转换](docs/preview/转换-桌面浅色.png) · [桌面模板](docs/preview/平台模板-桌面.png) · [手机模板](docs/preview/平台模板-手机.png) · [手机规则](docs/preview/客户端规则-手机.png)

## 本地门禁

```sh
python -m pytest -q studio/tests        # 后端契约与回归
python -m studio.qualify                # 7 个交付平台、5 种格式、68 个实际组合
python -m studio.journey                # 从空临时库跑完整产品任务（回环 HTTP + 合成上游）
cd studio/client && npx --no-install svelte-check --no-tsconfig && node --test tests/*.test.mjs && npm run build
STUDIO_TEST_PYTHON="$(command -v python)" bash studio/ops/browser-check.sh   # 四个宽度，每次全新工作区
```

`studio/` 是独立源码与交付单元；仓库根目录的旧应用、数据库和部署脚本不属于 Studio。真实环境的地址、部署回执与恢复材料由维护者在本地保存。
