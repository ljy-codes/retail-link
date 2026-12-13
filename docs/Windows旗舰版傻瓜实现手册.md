> 当前版本为 Mac 0.2.29 / Windows 0.2.30，见[当前版本](当前版本.md)。本文保留历史冻结材料与细则；版本、菜单及现状以当前版本和使用指南为准。

> **2026-12-05最新要求：安装/卸载须兼容无PowerShell。现采用自包含原生C#清理与WinForms界面，PS工作进程实现已停用，不加入产品载荷。旧脚本及本文相应后台PowerShell说明仅历史，当前以[无PowerShell卸载验证](../desktop/windows/README.md)及实现规格8.4为准。**

# Windows 旗舰版傻瓜实现手册（v0.2.26）

> 对应 Mac 基线：**v0.2.25**；Windows 目标：**v0.2.26**。
> **你是执行者，不是设计者。** 按已定稿的功能、口径、文案和视觉实现。先按文档优先级消解冲突；未定义且影响产品行为或用户数据时，暂停该项并报告“问题—影响—可选方案”，其余已定义工作继续。规格边界内的常规实现细节自行完成。
> 优先级：**用户本次明确要求 > [Windows 实现规格书](Windows实现规格书.md) > [功能清单与跨端契约](功能清单与跨端契约.md) > [视觉与质量基线](视觉与质量基线.md) > [Windows 重写对接说明](Windows重写对接说明.md) > 本手册 > 实现代码及既有测试**。本手册细化执行步骤，不覆盖上级规范。

---

## 0. 冻结基线（复用共享代码前先校验）

1. 唯一基线提交：Mac `3f0383c7c23dd6a626755b8cf6b42aa4f74cb34e`。
2. 唯一起步材料：按 [Windows 交付材料清单](Windows交付材料清单.md)，用 `scripts/export_windows_handoff.py` 生成、`scripts/verify_windows_handoff.py` 校验通过的 ZIP。本手册也必须在 ZIP 内并列入逐文件 SHA-256；缺少即拒收，不能另取未校验副本补进解压目录。
3. **禁止**从浮动 `main` 拼文件、禁止引用旧 `desktop/windows` 实现、禁止用旧测试推翻文档。
4. 首次开工必须执行并留输出：
```powershell
python scripts/verify_windows_handoff.py "C:\交付\windows-handoff.zip"
```
5. “旗舰版”只用于 GitHub 上 Mac Release 的标题/资产名；**Windows 应用内、版本.json、安装器、快捷方式一律不得出现“旗舰版”或 edition 字段**。
6. 共享源码、版本定义、截图/DOM/文案及材料清单必须属于同一交接批次；修改材料后重新生成新 ZIP 并校验，不能沿用旧 ZIP 的通过结论。起步包通过只证明材料可用，Windows 构建、实机、发布和用户验收分别记录。

---

## 1. 强制技术栈（不得替换）

| 项 | 规定 |
| --- | --- |
| 系统 | Windows 10 22H2 / 11，x64 |
| 框架 | .NET 10，`net10.0-windows` |
| UI | WinForms + WebView2，直接复用共享 `web/` |
| WebView2 SDK | `Microsoft.Web.WebView2` **1.0.4370.26** |
| 发布 | `SelfContained=true`、`PublishSingleFile=true`、`RuntimeIdentifier=win-x64`、`PublishTrimmed=false` |
| 后端 | 共享 `server.py` + `backend/`；Python **3.12.10 embeddable amd64** |
| 依赖 | `openpyxl==3.1.5` |
| 安装器 | app（零售通.exe）+ installer（WinForms，内嵌 payload.zip） |
| 签名 | 本期不签名 |
| 架构 | 仅 x64 |

> 禁止改用 WPF、Electron、Tauri、Inno Setup、MSIX、ClickOnce。

---

## 2. 目录（必须完全一致）

```
desktop/windows/
  app/
    RetailLink.Windows.csproj      # AssemblyName=零售通; ApplicationIcon=..\RetailLink.ico
    Program.cs
    MainForm.cs
    BackendManager.cs
    NativeBridge.cs
    app.manifest                   # PerMonitorV2
  installer/
    RetailLink.Setup.csproj        # AssemblyName=RetailLink.Setup; ApplicationIcon=..\RetailLink.ico
    Program.cs
    InstallDirectoryGuard.cs
    app.manifest
  uninstall/
    uninstall.ps1
  RetailLink.ico
  build_windows.py
  check_icon.ps1
  使用说明.html
  README.md                        # 执行入口、构建方式、本版状态；不另建业务规范
```

工程属性同时设置 `ApplicationHighDpiMode=PerMonitorV2`、`SatelliteResourceLanguages=zh-Hans`；manifest 与原生控件 DPI 行为一起在 Windows 实测。

包内结构：
```
零售通.exe
runtime/
app/            # server.py + backend + web + 版本.json
uninstall/uninstall.ps1
```

---

## 3. 共享载荷与版本

- 共享文件原样复制：`server.py`、`backend/`、`web/`、`requirements.txt`。
- 必须经 `desktop/shared_payload.py` 生成，带 `shared-source-manifest.json` 与逐文件 SHA-256。
- `app/版本.json` 必须精确为：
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
- **不得**出现 `edition` / “旗舰版”。

---

## 4. 图标（硬门槛）

### 4.1 唯一来源
- `docs/设计/图标概念/零售通-A02-通路.ico`
- SHA-256：`8ec24664d2f69f78d3a860eea68a5ab2c37b6355f53c5fe7ae803db97ecdb314`
- 7 帧：16/24/32/48/64/128/256。

### 4.2 操作
1. 直接复制到 `desktop/windows/RetailLink.ico`。
2. 两个 csproj 的 `ApplicationIcon` 都指向它。
3. setup.exe 与零售通.exe 各自内嵌同一 ICO，安装器在应用尚未安装时也能显示图标。主窗口/任务栏使用该应用资源；安装后的快捷方式、开始菜单、卸载项 `DisplayIcon` 指向实际安装的 `零售通.exe,0`。

### 4.3 禁止
- `write_icon()` 手绘（旧实现是红色折线，已废弃）、`--write-icon-only`。
- 单帧 ICO、改色/改形、系统默认图标。
- 替换 `web/brand-a02.svg`、favicon、SVG sprite。

### 4.4 门禁（`check_icon.ps1`，失败即停）
```powershell
$p = '.\desktop\windows\RetailLink.ico'
if ((Get-FileHash $p -Algorithm SHA256).Hash.ToLower() -ne '8ec24664d2f69f78d3a860eea68a5ab2c37b6355f53c5fe7ae803db97ecdb314') { throw 'ICO 哈希不符' }
$b = [System.IO.File]::ReadAllBytes((Resolve-Path -LiteralPath $p).Path)
if ($b.Length -lt 6 -or [BitConverter]::ToUInt16($b,0) -ne 0 -or [BitConverter]::ToUInt16($b,2) -ne 1) { throw 'ICO 文件头不符' }
$n = [BitConverter]::ToUInt16($b,4)
if ($n -ne 7 -or $b.Length -lt 6 + 16 * $n) { throw 'ICO 必须有完整 7 帧目录' }
$sizes = for ($i=0; $i -lt $n; $i++) { $w=$b[6+$i*16]; if($w -eq 0){256}else{$w} }
if (($sizes -join ',') -ne '16,24,32,48,64,128,256') { throw 'ICO 尺寸帧不符' }
```

脚本必须能由第 10 节的系统 `powershell.exe` 执行；读取二进制使用上述 .NET 接口，不额外要求 PowerShell 7。

---

## 5. 功能清单（保留原 F-01…F-17，禁止重排）

| ID | 功能 | 验收点 |
| --- | --- | --- |
| F-01 | 今日经营驾驶舱 | 健康分（估算+计入项）、近7日销量+周对比、现货可售、毛利率、销量趋势（7/30/60、时点、摘要）、仓库热力、今天先做这几件 |
| F-02 | 详细看盘 | 默认折叠；商品表/数据校验/来源/目标/健康 |
| F-03 | 数据导入四步向导 | 选文件→字段→预览核对→确认保存；可上一步；确认前差异可见 |
| F-04 | 每日价格与销量 | 日记录/导入/趋势/修订/恢复/导出；新日期不覆盖旧日期 |
| F-05 | 经营核对 | 净销量双视角、货损双轨、受控写回；缺资料不冒充 0 |
| F-06 | 库存 | 预警、热力、明细、14/30/60 排期、导出；缺期初留空 |
| F-07 | 利润 | 汇总、瀑布、明细、差异、快照、导出；公式与假设一致 |
| F-08 | 比价 | 概览/商品/记录/同品多地区/定时/迷你走势/导出；失败不覆盖；主站限速 |
| F-09 | 全局快照/仓库 | 只改查看范围；不跨快照/仓库/期间合计 |
| F-10 | 今日简报导出 | HTML；估算标注；健康分权重；来源/截止/口径 |
| F-11 | 表格工具栏/列配置 | 按表记忆；重绘后保持 |
| F-12 | 历史与导出 | 快照/筛选导出；目标校验、同名确认、备份可恢复 |
| F-13 | 本地数据与迁移 | 同版 ZIP 预览/确认/回滚；原件/备份/导出不迁出 |
| F-14 | 分析与偏好配置 | 配置应用/保存、深浅主题、字号；不携带手动修正 |
| F-15 | 生命周期与安装 | 全新安装/普通卸载/彻底卸载/单实例/诊断 |
| F-16 | 任务 ID/结构化日志 | `logs/tasks.jsonl` start/finish/error + elapsedMs；不写业务内容 |
| F-17 | 领域模型/API 分层 | 字段与错误文案一致；缺失不转 0 |

### 5.1 指标卡口径（禁止自造）
- 驾驶舱健康分卡：分数、估算/计入项、口径/截至；当前冻结实现为静态卡，不要求增加比较基准或明细跳转。
- 其余 3 张驾驶舱卡按冻结实现分别验收：近 7 日销量含周对比、数据足够时的迷你折线及趋势跳转；现货可售含安全线说明、进度条及库存明细跳转；毛利率含核算/待确认口径、进度条及利润核算跳转。进度条不当作时间趋势，缺数据不编造。
- 库存 6 卡：**以冻结实现/黄金截图为准**，当前只有值/口径/截至/查看明细。**不得自行添加比较基准或微趋势**；若上游要求，停工报告，等 Mac 补齐后重新冻结。

### 5.2 v0.2.25 增量（附属验收项，不重排 F 编号）
- 命令面板：Windows `Ctrl+K` 打开；按共享实现搜索页面、动作和当前快照商品，支持最近使用、↑↓/Enter/Esc、关闭后焦点恢复。动作只跳转或打开，不直接执行导出/删除/刷新等副作用；商品结果只来自当前快照。
- 趋势探索：7/30/60 天、时点选择、键盘左右切换及峰值/低点/变化摘要；天数不足时相应选项禁用，缺失日期保留断点，不补零。
- 行动区：保留“今天先做这几件”及既定联动，不再增加重复“下一步动作”。
- 将命令面板、指标卡、趋势、行动区和取消行为作为对应 F 项的子项填入对照表，逐项附 Windows 证据。共享自动化没有覆盖的交互必须另作 Windows 人工验收，不能从总测试通过推断通过。

### 5.3 比价取消（严格按语义）
- 运行中：收到取消 → `cancelling`/“正在取消”，停止派发后续商品；这不代表浏览器已退出。
- 暂停中：取消 → **立即 `cancelled`**。
- 已结束/失败/已取消/中断：取消**不改变状态**。
- 间隔/限速等待按 0.1 秒检查取消；正在阻塞的页面读取按自身阶段预算结束，不承诺所有读取 2 秒内停止。
- 读页、DOM 回退、启动与清理预算逐项沿用 [实现规格第 10.2 节](Windows实现规格书.md#102-比价取消与耗时沿用-mac不自行另定)；主站每轮最多 3 条、间隔约 12 秒、429 后冷却 60 分钟，两个平台冷却分开。

### 5.4 同版 ZIP 范围
- 仅包含有效 `history/`、`history_deleted/` 快照、`daily.sqlite3`、`preferences.json`、`import_templates.json`、`operations/state.json` 和受支持审计日志，以实际预览清单为准。
- 价格库、利润库、浏览器会话、原件、导出及备份不迁出；不得宣称“全部业务数据已迁移”。同版 ZIP 与旧版本数据接入分别界定，前者保留，后者不实现。

---

## 6. 启动、消息桥、关闭（含安全）

### 6.1 单实例（启动顺序第一步）
- 命名 Mutex：`RetailLink.Desktop.SingleInstance`。
- 第二实例聚焦本用户已有窗口后以退出码 0 退出，不启动第二个后端、不创建 WebView2 用户配置、不向 Data 写入。

### 6.2 Data 身份守卫（先做，后启动）
- 默认 Data：`%LOCALAPPDATA%\零售通`。
- **在启动 Python、创建 WebView2 用户目录、写日志之前**：
  - Data 不存在或为空 → 允许首次初始化，记录本版安装关联/身份。
  - Data 非空且本版关联、身份及规范化路径均有效 → 允许后续启动。
  - Data 非空且没有本版有效关联 → 拒绝启动，只报告冲突位置；**不扫描、不迁移、不删改、不调用后端自动建表**。
- A15用户已确认：卸载后同一版本安装回原规范化路径时，可以继续打开保留有效身份的本版Data，仍逐项核验 `name/platform/version/installLocation/dataLocation`，不得重写身份/重新关联/迁移。不同版本、安装或Data路径不匹配、未知非空Data继续拒绝。安装目标本身仍须为空或不存在，不引入覆盖升级。
- 记录并校验规范化路径；拒绝符号链接、junction、reparse point。

### 6.3 路径
| 用途 | 路径 |
| --- | --- |
| Data | `%LOCALAPPDATA%\零售通` |
| Original | Data\原始资料 |
| Export | `Environment.SpecialFolder.MyDocuments\零售通\生成文件`（支持 OneDrive 重定向，禁止硬拼） |
| Temporary | `%TEMP%\零售通` |
| WebView2 | Data\WebView2 |

### 6.4 启动后端

使用 `ProcessStartInfo.ArgumentList`，路径作为独立参数传入，不拼接 shell 命令。下面仅表示参数含义，不能把换行文本当可执行命令；参数完整性与独立传递必须保持，不以排列顺序作为业务验收项。

```
runtime\python.exe -B app\server.py --desktop --parent-stdin --port 0
  --data-dir <Data> --original-dir <Original> --export-dir <Export>
  --ready-file <Temporary>\retail-link-<guid>\backend-ready.json
```
- 环境：移除 `PYTHONHOME`/`PYTHONPATH`；设置 `PYTHONNOUSERSITE=1`、`PYTHONDONTWRITEBYTECODE=1`、`PYTHONUTF8=1`、`PYTHONUNBUFFERED=1`。
- 等待 ≤40 秒；ready JSON 必须：结构有效；PID=本次 Python 子进程；version=0.2.26；URL 严格为 `http://127.0.0.1:<有效端口>/`（无 userinfo/query/fragment/额外路径）。失败不导航、不开桥，回收本次子进程。

### 6.5 WebView2 与消息桥
- `CoreWebView2Environment.CreateAsync(null, <Data>\WebView2)`；缺 Runtime 必须提示并明确失败。
- 导航前注入：`window.webkit.messageHandlers.retailLinkDesktop.postMessage(msg)` → `window.chrome.webview.postMessage(msg)`。
- **来源必须精确匹配本次后端 scheme/host/port**；另一个 localhost 端口也拒绝。
- 仅接受 JSON 对象及白名单 action：`frontendReady`、`chooseDirectory`、`chooseFile`、`saveFile`、`showInFolder`。未知 action、来源或参数无效时不执行系统操作。
- `frontendReady` 是冻结 `web/app.js` 发出的就绪通知，消息为 `{action:'frontendReady'}`，不带请求 id，不调用 `resolve`；仅在本次受信来源下更新就绪状态。
- 四种文件操作是请求：id 必须为非空且最多 128 字符的字符串，或 Int64 范围内的 JSON 整数；拒绝空值、浮点数、对象等。校验参数类型/路径；结果经 JSON 序列化后调用 `window.RetailLinkDesktop.resolve(id,result)`，禁止把未转义值拼入脚本或命令。
- 页面导航仅允许本次后端精确 origin；新窗口/重定向/下载分别校验。
- 外部 HTTP/HTTPS 链接交系统浏览器；不得在带原生桥的 WebView 加载。
- 下载：默认 Export，但允许保存面板选择可写目录；禁止写应用目录/受保护数据；现有文件不覆盖；同目录临时文件校验后发布。

### 6.6 关闭
- 关闭 Python stdin，等待 ≤5 秒；未退出则终止**本次**子进程树。
- 释放 WebView2、回收本次相关进程，清理本次 ready 文件/临时目录；不按名称杀其它 Python/Chrome，不清理其它实例文件。

### 6.7 日志与原件保护
- 启动阶段/版本/耗时/错误写入 Data 下 `logs/startup.jsonl`；共享长任务写 `logs/tasks.jsonl`，保留 taskId、阶段和计数。
- 不记录工作簿内容、金额明细、账号/凭据/会话或路径中的用户名；Data 身份守卫通过前不向 Data 写日志。
- 应用目录运行时只读，运行数据、浏览器配置与导出位于外部。原件只读；导出、受控写回、同版 ZIP 导入遵循预览、确认、备份和失败恢复。

---

## 7. 窗口与菜单

- 标题 `零售通`；默认 1440×900；最小 1100×720；图标 `RetailLink.ico`；WebView2 填满。
- 启动页四阶段：`运行环境 → 后端就绪 → 页面加载 → 可操作`；失败显示原因 + 重新启动/退出。
- 菜单：`应用`（显示本地数据位置 / 打开使用说明 / 显示启动诊断 / 卸载零售通… / 退出）；`帮助`（零售通帮助 / 本页说明）。
- 不新增托盘或其它入口。

---

## 8. 安装（全新安装；禁止覆盖升级）

> 本期**不实现**覆盖升级、旧版恢复副本、降级、旧数据库升级。安装到不存在或空目录；非空目录拒绝。

### 8.1 入口与参数
- 安装入口是 **setup.exe**（不是 app 的零售通.exe）：
```
零售通-v0.2.26-windows-x64-setup.exe [/silent] [/install-dir <目录>] [/start] [/desktop-shortcut]
```
- `/silent`：静默安装；0=成功，非 0=失败。
- 默认目录：`%LOCALAPPDATA%\Programs\零售通`（每用户，不需要管理员）。

### 8.2 目录检查（解压前完成）
- 拒绝：盘根、文件路径、无写权限、空间不足（预留 64 MiB）、符号链接/junction/reparse point、被占用目录。
- 不存在或空目录 → 允许。
- 非空目录 → 拒绝，提示选择空目录或先卸载；**不得先解压再报错**。
- 零售通正在运行：请求关闭，6 秒未退出 → `零售通仍在运行。请先保存正在处理的内容并退出应用，再重新安装。`

### 8.3 全新安装事务
1. 校验 setup 内 payload.zip 与清单哈希。
2. 在目标同级建 `.retail-link-staging-<guid>` 解压。
3. 发布前重新校验目标身份、路径和空目录状态。目标原已存在且仍为同一空目录时，只移除这个空目录，不递归删除；期间新增内容则拒绝发布。
4. staging 排他改名为正式目录，目标被其它进程创建时失败，不替换已有目录或内容。
5. 应用桌面和开始菜单的独立选择，写入本版安装身份、实际路径、安装文件清单及 SHA-256，建立 HKCU 卸载登记。
6. 上述步骤全部成功后报告安装成功，再按选择启动。
- 失败时撤销本次创建的 staging、已发布清单文件、快捷方式和登记；只处理经身份核验仍属于本次事务的项，不改写其它安装登记或未知文件。原本存在的空目录在安全条件满足时恢复为空目录；撤销失败逐项报告并保留可定位现场。
- 这是全新安装失败清理，不实现旧版本覆盖、备份或升级恢复。不得把“删除 staging”当成已发布后失败的完整清理。

### 8.4 快捷方式
| 项 | 解析方式 |
| --- | --- |
| 开始菜单 | `Environment.SpecialFolder.StartMenu\Programs\零售通.lnk` |
| 桌面 | `Environment.SpecialFolder.DesktopDirectory\零售通.lnk` |
| 目标 | `<安装目录>\零售通.exe` |
| 工作目录 | `<安装目录>` |
| 图标 | `零售通.exe,0` |

- 安装界面必须分别提供开始菜单、桌面两项选择，按已确认选择创建；不得强制创建或删除用户未知/其它目标的同名快捷方式。
- `/desktop-shortcut` 只表达桌面选择，不代替开始菜单选择。上级规格未定义的静默快捷方式默认值/参数，在交付差异表登记为待确认；执行方不自行增加默认行为或把该静默场景报为通过，已定义的图形安装流程继续。

### 8.5 HKCU 卸载登记（键/值固定）
键：`HKCU\Software\Microsoft\Windows\CurrentVersion\Uninstall\RetailLink`

| 值 | 类型 | 值 |
| --- | --- | --- |
| DisplayName | String | 零售通 |
| DisplayVersion | String | 0.2.26 |
| Publisher | String | 零售通 |
| DisplayIcon | String | `"<安装目录>\零售通.exe",0` |
| InstallLocation | String | `<安装目录>` |
| UninstallString | String | `"<安装目录>\零售通.exe" --uninstall`（WinExe在单实例/后端前处理，以CreateNoWindow后台启动卸载界面） |
| QuietUninstallString | 不登记 | 交互卸载从原生入口启动；内部测试参数不作为产品入口 |
| NoModify | DWORD | 1 |
| NoRepair | DWORD | 1 |
| EstimatedSize | DWORD | 安装目录 KB |

---

## 9. 卸载（按清单，不按目录）

参数：
```
uninstall\uninstall.ps1 [-Mode Prompt|Normal|Complete] [-Yes]
```
- 2026-12-05用户要求简单且有品牌色：默认一页“卸载/取消”，保留全部资料；选择“同时清理本机应用数据”才自动展开实际范围并二次确认。原生WinExe入口不创建控制台，内部清理脚本不占用安装目录作为工作目录。
- `-Yes` 仅用于 `-Mode Normal` 的静默普通卸载；不得用于 Complete。Complete 始终要求范围预览与二次确认，取消不删除。
- 从当前脚本所属 `uninstall` 目录的父目录确定安装候选，再与本版身份、登记、清单一致性核验；不只相信登记路径，也不接收任意目录作为删除授权。
- 卸载前校验：本版身份、登记的实际安装目录、安装文件清单、规范化路径一致；拒绝盘根、用户目录、Documents、Data 根、非本应用目录；拒绝链接/junction/reparse point。
- **不得**根据任意传入路径整体搬走目录。

### 9.1 普通卸载（Normal）
- 只删除**登记清单内的程序文件**、开始菜单/桌面快捷方式、HKCU 登记。
- 安装目录中未在清单内的文件**保留**；不递归删除目录。
- 保留全部运行数据。

### 9.2 彻底卸载（Complete）
- 在 Normal 基础上，仅删除以下精确白名单（相对 Data）：
```
history
history_deleted
daily.sqlite3
daily.sqlite3-wal
daily.sqlite3-shm
preferences.json
import_templates.json
import_sessions
dataset_templates.json
format_baselines.json
desktop_onboarding.json
desktop-install.json
logs
operations/state.json
writeback/settings.json
writeback/templates.json
```
- **`desktop-install.json`为条件清理项（A15用户确认）。**Complete清理后，Data除身份外仍有任意文件或子目录（包括空子目录）时，必须原字节保留已验证有效的身份，供同版原位置重装核验；仅Data除身份外为空且处理成功时才可恢复地移走身份，再以非递归方式删除空Data根。不得删除保留项来制造“空Data”，不得给未知目录补身份或引入迁移；普通卸载仍保留所有Data。
- Windows 另可清理**本版独占** WebView2 缓存目录。
- **永远保留**：原始资料、导入文件、生成文件、`exports`、`writeback/backups`、`writeback/operations`、Documents 用户文件、价格/利润/其它未列入白名单数据、未知业务文件。
- 禁止按 `*.sqlite3`、Data 整目录或其它通配符扩大范围。

### 9.3 文案（逐字）
- 普通：`只删除程序、快捷方式和卸载登记；保留历史、设置、日志、原始资料、导入文件和生成文件。`
- 彻底范围：`将清理：本版清单内程序文件、已创建的开始菜单/桌面快捷方式、HKCU 卸载登记，以及精确白名单中的应用配置、历史、日志、缓存、写回设置与模板。`
- 保留：`始终保留：原始资料、导入文件、生成文件、Documents 用户文件、写回原件备份与恢复记录、未知业务文件。`
- 二次确认：`彻底卸载将删除应用配置、历史、日志和缓存。原始资料、导入文件、生成文件、Documents 用户文件、写回备份与恢复记录会始终保留。是否继续彻底卸载？`
- 确认页与结果必须说明身份的条件处理：有保留内容（含空子目录）时保留原有效归属标记，支持同版原位置重装；只有身份/空Data才清理。结果不能笼统声称“所有身份信息已清除”。

### 9.4 删除方式与记录
- 删除项先移入回收站；失败保留现场并报失败。
- 日志：`Environment.SpecialFolder.MyDocuments\零售通\卸载记录\卸载-yyyyMMdd-HHmmss.log`。
- 结束显示删除/保留/失败数量；失败退出码 1，否则 0。

---

## 10. 构建与材料校验（PowerShell 单行）

```powershell
python scripts/verify_windows_handoff.py "C:\交付\windows-handoff.zip"
python desktop/windows/build_windows.py --python-runtime-zip "C:\依赖\python-3.12.10-embed-amd64.zip" --python-packages "C:\依赖\site-packages" --publish
powershell -NoProfile -File desktop/windows/check_icon.ps1
python scripts/run_windows_acceptance.py --shared --report "C:\验收\shared-results.json"
```
- `build_windows.py` 保留 `--python-runtime-zip`、`--python-packages`、`--publish`、`--keep-build`；删除 `write_icon()`/`--write-icon-only`，遇到即报错。
- 产物：`零售通-v0.2.26-windows-x64-setup.exe` + 使用说明 HTML；记录 SHA-256。

---

## 11. 测试与验收

### 11.1 自动化
- 使用 `scripts/run_windows_acceptance.py` 的**当前 Windows 适用集**，不以固定总数作门槛；每项跳过必须写原因，核心生命周期项不得跳过。
- 图标哈希/七帧、黄金截图 diff、DOM/文案快照、安装/卸载范围、中文空格/重定向路径、单实例、ready PID/版本/精确 origin、消息桥负向输入、进程回收。
- 收到取消与任务完全停止分别计时；不擅自改超时预算。

### 11.2 黄金截图
- 完整入口与判定以 [视觉与质量基线](视觉与质量基线.md) 和 [golden 采集说明](设计/golden/README.md) 为准。
- 1440×900 CSS 内容视口（不含原生标题栏/菜单）、device scale factor 1、页面缩放 100%，固定虚构数据/时钟/Asia/Shanghai/zh-CN/focus/标准字号/关闭玻璃；十类页面深浅两套，PNG + DOM + 文案。
- 关键几何误差 ≤2 CSS px，文字/状态/颜色/字号/字重/行高一致；RGB 通道差值 >8/255 的变化像素占比 ≤0.5%。跨系统仅按真实文本节点矩形及 1px 边缘掩码，至少 25% 画布接受像素检查；不得增加遮罩或放宽阈值掩盖文案/布局错误。
- Windows 另测 100/125/150% DPI 与完整状态矩阵；Mac Chromium 图不等于 Windows WebView2 通过。

### 11.3 人工与文件保护
- Windows 10/11 分别记录全新安装、取消/失败清理、默认/中文空格/重定向路径、冷/热启动、空闲 CPU/内存、1000 行滚动、8 份虚构工作簿导入及各页导出重读。
- 按第 5.2 节验命令面板、趋势和行动区；按第 5.3 节分场景记录取消反馈与完全停止时间，验证失败不覆盖价格及冷却隔离。
- 普通/彻底卸载均用明确的虚构 fixture 清单记录受保护文件的路径、数量及前后哈希；覆盖原件、导入、导出、备份、未知文件，数量按本次 fixture 计算，不沿用历史常数。
- 负向验证：未知非空 Data、身份/路径不匹配、链接路径、普通用户目录误作卸载目录、恶意消息/错误 PID/其它端口、已有同名导出、安装后新增未知文件。
- A15必须另验Complete→同版原位置重装启动：原有效身份原字节保留、受保护/未知内容不变；仅空子目录也保留身份；只有身份/空根时正确移走。不同版本/路径、未知身份仍在Python/WebView2之前拒绝。无误删通过不能替代重装可用通过。

### 11.4 交付物
1. setup.exe + 使用说明 HTML；
2. 源码与构建脚本；
3. F-01…F-17 → 实现 → 测试证据对照表；
4. 视觉一致性报告（ICO 哈希/7 帧、每页 diff、状态矩阵）；
5. Windows 独立测试记录（不得引用 Mac 结果）。
6. 版本/配对版本、固定共享源码提交、逐文件 SHA-256、实际运行环境及差异清单；未实现、未构建、未执行、环境阻塞、待确认分别标注。使用说明与包版本一致，如实注明本期未签名。

---

## 12. 绝对禁止

- 修改 `main`/`macos`；新增/删功能/菜单/按钮/字段；改名/改顺序/改文案；
- 改公式/取整/默认值/阈值/缺失值语义；改导出表名/列名/列序；
- 自绘/替换图标、单帧、系统默认图标、替换应用内 SVG；
- 应用内写“旗舰版”/edition；
- 覆盖升级、旧版恢复、旧数据迁移；
- 自行“优化/简化/统一口径”；
- 未获批准实现平台差异。

## 13. 完成定义

- 第 11.4 全部交付；适用测试全过、跳过逐项说明；人工验收逐项附证据；待确认项未完成前不把对应能力写成通过。
- `windows` 分支提交后附对照表与报告，由用户验收。
- 起步材料校验、源码完成、Windows 构建、实机通过、发布/安装、用户验收分别记录；发布、安装及跨分支操作按用户当次授权执行。
