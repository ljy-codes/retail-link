# 零售通 Retail Link

本地电商经营工具：Excel 导入、生意看板、库存、利润、价格中心与本地记录。当前交付为 **macOS Intel 0.2.29 / Windows x64 0.2.32**（2026-12-13）。

- [Mac 下载与发布说明](https://github.com/ljy-codes/retail-link/releases/tag/v0.2.29-macos)
- [Windows 下载与发布说明](https://github.com/ljy-codes/retail-link/releases/tag/v0.2.32-windows)
- [当前版本与验证范围](docs/当前版本.md) · [使用指南](docs/使用指南.md) · [测试记录](docs/test.md)
- [界面与门店规则](docs/界面与门店规则.md) · [功能与跨端契约](docs/功能清单与跨端契约.md)
- [构建说明](desktop/README.md) · [分支与版本](docs/GitHub分支与版本规定.md)

## 本版变化

Windows 0.2.32新增“强制重装”：旧版本或无效安装关联可在一次确认后完整保留原程序和资料，再安装新工作空间。无需反复删除文件或手工卸载；需重新录入及登录。失败尝试回滚，备份位置明确展示。

统一列表、筛选、表格密度与侧栏详情；价格中心有价格概览、监控商品、门店选品、地区管理、门店管理、价格记录、定时任务。原价与到手价、地区与门店分别展示。

粘贴多多买菜商品链接时自动匹配门店；已有门店沿用原档案，未登记门店从平台读取真实名称，在保存商品时自动补建。识别失败时保留输入并提示重试，不使用数字 ID 充当新门店名。地区仍需选择。勾选计数及批量提交只包含当前列表的有效选中项。Windows 标题栏与菜单跟随页面深浅主题。

## 使用与开发

普通用户下载本平台安装包即可，不需要安装 Python。Mac 要求 Intel / macOS 13+；Windows 本轮实测 Windows 11 x64，需要 WebView2。Mac 采用本地 ad-hoc 签名，Windows 安装包未做发行者代码签名；尚无 Apple Silicon 原生包。

```sh
python3 -m pip install -r requirements.txt
python3 -B server.py --open
```

数据保存在本机；用户原件默认只读。扫码登录只保存在本机专用浏览器，不上传 Cookie，不保存账号密码。导出、写回、迁移继续使用预览、确认和备份流程。缺失数据不冒充零，失败采集不覆盖最近成功价格。

`macos` 维护 Mac 实现及共享开发，`main` 提供当前共享代码与契约，`windows` 保存实际 Windows 载荷对应的源码及登录适配。平台版本、安装验证、完整业务验收和发布状态分别记录。

## 授权

保留全部权利，使用需另行书面授权，见 [LICENSE](LICENSE)。公开展示源码不等于授予免费使用、修改、分发或商用许可；适用法律和 GitHub 平台条款赋予的权利不受影响。第三方组件遵循各自许可证。
