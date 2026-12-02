# Windows 实现规格书（唯一执行依据）

> 维护在 `main`。更新：2026-12-02。适用于 Windows 端重写。
> **本文件是 Windows 端唯一实现依据。** 与本文件冲突的旧代码、旧 README、口头说明，一律以本文件为准。
> Windows = **强执行、零自主**：不推测、不优化、不改口径、不改视觉；有歧义必须停工并报告。
> `windows` 分支已在 2026-12-02 清空（仅 README）；旧实现归档标签 `windows-archive-20261202-before-rewrite`（v0.2.10）。

## 0. 执行方式

1. `windows` 分支已清空，只保留 `README.md` 指向本规格。代码从零建立；**不得修改 `main`/`macos` 分支**。
2. 允许把 `main` 当前提交里的 `desktop/windows/` 当作**参考骨架**直接移植（只读），但必须逐条落实本规格的“差异清单”；不得沿用其中被本规格否决的内容。
3. 任何未在本文件写明的视觉/交互/字段/文案，一律不得自行决定。遇到缺失或冲突：停止该项，提交 Issue，写清“问题—影响—可选方案”，等待确认。
4. 交付必须附“功能 ID → 实现位置 → 测试证据”对照表与“视觉一致性报告”。

## 1. 强制技术栈（不得更换）

| 项 | 规定 |
| --- | --- |
| 系统 | Windows 10 22H2 / Windows 11，x64 |
| 运行时框架 | **.NET 10**，`net10.0-windows` |
| UI 容器 | **WinForms + WebView2**，界面复用共享 `web/`，不重写前端 |
| WebView2 SDK | `Microsoft.Web.WebView2` **1.0.4370.26** |
| 发布形态 | `SelfContained=true`、`PublishSingleFile=true`、`RuntimeIdentifier=win-x64`、`PublishTrimmed=false` |
| 后端 | 复用共享 `server.py` + `backend/`，内置 **Python 3.12.10（Windows embeddable amd64）** |
| Python 依赖 | `openpyxl==3.1.5`；图标构建可用 Pillow 13.0.0（仅构建期） |
| 安装器 | 复用双工程模式：`app`（零售通.exe）+ `installer`（WinForms 安装器，内嵌 payload.zip） |
| 签名 | 本期不签名；不得因此改变安装/卸载行为 |
| 图标 | 见第 4 节，唯一参考文件 + 哈希；禁止自绘 |

> 以上为“能规定就规定死”的强制项；不得改用 WPF、Electron、Tauri、Inno Setup 或其它替代。

## 2. 目录与工程结构（必须一致）

```
desktop/windows/
  app/                         # 零售通.exe（WinForms + WebView2）
    RetailLink.Windows.csproj
    Program.cs
    MainForm.cs
    BackendManager.cs
    NativeBridge.cs
    app.manifest
  installer/                   # 安装器（WinForms，内嵌 payload）
    RetailLink.Setup.csproj
    Program.cs
    InstallDirectoryGuard.cs
    app.manifest
  uninstall/
    uninstall.ps1
  RetailLink.ico               # 必须与参考图标逐字节一致
  build_windows.py             # 构建与打包脚本
  README.md                    # 只能放“指向 main 规格”的说明
```

- `AssemblyName`：app 为 `零售通`，installer 为 `RetailLink.Setup`。
- `ApplicationHighDpiMode`：`PerMonitorV2`；`SatelliteResourceLanguages`：`zh-Hans`。

## 3. 共享载荷（必须原样复用）

- 载荷文件（原样复制，不得修改业务代码）：`server.py`、`backend/`、`web/`、`requirements.txt`、`版本.json`（生成 Windows 版）、`desktop/shared_payload.py` 的清单规则。
- 构建时必须通过 `desktop/shared_payload.py` 生成 `payload.zip`（含逐文件 SHA-256 清单）；禁止手写/裁剪业务文件。
- `版本.json` Windows 版字段：
```json
{
  "name": "零售通",
  "version": "0.2.24",
  "platform": "windows",
  "featureLevel": "desktop-4",
  "pairedMacVersion": "0.2.23",
  "architecture": "x64"
}
```
- 包内目录：`零售通.exe`、`runtime/`（Python）、`app/`（server.py + backend + web + 版本.json）、`uninstall/`。

## 4. 图标与品牌（硬门槛）

- 唯一参考图标：`docs/设计/图标概念/零售通-A02-通路.ico`
  - SHA-256：`8ec24664d2f69f78d3a860eea68a5ab2c37b6355f53c5fe7ae803db97ecdb314`
  - 必须包含 16/24/32/48/64/128/256 七帧。
- 操作：**直接复制该文件**到 `desktop/windows/RetailLink.ico`；`<ApplicationIcon>` 指向它；安装器、快捷方式、窗口、任务栏、开始菜单统一使用。
- **禁止**：
  - 保留/重写 `build_windows.py` 的 `write_icon()` 手绘逻辑（旧实现画的是红色折线，已废弃）；
  - 修改颜色/形状/圆角/背景；
  - 只生成 256 单帧；
  - 使用系统默认图标或 Fluent/emoji 替代应用内图标。
- 应用内图标：`web/brand-a02.svg` 与 `web/index.html` 的 SVG sprite 原样复用；favicon 为 `brand-a02.svg`。
- 构建门禁：构建后计算 ICO SHA-256，必须等于上述值；尺寸帧必须齐全，否则构建失败。

## 5. 启动与关闭协议（逐字实现）

### 5.1 启动

1. 单实例：命名 Mutex `RetailLink.Desktop.SingleInstance`；第二实例聚焦已有窗口后退出码 0。
2. 计算路径（默认）：
   - Data：`%LOCALAPPDATA%\零售通`
   - Original：`%LOCALAPPDATA%\零售通\原始资料`
   - Export：`%USERPROFILE%\Documents\零售通\生成文件`
   - Temporary：`%TEMP%\零售通`
   - WebView2 用户数据：`%LOCALAPPDATA%\零售通\WebView2`
3. 启动后端（参数顺序不得变）：
```
runtime\python.exe -B app\server.py --desktop --parent-stdin --port 0
  --data-dir <Data> --original-dir <Original> --export-dir <Export>
  --ready-file <TEMP>\零售通\retail-link-<guid>\backend-ready.json
```
   环境变量：移除 `PYTHONHOME`/`PYTHONPATH`；设置 `PYTHONNOUSERSITE=1`、`PYTHONDONTWRITEBYTECODE=1`、`PYTHONUTF8=1`、`PYTHONUNBUFFERED=1`。
4. 等待 ready 文件（JSON：`{"url": "...", "version": "...", "pid": N}`），校验 `version` 与 `版本.json` 一致；超时 40 秒。
5. WebView2：
   - `CoreWebView2Environment.CreateAsync(null, <Data>\WebView2)`；
   - 导航 `ready.url`；
   - 注入 JS 桥（在导航前）：
     - `window.webkit.messageHandlers.retailLinkDesktop.postMessage(msg)` → `window.chrome.webview.postMessage(msg)`；
     - 宿主处理 `frontendReady`、`chooseDirectory/chooseFile/saveFile/showInFolder`，并通过 `window.RetailLinkDesktop.resolve(id, result)` 回调。
   - 非本机 URL 一律阻止；下载仅允许保存到 Export 目录。

### 5.2 关闭

- 关闭窗口：先关闭 Python 进程 stdin（触发 `--parent-stdin` 退出），等待 ≤5 秒；未退出则杀进程树。
- 退出后：端口释放、ready 文件清理、WebView2 进程回收；日志写入 `%LOCALAPPDATA%\零售通\logs\startup.jsonl`。

## 6. 窗口与菜单（必须一致）

- 主窗口：标题 `零售通`；默认 1440×900；最小 1100×720；图标 = `RetailLink.ico`；WebView2 填满。
- 菜单栏（唯一允许的菜单）：
  - `应用`：显示本地数据位置 / 打开使用说明 / 显示启动诊断 / 卸载零售通… / 退出
  - `帮助`：零售通帮助 / 本页说明
- 启动页：显示四阶段 `运行环境 → 后端就绪 → 页面加载 → 可操作`；失败显示原因与“重新启动/退出”。
- 不新增其它菜单、按钮、托盘点或快捷入口。

## 7. 数据、日志与边界

- 日志：`logs/startup.jsonl`（启动阶段）、`logs/tasks.jsonl`（共享后端写入）；不得写工作簿内容/凭据。
- 原始资料只读；导出/写回/迁移必须预览→确认→备份。
- 数据目录内不得写入应用包目录；应用包目录只读。

## 8. 安装 / 升级 / 卸载（必须一致）

- 每用户安装，不需要管理员；默认安装目录 `%LOCALAPPDATA%\Programs\零售通`（允许用户选择可写目录）。
- 目录守卫：非空且非零售通目录拒绝覆盖；被占用/不可替换拒绝；改变前提示实际路径。
- 快捷方式：桌面、开始菜单可分别选择；安装后登记实际路径。
- 升级：保留 `零售通-升级前-…` 备份；旧版运行中先提示退出。
- 卸载：
  - 普通卸载：只移走程序、快捷方式、登记；
  - 彻底卸载：只清理白名单（配置/历史/日志/缓存/操作库/写回设置），保留原始资料、exports、写回备份、未知业务文件、`daily.sqlite3`、Documents 用户文件。
- 安装包命名：`零售通-v<X.Y.Z>-windows-x64-setup.exe`；版本 `X.Y.Z` 为大于配对 Mac 补丁号的偶数（当前目标 **0.2.24**）。

## 9. 构建与自检（必须按此执行）

```powershell
# 唯一构建入口（保留旧脚本的 CLI，内部调用 shared_payload.py）
python desktop\windows\build_windows.py ^
  --python-runtime-zip <python-3.12.10-embed-amd64.zip> ^
  --python-packages <site-packages 目录> ^
  --publish
# 图标门禁（构建脚本内部调用；也可单独跑）
powershell -File desktop\windows\check_icon.ps1
```

- `build_windows.py` 必须保留：`--python-runtime-zip`、`--python-packages`、`--publish`、`--keep-build`。
- 必须删除 `--write-icon-only` 与 `write_icon()`；遇到该参数直接报错退出。
- 共享载荷由 `shared_payload.copy_shared_payload()` 生成；禁止另行复制/裁剪业务文件。

- `check_icon.ps1` 必须校验：SHA-256 等于第 4 节值、七帧齐全；失败退出码非 0。
- 构建后产出 setup.exe + 使用说明 HTML；记录 SHA-256。

## 10. 测试与验收（缺一不可）

### 10.1 自动化
- 复用共享后端测试：`python -B -m unittest discover -s tests`，要求 397 项通过（13 跳过）或等价覆盖。
- Windows 包专项：单实例、ready 握手、健康接口 `version=0.2.24&platform=windows`、进程回收、安装/卸载白名单、中文空格路径。
- 图标门禁、黄金截图 diff、文案快照全部通过。

### 10.2 人工
- 冷/热启动、空闲内存/CPU 采样；1000 行表格滚动；8 份工作簿批量导入；导出可打开。
- 比价：失败不覆盖、429 冷却、取消 <2 秒。
- 安装/升级/卸载：路径含中文空格、单实例、退出回收、备份保留。
- 浅/深主题对比度与黄金截图。

### 10.3 交付物
1. `零售通-v0.2.24-windows-x64-setup.exe` + 使用说明 HTML；
2. 源码与构建脚本；
3. 一致性对照表（功能 ID → 实现位置 → 测试证据）；
4. 视觉一致性报告（ICO 哈希/七帧、每页 diff 分数、状态矩阵截图）；
5. 自动化与人工测试记录（Windows 独立记录，不得引用 Mac 结果）。

## 11. 绝对禁止

- 修改 `main`/`macos` 分支；新增/删除功能、菜单、按钮、字段；改名/改顺序/改文案；
- 改公式、取整、默认值、阈值、缺失值语义；
- 改导出工作表/列/列序；
- 自绘/替换图标、只做单帧、替换应用内 SVG；
- 自行“优化交互/简化流程/统一口径”；
- 未获批准实现平台差异。

## 12. 完成定义（DoD）

- 以上 10.3 全部交付；构建门禁全绿；人工验收逐项勾选；无未说明差异。
- 完成后在 `windows` 分支提交，附对照表与报告；由用户验收，不以自动测试代替业务验收。
