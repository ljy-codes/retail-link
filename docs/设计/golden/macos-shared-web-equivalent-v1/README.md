# 同桥能力组件参考 v1

这是用户2026-12-05明确授权新增的20图，与旧 `macos-shared-web/` 分离。Mac Chromium158.0.8127.108、真实Mac0.2.25后端元数据、冻结web/fixture，使用测试stub使共享desktop.js启用相同原生桥组件分支；完整重放原导航顺序，每图指针(0,0)、无hover控件、焦点body。

本目录是共享web组件参考，**不是WKWebView或Mac原生能力证明，也不代表Windows通过**。版本正文和PNG保留真实值，未编辑图像或业务DOM。manifest含60件PNG/DOM/文本的大小/SHA及真实health、桥来源、脚本/源码摘要。

显式比较必须使用 `../policies/bridge-equivalent-v1.json`；该政策先分别严格核验Mac0.2.25和Windows0.2.26，再只规范化唯一平台版本节点用于比较。其他文案/状态/结构/几何/颜色/像素仍严格，阈值2 CSS px和0.5%不变。默认比较工具行为不变，旧20图仍0通过。

完整政策、命令与限制见 `docs/Windows视觉等价参考政策-20261205.md`。再次采集必须指定另一个不存在的新目录，不能覆盖本目录或旧参考。
