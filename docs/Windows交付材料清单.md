> 当前版本为 Mac 0.2.29 / Windows 0.2.30，见[当前版本](当前版本.md)。本文保留历史冻结材料与细则；版本、菜单及现状以当前版本和使用指南为准。

# Windows 全新实现：交付材料清单

更新：2026-12-05。范围：Windows 0.2.26，全新安装，配对 Mac 0.2.25。

## 文档与实现基准

本次用户要求优先；Windows 实现规格是执行入口。新文档高于旧代码、旧测试和旧 README；功能、交互、公式、图标与当前 Mac 定稿一致。旧版本兼容、旧数据转换、覆盖升级、降级、旧版本恢复计划全部排除。本版本正常运行产生的历史快照、核算记录、导出备份和同版数据包仍按功能契约验收。

本轮冻结共享代码来源为 Mac 提交 `3f0383c7c23dd6a626755b8cf6b42aa4f74cb34e`；当前 main 参考提交为 `c3a0e37588927579e01ec7afeca9f7faa75d77f4`。共享源码与本清单按 Mac 定稿逐文件哈希冻结。文档、合成数据和脚本为本轮补充内容，具体字节由 `windows-handoff-manifest.json` 冻结；不能把未提交的材料误称为上述提交中已有。

2026-12-05用户先明确授权任务ID增加UUID唯一后缀、Excel追加行避免全表扫描，随后另明确授权利润记录ID增加UUID后缀；本轮再授权库存日期字段去重和模板名变更保留已核对预览。当前精确五文件范围与SHA256见 `Windows共享修复授权-20261205.json`，原三份摘要保持不变。导出器只允许这五份文件的已评审字节作为基线例外，第六份共享源、缺少任一授权文件或任何篡改字节仍拒绝。其他共享源须逐字对应原冻结提交。清单保留真实 `sourceCommit`、真实工作区HEAD与独立授权记录，不伪造新提交或将未提交修复称为旧提交已有。本次不修改web样式、视觉政策、原参考和门槛；共享web及整树摘要必须按新候选实际字节重新计算，不能沿用旧摘要或把旧候选证据当作新候选通过。

| 授权生产源 | SHA256 |
| --- | --- |
| `backend/task_log.py` | `c58e944b2a57748e63fd73a4be7e31f21126dac23995852b61675f9a21a6039a` |
| `backend/export_service.py` | `ad47b4351f91bb0ad69eb5372e1d49e8d8d121b40b97ee8e51a3d667c0d60b9b` |
| `backend/profit_store.py` | `20dcff9e43e1fb491e697608a80f42b6e77b4bf8cea31fc2b559881ce130b9b8` |
| `backend/dataset_service.py` | `c61a4774cd7063bf80bb0a09f15e746a09c8812d08ce64687db32ed0c6a0c203` |
| `web/dataset.js` | `a8c82b6c41033e5c170a1a1461235ae373873d472c842b0f3d595ebea681aae0` |

本次候选的共享web与旧截图参考源码不同。起步包另包含明确的历史参考源artifact：`docs/设计/golden/reference-sources/3f0383c7c23dd6a626755b8cf6b42aa4f74cb34e/web/dataset.js`，只能从上述固定提交导出，SHA256为 `da7e2ca9875c0955b8f19c0a6d7f348e49667be1d745992394399182e14fd29a`；它不是产品载荷，也不覆盖候选`web/dataset.js`。

清单的`visualSourceRelation`分别记录候选实际web摘要、历史参考web摘要、固定提交和artifact身份。离线校验仍逐件核验原60份PNG/DOM/文案、原fixture和采集脚本，并固定旧参考manifest原字节；只把这一个已固定历史文件替回候选web的摘要计算副本，必须精确重建旧参考web摘要，其余web变化仍拒绝。候选五份授权字节独立严格校验；不能修改旧manifest的来源字段、扩大授权或宣称两份源相同。

校验结果`materialsIntegrity=verified`仅表示材料完整，当前`visualCandidateStatus=pending/source-different`明确表示新候选视觉待验。旧0/20失败记录、旧参考、政策和门槛均保留，不改判通过。未改变web且没有此新声明的旧格式继续使用原严格同源校验，结果同样不代表Windows视觉验收通过。导出源码仓库需要固定Git提交；已导出材料中的验证和材料单测优先读取固定SHA的artifact，不要求离线环境带`.git`。

执行方先校验材料，再导入自己的新 Windows 工作区。不要整分支合并，不读取归档旧 Windows 实现作为开发依据。后续共享代码变化必须重新生成起步包、截图和清单，不能只更换 README 的链接。

## 起步包包含什么

| 材料 | 作用 | 约束 |
| --- | --- | --- |
| `README.md`、`AGENTS.md`、`LICENSE` | 执行入口、维护边界、授权 | 使用起步包内版本 |
| 实现规格、功能契约、视觉基线、对接说明、本清单 | 确定功能、栈、交互、安全与验收 | 文档优先于实现 |
| `server.py`、`backend/`、`web/` | 与 Mac 定稿同源的业务和页面 | 除上列五份精确授权外原样使用，逐文件 SHA-256 |
| `requirements.txt`、`desktop/release.json`、`desktop/shared_payload.py` | 依赖、版本与载荷生成 | 不手工裁剪业务文件 |
| A02 SVG 与参考 ICO | 品牌资源 | ICO 七帧且哈希一致 |
| `tests/` 与 `scripts/run_windows_acceptance.py` | 新需求适用测试 | 入口单列旧版本与平台排除原因 |
| `docs/设计/golden/`、采集脚本 | 固定虚构数据、时钟、截图、文案和布局 | Mac 共享 web 的实际渲染；引擎见元数据 |
| `docs/设计/golden/reference-sources/` | 唯一固定提交的旧`web/dataset.js`，只证明原参考来源 | 单独固定SHA；不作为产品源、不替代新候选视觉验收 |
| 导出/校验/对比脚本 | 材料完整性与可复现验收 | 非 Windows 实机通过证明 |
| `windows-handoff-manifest.json` | 源提交、候选共享树摘要、材料逐文件哈希与明确的候选/历史参考来源关系 | 缺文件、多文件、改字节或虚报同源均拒绝 |

起步包不携带 `desktop/windows/` 旧实现或 `desktop/macos/` 原生实现，不携带用户业务文件、凭据、运行数据、历史安装包或浏览器登录态。Windows 原生壳、安装器与卸载器由 Windows 端依规格新建。

## 生成与校验

在补充材料的源工作区执行（Python 3.12 或更新版本）：

```sh
python scripts/export_windows_handoff.py --output /目标目录/零售通-Windows全新实现起步材料.zip
python scripts/verify_windows_handoff.py /目标目录/零售通-Windows全新实现起步材料.zip
```

导出只创建新文件，目标存在时拒绝覆盖；共享生产代码存在上述五份精确授权以外的未提交改动时拒绝冻结。压缩包内部使用相对路径；必须校验完整清单后再使用。清单证明材料完整性，不能替代受信交付渠道或数字签名。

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
