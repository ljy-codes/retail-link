# 零售通测试记录

更新：2026-11-29。历史阶段性日志已清理，旧记录可从 Git 提交历史追溯。

## 当前结论

- Python 全量：**385 项，372 通过、13 跳过、0 失败**。
- 价格模块：17 项存储/任务/API + 14 项解析通过。
- 库存模块：5 项排期/导出通过。
- 利润模块：5 项公式/导出通过。
- JS 语法：`app / price / inventory / profit / nav / workspace / daily / dataset / operations / desktop` 全部通过。
- Mac 开发 App：`desktop/build/macos/零售通.app` 已重建，`test_desktop_package` 5 项通过。

执行命令：

```sh
PYTHONDONTWRITEBYTECODE=1 python3 -B -m unittest discover -s tests -v
```

## 本轮功能验证

| 模块 | 验证内容 | 结果 |
| --- | --- | --- |
| 比价 | 本地扫码登录/清除；登录按钮已登录置灰、未登录可点；主站低频且冷却不影响多多买菜；更新按钮按登录/冷却状态变色；地区+门店唯一；同品多地区只统计已登记地区；Excel 导出 | 通过 |
| 库存 | 样例工作簿生成 10 个商品排期；期初→平均库存→周转率/天数；逐日余额、断货日、建议补货；到达天数可按品项配置 3/4/5 或自定义；导出 5 个工作表 | 通过 |
| 利润 | 商家货款 5 条 + 售后 2 条导入后核算；销售额=数量×商家报价；服务费按实收金额 0.6%+2%；基数可切换；缺成本留空；缺售后标“未提供”；导出 4 个工作表 | 通过 |
| 菜单 | 一级为 生意看板 / 库存 / 利润 / 比价 / 数据；一级可折叠，点击一级展开并显示该组概览；数据使用三级分组；同品多地区、定时任务已接入；深色模式对比度检查通过 | 通过 |
| 帮助 | 顶栏静态“帮助”按钮与 macOS 原生帮助菜单（零售通帮助/本页说明/使用说明/数据位置）可用；各页面标题旁圆形“?”打开本页说明；数据导入/日记录/经营核对也有帮助；价格状态旁小问号查看失败原因；更新完成提示 30 秒自动消失且可点击关闭；冷却改为小按钮 | 通过 |
| 真实样例 | 样例.xlsx 分析：7 个会断货、4 个库存偏低；利润样例可见缺成本/缺售后标记 | 通过 |

## 发布与安装

| 项目 | 结果 |
| --- | --- |
| DMG | `零售通-v0.2.9-mac-Intel.dmg`，15,804,516 字节，SHA-256 `f6557b5028eeede08b14dedfd697e6fef79375b6009e279435fa629a8c601475`；`hdiutil verify` VALID |
| 使用说明 | 14,488 字节，SHA-256 `d24a99599f4f584f71f9684c2feed6135b0bbace0a8cecef00eab898e29695f9` |
| 安装 | 已退出旧 App，备份为 `/Applications/零售通-升级前-20261130-0030.app`，新版复制到 `/Applications/零售通.app`；`codesign --verify --deep --strict` 通过 |
| 启动验证 | 实际启动 `/Applications/零售通.app`，窗口显示新一级菜单和利润页，`desktop-install.json` 记录 0.2.9 与实际 Bundle 路径 |
| 包一致性 | 重建后 `test_desktop_package` 5 项通过 |

## 环境与边界

- 验证环境：macOS 13.7.8 Intel；Python 3.12（内置运行时）；Chrome for Testing。
- 跳过项：Windows PowerShell/.NET、POSIX 私有权限、Mac 现成包等环境相关用例。
- 未执行：Windows 实机验证、真实业务连续 7 天对账、Developer ID 公证、Apple Silicon。
- 已发布新 DMG 并安装到 `/Applications`；Developer ID 公证、Apple Silicon 和真实业务 7 天对账仍未完成。
- 利润 Q-01/Q-02/Q-03 仍为默认假设：服务费按销售额、供价优先商家报价、售后按商品匹配；界面、快照和导出均标“待确认”。
