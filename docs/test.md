# 零售通测试记录

更新：2026-11-29。历史阶段性日志已清理，旧记录可从 Git 提交历史追溯。

## 当前结论

- Python 全量：**370 项，357 通过、13 跳过、0 失败**。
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
| 比价 | 删除账号/会话接口；地区+门店唯一；同商品两地区并存；地区筛选；Excel 导出含地区与价格；主站标暂不支持且不发起请求 | 通过 |
| 库存 | 样例工作簿生成 10 个商品排期；期初→平均库存→周转率/天数；逐日余额、断货日、建议补货；导出 5 个工作表 | 通过 |
| 利润 | 商家货款 5 条 + 售后 2 条导入后核算；服务费基数可切换；缺成本留空；缺售后标“未提供”（按 0 展示）；导出 4 个工作表 | 通过 |
| 菜单 | 一级为 生意看板 / 库存 / 利润 / 比价 / 数据；二级入口正确；浏览器实测切换正常 | 通过 |
| 真实样例 | 样例.xlsx 分析：7 个会断货、4 个库存偏低；利润样例可见缺成本/缺售后标记 | 通过 |

## 发布与安装

| 项目 | 结果 |
| --- | --- |
| DMG | `零售通-v0.2.9-mac-Intel.dmg`，15,117,718 字节，SHA-256 `10ed94fe3f4fea937bcfc8a7a8aea2a270e986369a07960008fa71299c1ae761`；`hdiutil verify` VALID |
| 使用说明 | 12,795 字节，SHA-256 `45f23e08348f513db1dfcf4ae9780b058b75720444ae18fa669cfe4d64c9181b` |
| 安装 | 已退出旧 App，备份为 `/Applications/零售通-升级前-20261129-2130.app`，新版复制到 `/Applications/零售通.app`；`codesign --verify --deep --strict` 通过 |
| 启动验证 | 实际启动 `/Applications/零售通.app`，窗口显示新一级菜单和利润页，`desktop-install.json` 记录 0.2.9 与实际 Bundle 路径 |
| 包一致性 | 重建后 `test_desktop_package` 5 项通过 |

## 环境与边界

- 验证环境：macOS 13.7.8 Intel；Python 3.12（内置运行时）；Chrome for Testing。
- 跳过项：Windows PowerShell/.NET、POSIX 私有权限、Mac 现成包等环境相关用例。
- 未执行：Windows 实机验证、真实业务连续 7 天对账、Developer ID 公证、Apple Silicon。
- 已发布新 DMG 并安装到 `/Applications`；Developer ID 公证、Apple Silicon 和真实业务 7 天对账仍未完成。
- 利润 Q-01/Q-02/Q-03 仍为默认假设：服务费按销售额、供价优先商家报价、售后按商品匹配；界面、快照和导出均标“待确认”。
