# Windows 实现规格书（实现与验收依据）

> 维护在 `main`。更新：2026-12-04（用户确认A15：保留有效归属，支持同版原位置重装）。配对 Mac 0.2.25，Windows 目标 0.2.26。
> 用户已确认：Windows 按全新产品重写；不考虑旧版本、旧数据兼容、跨版本迁移、覆盖升级或降级计划。当前版本产生的历史快照、修订、导出和同版 ZIP 迁移仍按功能契约实现。

## 0. 文档优先级与执行方式

1. 优先级固定为：**本次用户明确要求 > 本规格 > `功能清单与跨端契约.md` > `视觉与质量基线.md` > `Windows重写对接说明.md` > 实现代码及既有测试**。代码、测试或其它仓库文档与上级文档冲突时，修正代码/测试，不能用旧测试推翻已确认需求。
2. `windows` 从空分支建立本版工程。功能、业务口径、前端交互与文案按冻结的 Mac 基线；Windows 原生容器按本规格实现。执行方不得修改 `main`/`macos` 分支或 Mac 平台实现。
3. 先按 `docs/Windows交付材料清单.md` 取得交付包并运行 `scripts/verify_windows_handoff.py`。只使用清单记录的源码提交、逐文件哈希、共享资产、测试集和视觉样例；不得从浮动 `main` 随意拼装不同批次文件。
4. Windows 宿主、安装器和卸载器从零建立；不将旧 Windows 实现、归档标签或其安装包作为模板/验收基线。共享业务前后端和资产直接取冻结的 Mac 基线。
5. 文档未定义且会改变功能、公式、文案或用户数据范围时，暂停该项并报告“问题—影响—可选方案”；其余已定义工作继续。常规实现细节可以在上述边界内完成，不自行新增产品需求。
6. 交付必须附“功能 ID → 实现位置 → 测试证据”对照表、视觉一致性报告和明确的未执行项；自动化通过不能替代用户业务验收。

## 1. 强制技术栈

| 项 | 规定 |
| --- | --- |
| 系统 | Windows 11，x64（用户于2026-12-05明确本轮不考虑Windows 10） |
| 运行时框架 | .NET 10，`net10.0-windows` |
| UI 容器 | WinForms + WebView2，直接复用共享 `web/` |
| WebView2 SDK | `Microsoft.Web.WebView2` 1.0.4370.26 |
| 发布形态 | `SelfContained=true`、`PublishSingleFile=true`、`RuntimeIdentifier=win-x64`、`PublishTrimmed=false` |
| 后端 | 共享 `server.py` + `backend/`，内置 Python 3.12.10 Windows embeddable amd64 |
| Python 依赖 | `openpyxl==3.1.5`；图标直接复制参考 ICO，不需要构建期重绘 |
| 安装器 | app（零售通.exe）+ installer（WinForms 安装器，内嵌 payload.zip） |
| 签名 | 本期不签名；在交付说明中如实标注 |
| 图标 | 本规格第 4 节规定的 A02 七帧 ICO |

不改用 WPF、Electron、Tauri、Inno Setup，也不重写共享前端或业务后端。

## 2. 目录与工程结构

```text
desktop/windows/
  app/
    RetailLink.Windows.csproj
    Program.cs
    MainForm.cs
    BackendManager.cs
    NativeBridge.cs
    app.manifest
  installer/
    RetailLink.Setup.csproj
    Program.cs
    InstallDirectoryGuard.cs
    app.manifest
  uninstall/
    uninstall.ps1
  RetailLink.ico
  build_windows.py
  check_icon.ps1
  使用说明.html
  README.md
```

- `AssemblyName`：app 为 `零售通`，installer 为 `RetailLink.Setup`。
- `ApplicationHighDpiMode=PerMonitorV2`；`SatelliteResourceLanguages=zh-Hans`。
- README 只写执行入口、构建方式和本版状态，不另建一套业务规范。
- 包内结构统一为 `零售通.exe`、`runtime/`、`app/`、`uninstall/uninstall.ps1`；安装登记与卸载入口使用实际包内路径，不能沿用另一位置的硬编码。

## 3. 交付材料与共享载荷

完整清单、冻结提交、差异说明和逐文件哈希见 `docs/Windows交付材料清单.md`。共享代码 `sourceCommit` 固定为 Mac `3f0383c7c23dd6a626755b8cf6b42aa4f74cb34e`，`main` 的 `c3a0e37588927579e01ec7afeca9f7faa75d77f4` 只作 upstream 参考；Mac 已定稿 CSS 差异纳入同一清单。本文等本轮补充文档/样例由逐文件哈希冻结。起步材料由 `scripts/export_windows_handoff.py --output <新文件.zip>` 导出，并用 `scripts/verify_windows_handoff.py <zip或解压目录>` 校验。

- 共享业务源码：`server.py`、`backend/`、`web/`、`requirements.txt`。
- 构建定义：`desktop/shared_payload.py`、`desktop/release.json`、本版版本元数据；共享打包模块负责载荷文件清单与 SHA-256，不另写裁剪业务代码的复制逻辑。
- 执行材料：本规格、功能契约、视觉基线、当前适用测试、虚构数据、参考图标、截图与文案/结构基线及验证脚本。
- `scripts/export_windows_handoff.py` 导出的开发起步材料不是可运行的 Windows 安装包，不能将其验证成功写成 Windows 构建/实机验收通过。
- 不交付业务原件、用户数据库、浏览器会话、凭据、Mac App 或旧 Windows 安装包。
- 共享源码逐字复用；Windows `app/版本.json` 由构建脚本生成：

```json
{
  "name": "零售通",
  "version": "0.2.26",
  "platform": "windows",
  "featureLevel": "desktop-4",
  "pairedMacVersion": "0.2.25",
  "architecture": "x64"
}
```

## 4. 图标与视觉

- 参考 ICO：`docs/设计/图标概念/零售通-A02-通路.ico`。
- SHA-256：`8ec24664d2f69f78d3a860eea68a5ab2c37b6355f53c5fe7ae803db97ecdb314`。
- 尺寸帧：16/24/32/48/64/128/256，七帧齐全；直接复制到 `desktop/windows/RetailLink.ico`。
- 安装器、快捷方式、主窗口、任务栏和开始菜单使用同一 ICO；应用内 SVG sprite、`web/brand-a02.svg` 和 favicon 原样复用。
- 不保留 `write_icon()`、`--write-icon-only` 或红色折线图标测试；遇到废弃参数报错退出。
- 黄金截图、固定样例、截图环境、页面/状态矩阵和差异判定见 `docs/视觉与质量基线.md` 及 `docs/设计/golden/`。参考图必须标明实际渲染引擎，不把浏览器截图写成 WKWebView/Windows 实机通过。
- 程序逻辑、DOM/文案、颜色和布局指标分别验收；跨系统字体栅格差异按视觉基线的掩码/容差处理，不能通过换图标、改文案或改变布局规避。

## 5. 启动、消息桥与关闭

### 5.1 启动

1. 单实例使用命名 Mutex `RetailLink.Desktop.SingleInstance`；第二实例聚焦本用户现有窗口后退出码 0。
2. 默认路径：
   - Data：`%LOCALAPPDATA%\零售通`。
   - Original：Data 下 `原始资料`。
   - Export：Windows `Environment.SpecialFolder.MyDocuments` 下 `零售通\生成文件`；兼容 OneDrive 重定向，不能硬拼用户目录下的 Documents。
   - Temporary：系统临时目录下 `零售通`。
   - WebView2 用户数据：Data 下 `WebView2`。
3. **先执行 Data 身份守卫，再启动任何会写入 Data 的组件。**只允许创建不存在/空的 Data，或打开已与本版安装登记关联且身份/规范化路径一致的 Data。非空且没有本版有效关联的目录，在调用 Python、创建 WebView2 用户配置或向该目录写日志之前拒绝启动；界面报告冲突位置，不扫描业务内容、不迁移、不删改，也不尝试用共享后台的自动 schema 逻辑接管它。首次在空 Data 初始化时记录本版安装关联，后续启动据此校验。
   - 用户已确认同版原位置重装规则：卸载后仅允许同一版本安装回原规范化路径，并继续核验原有有效 `desktop-install.json` 的完整 `name/platform/version/installLocation/dataLocation`；数据路径也必须一致。身份标记原字节保留，不重写、不重新关联、不迁移。不同版本、不同安装/数据路径及未知非空 Data 仍拒绝；不存在或空 Data 仍按首次初始化处理。
4. 使用 `ProcessStartInfo.ArgumentList` 启动内置 Python；逻辑命令如下（路径作为独立参数传入，不拼接 shell）：

```text
runtime\python.exe -B app\server.py --desktop --parent-stdin --port 0 --data-dir <Data> --original-dir <Original> --export-dir <Export> --ready-file <Temporary>\retail-link-<guid>\backend-ready.json
```

5. 移除 `PYTHONHOME`/`PYTHONPATH`；设置 `PYTHONNOUSERSITE=1`、`PYTHONDONTWRITEBYTECODE=1`、`PYTHONUTF8=1`、`PYTHONUNBUFFERED=1`。
6. ready 文件存于本次启动专用目录，最多等待 40 秒。必须验证：JSON 结构有效；PID 等于本次启动的 Python 子进程；版本与包内元数据一致；URL 为 `http://127.0.0.1:<有效端口>/`，无 userinfo、query、fragment 或额外路径。失败时不导航、不启用消息桥，回收本次子进程。
7. 使用 `CoreWebView2Environment.CreateAsync(null, <Data>\WebView2)`；缺少 WebView2 Runtime 时显示安装引导和明确失败原因，不静默失败。
8. 在导航前注入适配：`window.webkit.messageHandlers.retailLinkDesktop.postMessage(msg)` 转发到 `window.chrome.webview.postMessage(msg)`。消息来源必须精确匹配本次后端 scheme、host、port；“另一个 localhost 端口”也拒绝。
9. 消息仅接受 JSON 对象和白名单 action：`frontendReady`、`chooseDirectory`、`chooseFile`、`saveFile`、`showInFolder`。`frontendReady` 沿用冻结 `web/app.js` 的无 id 就绪通知，不调用 `resolve`，仍必须验证精确来源。其余四种文件操作为请求：id 为非空且最多 128 字符的字符串或 JSON 整数（Int64 范围）；校验参数类型和路径；未知 action、无效来源/参数不执行系统操作。请求结果经 JSON 序列化后调用 `window.RetailLinkDesktop.resolve(id, result)`，禁止把未转义值拼入脚本或命令。
10. 页面导航仅允许本次后端精确 origin；新窗口、下载和重定向分别校验。外部 HTTP/HTTPS 链接按 Mac 行为交系统浏览器，不能在带原生桥的 WebView 中加载。
11. 下载同 Mac：默认 Export，允许用户通过保存面板选择可写目录；校验源和目标，禁止写应用目录/受保护数据位置，现有文件不覆盖；同目录临时文件完成并校验后再发布，失败保留已有文件并清理临时文件。

### 5.2 关闭

- 先关闭 Python stdin，等待不超过 5 秒；未退出则终止本次子进程树。
- 回收 WebView2，清理属于本次启动的 ready 文件和临时目录；不按固定文件名清理其它实例文件，不杀其它应用的 Python/Chrome。
- 日志写入 `logs/startup.jsonl`；阶段、版本和错误需可定位，不记录工作簿内容、账号或会话。

## 6. 窗口与菜单

- 主窗口标题 `零售通`；默认 1440×900，最小 1100×720；WebView2 填满。
- 菜单：`应用`（显示本地数据位置 / 打开使用说明 / 显示启动诊断 / 卸载零售通… / 退出）；`帮助`（零售通帮助 / 本页说明）。
- 启动页四阶段：`运行环境 → 后端就绪 → 页面加载 → 可操作`；失败显示原因与“重新启动/退出”。
- 共享页面菜单、按钮、字段、提示与 Mac 冻结基线一致，不新增托盘或其它入口。

## 7. 当前数据与文件保护

- 用户选入的业务原件只读；当前版导出、受控写回和同版 ZIP 导入有预览、确认、备份及失败恢复。
- 应用程序目录只读；运行数据、浏览器配置与导出位于应用目录之外。
- 选择/保存/卸载路径必须规范化并拒绝符号链接、目录联接、reparse point 等越界路径；不能仅按路径字符串前缀判断归属。
- 不支持任何旧版本数据库、旧安装目录、旧配置或跨版本迁移。新宿主必须在调用共享后台前执行第 5.1 节的 Data 身份守卫；默认 Data 路径已存在也不能自动接管，非空且未与本版安装登记关联时只报告冲突位置，业务内容保持原字节。这个守卫只识别本版身份，不建立旧版本识别、schema 转换或数据接入计划。
- 本版生成的历史快照/修订和本版 ZIP 迁移仍是 F-04/F-12/F-13 的业务能力，不能以“不考虑历史版本”为由删除这些入口。
- F-13 同版 ZIP 内容沿用冻结 Mac 的明确白名单：`history/`、`history_deleted/` 中有效快照、`daily.sqlite3`、`preferences.json`、`import_templates.json`、`operations/state.json` 和受支持审计日志。价格库、利润库、浏览器会话、原件、导出与备份不在本版 ZIP 范围；预览/说明必须据实际清单表达，不能宣称“全部业务数据已迁移”。本条只是当前能力范围，不建立旧数据转换计划。

## 8. 全新安装与当前版本卸载

- 每用户安装，不要求管理员；默认 `%LOCALAPPDATA%\Programs\零售通`，允许选择用户可写的空目录。
- 安装前展示实际路径并检查可写、空间、占用和路径安全；非空目录拒绝覆盖，提示选择空目录或先通过所属应用卸载。**本期不实现覆盖升级、旧版恢复副本、降级或数据库升级计划。**
- 桌面/开始菜单快捷方式可分别选择；安装登记必须记录本版应用身份、实际路径和安装文件清单。
- 卸载前验证本版应用身份、实际安装目录、清单和登记一致；拒绝盘根、用户目录、Documents、Data 根及非本应用目录。不得根据任意传入路径整体搬走未知目录。
- 普通卸载只移走本版清单内程序文件、快捷方式与登记，保留运行数据；安装目录含未知文件时保留它们，不递归删除目录。
- 彻底卸载同 Mac：二次确认并预览具体路径，只移走精确白名单中的当前应用数据。业务原件、导入文件、导出、`exports` 备份、`writeback/backups`、`writeback/operations`、Documents 用户文件和未知文件始终保留。
- 应用数据白名单以 Mac `LifecycleFiles.removableData` 的冻结内容为准：`history`、`history_deleted`、`daily.sqlite3` 及其 `-wal/-shm`、`preferences.json`、`import_templates.json`、`import_sessions`、`dataset_templates.json`、`format_baselines.json`、`desktop_onboarding.json`、`logs`、`operations/state.json`、`writeback/settings.json`、`writeback/templates.json`；`desktop-install.json` 按下一条条件处理。Windows另可清理本版独占WebView2缓存；不得按 `*.sqlite3`、Data整目录或其它通配符扩大范围。
- **A15用户确认：Complete保留有效归属，支持同版原位置重装。**清理后Data仍有任意保留文件或子目录（包括空子目录）时，原有效 `desktop-install.json` 必须逐字节保留，不重写、不迁移。仅当Data除该身份文件外为空，且所选范围处理均成功时，才将身份文件移至可恢复位置，再以非递归方式删除空Data根；不得为达到“空目录”而删除受保护或未知内容。未知/无效身份不能因重装目的补写或接管。普通卸载继续保留全部Data及身份文件。
- 使用回收站或明确可恢复位置，生成卸载结果；不支持的路径、被占用或回收失败须显示失败项，不改成永久删除。
- 安装包：`零售通-v0.2.26-windows-x64-setup.exe` + 对应使用说明 HTML。

### 8.5 2026-12-05 同版保留资料与更换安装位置（用户最新授权）

- 用户要求在交付前修复C盘保留资料后改装D盘不能启动的场景，并明确远程Windows可作真实安装/卸载验收机、可清理本轮确认多余的零售通测试文件；旧“不自动安装”限制在该远程验收机的本次明确范围内撤销。业务原件仍先备份、不删除。
- 安装提交前只读核验Data归属；不存在/空目录可新建，完整有效的当前用户当前版本Data可复用。旧版、损坏、缺身份或未知非空Data安装前阻止，不能安装成功后才启动失败。
- 当前版Data与新安装目录不同，GUI必须明确展示旧/新安装位置和标记备份位置，用户确认保留资料后才更新关联；取消不修改Data/登记/程序目标。静默验收必须显式提供`/reassociate-data <当前marker SHA256>`，缺失或陈旧令牌拒绝。默认值不代表用户确认。
- 只允许本版同用户Data的安装位置重关联：业务文件不移动、不扫描内容、不迁移数据库。安装关联原字节先备份到系统文档“零售通/安装恢复/唯一目录”；备份或校验失败停止。marker同目录原子替换，仅更新installLocation与updatedAt，其余字段保留。安装失败仅在marker仍为本次写入时恢复原字节，不覆盖外部新变更。
- 普通卸载继续保全Data，不因它属于旧安装位置而拒绝程序卸载；彻底卸载不接管未知Data。保留资料后同版换路径由下一次安装明确重关联，不能靠删除保留目录或伪造身份绕过。
- 完成定义需用真实新包跑C安装启动→普通卸载保留资料→D安装提示取消→确认保留→启动→普通卸载/同路径重装→彻底卸载，并核对归属、备份、资料、清单/登记与进程退出。单测/假注册/只读UI不能替代这条完整验收。

### 8.4 2026-12-05 无PowerShell兼容（最新要求优先）

- 用户明确：PowerShell在机器上可以正常使用，但必须兼容确实没有PowerShell的Windows。本版安装/卸载均采用随包自包含的.NET WinExe；不调用PowerShell/CMD/WScript，不检查或改写系统脚本组件，不要求用户安装或启用它们。
- 卸载入口仍是应用列表与应用菜单的`零售通.exe --uninstall`；它在单实例/业务Data/后端之前复制并验证自身到专用每用户Temp worker后立即退出。worker以相同自包含二进制直接显示原生界面并执行本版清理逻辑。安装目录不作为工作目录，不依赖脚本自删除；临时worker标记为完成后由后续调用或系统Temp清理回收，不能递归删除未知Temp内容。
- 资料保护、清单/登记绑定、完整预检、300MiB上限、路径和链接拒绝、普通/彻底白名单、A15原身份保留、错误反馈维持原行为。移除项进入系统“文档/零售通/卸载记录/可恢复文件”的明确持久位置。跨卷先完整复制/flush和摘要核验后才按确切快照逐项移除源，失败同时报告源和可恢复目标；不以永久删除作为恢复失败回退。
- 本条取代下方8.3中的PowerShell后台工作进程实现说明。旧脚本仅保留历史参考源码，不加入当前产品载荷。

### 8.3 2026-12-05 安装卸载简化（用户最新要求）

- 用户明确要求安装/卸载必须简单，并加入标识、品牌色及应用介绍，避免全白技术页面。安装首页提供默认位置和单一“立即安装/取消”；安装位置及原快捷方式/启动选项收进“自定义选项”，原默认值不变。A02标识和深青/浅青品牌区使用既有来源；完成页只保留简短结果和打开/完成。
- 普通卸载为一页“卸载/取消”，默认保留全部Data；只有勾选“同时清理本机应用数据”才自动展开实际路径范围，并要求独立二次确认。保留清单、身份和文件保护全部不变。取消不关闭App、不执行清理。
- Windows应用列表与App菜单统一通过原生WinExe入口`零售通.exe --uninstall`；该入口在单实例、Data与后端初始化前短路，绝对系统PowerShell工作进程以`UseShellExecute=false/CreateNoWindow=true`运行，不创建用户控制台。后台仍使用原已审清理引擎；可见界面是原生WinForms。原生入口立即退出，工作目录为系统组件目录，避免锁住待卸载目录。可选QuietUninstallString不再登记，不能把启动成功冒充卸载完成。
- 最终确认后仅对已核验精确路径和创建身份的所属App请求正常关闭，固定8秒观察且保持进度响应；不强杀不明进程，拒绝关闭则停止清理并显示原因。内部无人值守`-Yes`仍拒绝运行中的App。
- 没有卸载登记时，只有完整有效的当前版本原身份且原位置可安全安装，才只读回填原位置；不写marker、不迁移或接管未知Data，实际写入与重命名检查仍在安装动作执行。
- 只读预览使用独立测试程序/纯值依赖，卸载预览只载UI AST白名单而不加载删除引擎。安装器`/verify-only`必须完整透传且不得安装或启动应用。真实默认位置安装/卸载仍按用户已明确的人工验收要求，不自动执行。

## 9. 构建与验证入口

先验证起步材料，再按下面单行 PowerShell 命令构建。路径替换为本机实际值；参数值含空格时保留引号。

```powershell
python scripts/verify_windows_handoff.py "C:\交付\windows-handoff.zip"
python desktop/windows/build_windows.py --python-runtime-zip "C:\依赖\python-3.12.10-embed-amd64.zip" --python-packages "C:\依赖\site-packages" --publish
powershell -NoProfile -File desktop/windows/check_icon.ps1
python scripts/run_windows_acceptance.py --shared --report "C:\验收\shared-results.json"
```

- `build_windows.py` 提供 `--python-runtime-zip`、`--python-packages`、`--publish`、`--keep-build`；废弃图标重绘参数必须拒绝。
- `check_icon.ps1` 校验参考哈希和七帧，失败退出码非 0；不能保留旧红色单帧图标断言。
- 载荷复用 `desktop/shared_payload.py` 的校验；setup.exe 和 HTML 必须有版本、共享源码提交及 SHA-256。

## 10. 按 Mac 冻结行为验收

### 10.1 自动化

- 使用 `scripts/run_windows_acceptance.py` 定义的**当前 Windows 适用测试集**，不以旧测试总数作门槛。适用用例全部通过；每项跳过必须说明平台/能力原因，不能把 Windows 核心生命周期项在 Windows 上跳过后写成通过。
- 代码和测试冲突时，以文档为准。移除/改写旧红色图标、旧安装升级、旧数据兼容等过期断言；保留并覆盖当前业务规则、数据保护、协议和原件安全。
- Windows 实机必测：单实例、ready/PID/版本/精确 origin、消息桥负向输入、健康接口版本与平台、进程回收、安装/卸载范围、中文空格与重定向路径。
- 图标哈希/七帧、黄金截图差异、DOM/文案快照分别执行并记录；未生成 Windows 对照图或未实测不能报为通过。

### 10.2 比价取消与耗时（沿用 Mac，不自行另定）

- 点击取消后立即显示 `cancelling`/“正在取消”，停止继续派发后续商品；这表示收到请求，不表示浏览器已退出。
- 轮次间隔与限速等待每 0.1 秒检查取消；“5 秒间隔中取消，2 秒内进入终态”是该等待场景的测试，不是所有读页阶段的总时限。
- Mac 当前参数：`BrowserSession` 页面就绪等待 10 秒；429 宽限 1.2 秒；稳定等待 0.8 秒；虚拟渲染预算 9000ms；`read_url` 的 DOM 回退读取默认 30 秒。短链解析 4 秒、WebSocket I/O 10 秒、浏览器启动等待 15 秒、终止回收等待 5 秒是各自阶段预算，不叠写成“所有任务 10 秒内/取消一律 2 秒内结束”。
- 当前阻塞读取返回或其阶段超时后完成取消并释放资源。测试分别覆盖间隔等待、读页、DOM 回退、初始化与清理，记录点击、反馈、终态三个时间；超出实际阶段预算作为缺陷报告，不擅自降低超时改变采集能力。
- 主站每轮最多 3 条、间隔约 12 秒，429 后冷却 60 分钟；多多买菜与主站冷却分开，失败不覆盖成功价格。

### 10.3 人工与交付物

- 全新安装、冷/热启动、空闲内存/CPU 采样；1000 行表格滚动、8 份虚构工作簿导入、导出重读。
- 当前功能 F-01…F-17 对照表；浅/深主题、空/错误/缺失/长文本状态；当前版历史、修订、导出、写回、同版 ZIP 迁移。
- 安全负向场景：非空且未登记为本版的 Data（启动 Python/WebView2 前拒绝，未写业务库/日志）、Data 登记身份或路径不匹配、普通用户目录误当卸载目录、未知文件、链接路径、错误 PID/端口、恶意消息、已有导出同名文件。
- A15专项与真实流程：Complete后有受保护/未知内容或仅空子目录时身份原字节保持，同版原位置重装可启动；不同版本/路径和未知Data仍拒绝。只有身份或空Data时才移除身份/空根；取消、失败、占用不得提前丢失有效归属。文件保护测试与重装可用测试分别记录，不能互相替代。
- 交付：安装包与 HTML、源码/构建脚本、逐文件哈希、功能对照表、视觉报告和 Windows 独立测试记录。
- 旧版本数据、跨版本升级/降级与兼容测试不属于本轮范围；不为它们增加计划、工期或交付条件。

## 11. 完成定义

- 文档优先级一致、起步材料校验通过、适用测试全绿、人工验收完成，所有差异有明确状态。
- 开发起步包、源码完成、Windows 构建、实机通过、用户验收分别记录，不能互相替代。
- 执行方在 `windows` 分支提交交付；发布、安装及跨分支操作仍按用户当次授权执行。
