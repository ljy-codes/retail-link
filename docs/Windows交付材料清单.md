# Windows 全新实现：交付材料清单

更新：2026-12-02。范围：Windows 0.2.24，全新安装，配对 Mac 0.2.23。

## 文档与实现基准

本次用户要求优先；Windows 实现规格是执行入口。新文档高于旧代码、旧测试和旧 README；功能、交互、公式、图标与当前 Mac 定稿一致。旧版本兼容、旧数据转换、覆盖升级、降级、旧版本恢复计划全部排除。本版本正常运行产生的历史快照、核算记录、导出备份和同版数据包仍按功能契约验收。

本轮冻结共享代码来源为 Mac 提交 `bed5ce9624c0a89f557d966afb6d6111f8fc35dc`；当前 main 参考提交为 `d301e04fba797e6e3f772c1a1f5062bcef33a949`。Mac 的 `web/ui-foundation.css` 比该 main 多了详细区折叠样式，起步包包含 Mac 定稿的完整文件，按逐文件哈希校验。文档、合成数据和脚本为本轮补充内容，具体字节由 `windows-handoff-manifest.json` 冻结；不能把未提交的材料误称为上述提交中已有。

执行方先校验材料，再导入自己的新 Windows 工作区。不要整分支合并，不读取归档旧 Windows 实现作为开发依据。后续共享代码变化必须重新生成起步包、截图和清单，不能只更换 README 的链接。

## 起步包包含什么

| 材料 | 作用 | 约束 |
| --- | --- | --- |
| `README.md`、`AGENTS.md`、`LICENSE` | 执行入口、维护边界、授权 | 使用起步包内版本 |
| 实现规格、功能契约、视觉基线、对接说明、本清单 | 确定功能、栈、交互、安全与验收 | 文档优先于实现 |
| `server.py`、`backend/`、`web/` | 与 Mac 定稿同源的业务和页面 | 原样使用，逐文件 SHA-256 |
| `requirements.txt`、`desktop/release.json`、`desktop/shared_payload.py` | 依赖、版本与载荷生成 | 不手工裁剪业务文件 |
| A02 SVG 与参考 ICO | 品牌资源 | ICO 七帧且哈希一致 |
| `tests/` 与 `scripts/run_windows_acceptance.py` | 新需求适用测试 | 入口单列旧版本与平台排除原因 |
| `docs/设计/golden/`、采集脚本 | 固定虚构数据、时钟、截图、文案和布局 | Mac 共享 web 的实际渲染；引擎见元数据 |
| 导出/校验/对比脚本 | 材料完整性与可复现验收 | 非 Windows 实机通过证明 |
| `windows-handoff-manifest.json` | 源提交、共享树摘要、材料逐文件哈希 | 缺文件、多文件、改字节均拒绝 |

起步包不携带 `desktop/windows/` 旧实现或 `desktop/macos/` 原生实现，不携带用户业务文件、凭据、运行数据、历史安装包或浏览器登录态。Windows 原生壳、安装器与卸载器由 Windows 端依规格新建。

## 生成与校验

在补充材料的源工作区执行（Python 3.12 或更新版本）：

```sh
python scripts/export_windows_handoff.py --output /目标目录/零售通-Windows全新实现起步材料.zip
python scripts/verify_windows_handoff.py /目标目录/零售通-Windows全新实现起步材料.zip
```

导出只创建新文件，目标存在时拒绝覆盖；共享生产代码存在未提交改动时拒绝冻结。压缩包内部使用相对路径；必须校验完整清单后再使用。清单证明材料完整性，不能替代受信交付渠道或数字签名。

Windows 端解压到新建的空工作区后执行：

```powershell
python scripts/verify_windows_handoff.py .
python -m venv .venv
.venv\Scripts\python.exe -m pip install -r requirements.txt
.venv\Scripts\python.exe scripts/run_windows_acceptance.py --help
```

实际共享回归用该入口的 `--shared` 模式，并输出 JSON 结果。不以某个固定测试数量判定完成；总数必须等于通过、跳过、失败、错误之和。平台检查未执行必须写 `pending`。

## 运行时与构建环境

| 项目 | 来源/版本 | 验证方式 |
| --- | --- | --- |
| .NET SDK | 10，目标 `net10.0-windows` | 记录 `dotnet --info`，Windows 构建通过 |
| WebView2 SDK | `Microsoft.Web.WebView2` 1.0.4370.26 | 项目锁定版本；检查 NuGet 来源 |
| WebView2 Runtime | 当前 Windows 用户可用的 Evergreen Runtime | 检测缺失并提示安装；不静默失败 |
| Python 应用运行时 | python.org 的 `python-3.12.10-embed-amd64.zip` | 官方来源，交付记录实际 SHA-256；检查 `._pth` 与导入 |
| 业务依赖 | `openpyxl==3.1.5` | 隔离安装，打包后实际导入 |
| 截图采集 | Node + Playwright + Chromium | 版本、OS、视口、字体、时区记入截图元数据 |
| 图像对比 | Python + Pillow | 只在验收/构建环境使用，不进入应用载荷 |

.NET/Python/WebView2 运行时不装入源码起步 ZIP。Windows 构建方从官方源取得，记录版本和下载文件摘要；不要携带本机任意 `site-packages`、密钥或浏览器 profile。是否已构建、已实机验收、已发布分别记录。

## 交付前必须另行完成

- Windows 新壳与全新安装器、卸载器实现；实例、ready PID/精确 origin、文件桥来源、路径守卫、退出回收负向测试。
- 固定数据下逐项对照 F-01～F-17；截图和文案/布局对照报告，未覆盖状态列明。
- Windows 10/11 实机的全新安装、取消安装、拒绝非空未知目录、普通/彻底卸载和用户文件保留。
- 价格取消、冷却、失败不覆盖；收到取消和任务完全停止分别计时，口径同 Mac。
- 产出新版本 setup.exe、对应说明、哈希及 Windows 独立测试报告。

本起步包是可校验的实现输入。它不代表 Windows 安装包已经生成或 Windows 实机验收已经通过。
