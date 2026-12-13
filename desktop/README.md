# 桌面构建

当前 Mac 0.2.29 / Windows 0.2.30，desktop-4。源码与验证范围见 [当前版本](../docs/当前版本.md)。

共享 Python 后端与原生 JS/CSS 前端，macOS 使用 AppKit/WKWebView，Windows 使用 .NET 10 WinForms/WebView2。仅监听本机回环地址。图标使用已确认 A02 原文件。

## macOS

Intel Mac、macOS 13+，构建环境需 Swift、可迁移 Python 3.12、openpyxl、et_xmlfile、Pillow。

```sh
python3 -B desktop/build_macos.py --python-runtime /path/to/portable-python --publish
python3 -B -m unittest tests.test_desktop_package
```

构建产物在 desktop/build/macos；输出 DMG 和 HTML 使用说明。ad-hoc 签名和包完整性检查不等于 Developer ID 公证。

## Windows

在 Windows 11 x64 上使用 .NET 10 SDK 和 Python 3.12 构建：

```powershell
python -B desktop/windows/build_windows.py --publish --keep-build
```

运行时为 Python 3.12.10，固定依赖由构建脚本校验。安装器、应用、卸载器为自包含原生程序；用户运行不依赖 PowerShell 或预装 .NET，但需要 WebView2。输出 x64 setup 和 HTML 使用说明，未签名。

## 数据与验证

RETAIL_LINK_TEST_ROOT 指向独立夹具。涉及登录失效和 clear_session 的测试必须隔离 price_reader.profile_dir；不得对真实账号执行模拟清理。普通卸载保留应用数据，彻底卸载只处理规格白名单，恢复记录和用户原件保留。

构建、安装、测试、发布分别记录。发布资产的哈希见 [当前版本](../docs/当前版本.md)，不得将一端结果当作另一端通过。单文件超过300MiB仅检查元数据，不读取、复制、上传或打包。
