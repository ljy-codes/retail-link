# Windows 端（执行端，已清空）

本分支代码已清空，等待按 main 的规格重写。**不要在这里自行设计或发挥。**

## 唯一依据（main）
- 实现规格（技术栈/目录/启动协议/图标/构建/门禁）：  
  https://github.com/ljy-codes/retail-link/blob/main/docs/Windows%E5%AE%9E%E7%8E%B0%E8%A7%84%E6%A0%BC%E4%B9%A6.md
- 功能清单与跨端契约：  
  https://github.com/ljy-codes/retail-link/blob/main/docs/%E5%8A%9F%E8%83%BD%E6%B8%85%E5%8D%95%E4%B8%8E%E8%B7%A8%E7%AB%AF%E5%A5%91%E7%BA%A6.md
- 执行者协议与验收：  
  https://github.com/ljy-codes/retail-link/blob/main/docs/Windows%E9%87%8D%E5%86%99%E5%AF%B9%E6%8E%A5%E8%AF%B4%E6%98%8E.md
- 视觉与质量基线：  
  https://github.com/ljy-codes/retail-link/blob/main/docs/%E8%A7%86%E8%A7%89%E4%B8%8E%E8%B4%A8%E9%87%8F%E5%9F%BA%E7%BA%BF.md

## 规则
- 强执行、零自主：不推测、不优化、不改口径、不改视觉；有歧义停工并报告。
- 技术栈、目录、启动参数、图标哈希、构建命令、验收门禁均按《Windows 实现规格书》执行，不得替换。
- 目标版本：0.2.24（配对 Mac 0.2.23）。

## 旧实现
- 仅作只读参考：标签 `windows-archive-20261202-before-rewrite`。
- 禁止沿用旧实现中的红色 `write_icon()` 图标生成逻辑；图标必须使用 main 的 A02 参考 ICO。
