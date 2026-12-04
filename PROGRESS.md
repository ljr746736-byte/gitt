# T032 项目过程与成果索引

更新至 2026-12-04。赛题为「新品定价卖 19 还是 29？让 AI 来定价和调价」。团队任务书采用“价有据 PricePilot｜AI 新品冷启动定价与动态调价智能体”。

| 阶段 | 发生了什么 | 可查的成果 |
|---|---|---|
| 选题讨论 | 从“谁需要、依据是什么”收敛到初次给新品定价的小店老板；访谈仍待开展 | [赛题与来源](knowledge/资料/赛题出处.md)、[用户假设与访谈](knowledge/知识/谁需要定价帮助.md) |
| 原型探索 | 试做过独立的 Windows 桌面程序，支持比较候选价及反馈复盘 | [历史原型及源码](history/pricedesk/README.md) |
| 知识库 | 用户明确要求按教程建库，并能为其他团队复用 | [知识库](knowledge/README.md)、[通用模板](templates/team-knowledge/README.md)、[建库手册](handbook/建库与交接手册.md)、[演练结果](handbook/Git协作演练.md) |
| GitHub 建仓 | 新仓建立 main 的 README，完成安装 Git、克隆与打开仓库 | 基础提交 d1377e9，对应项目首页 |
| 团队分工 | A 研究定价理论，B 调研开源项目和技术架构，C 研究经营与市场数据接入 | [B 线选型与 A/C 接口](docs/TECH_STACK_DECISION.md)；此档只登记已取得的成果 |
| B 线工程验证 | 评审 10 个开源仓库，完成 4 份文档和定价人工审批 Demo | [开源评审](docs/GITHUB_PROJECT_REVIEW.md)、[七层架构](docs/SYSTEM_ARCHITECTURE.md)、[Agent 流程](docs/AGENT_WORKFLOW.md)、[测试记录](demo/pricepilot/VERIFICATION.md) |
| 标题讨论 | 建议正式项目题名《价有据 PricePilot｜帮小店定价和调价的 AI 智能体》，路演开场《新品卖 19 元还是 29 元？》 | 仍为讨论中的候选名，未记录团队最终确认 |

## 现场验收进展

历史交付中，AWS 原项目审批测试通过 29 项，PricePilot 本地测试通过 8 项；模型 SDK 走模拟 HTTP，价格采用合成样例。真实商家定价、真实模型联调、Windows 现场审批，尚待核实。A 线理论与模型文档已归档。C 线已有数据接入设计和模拟样例，实采及真实样本仍待验证。Git 协作演练的本地推送与目标 GitHub 仓库的实际推送单独记录。

## 复用起点

另一个团队先复制通用模板，写入自己的问题、来源和决定，再在分支上提交。原始证据与模拟算例分开登记。给新人交接时，请对方从首页独立找到第一条结论，打开来源，重算一次，再提交一项更新。

[项目聊天、全部已取得的原始附件、教程视频与阶段成果](project-records/README.md) · [队友资料进度](project-records/TEAM-SOURCES.md)

### 队友来源更新

2026-12-04，已接入李书赫负责的 C 线数据接入设计和模拟 CSV。点击[同步记录](project-records/C-LINE-DATA.md)可直接查看固定提交的原件和样例复算。

同日接入[孙香玉负责的 A 线](project-records/A-LINE-THEORY.md)，包含定价理论、三份专题研究、数学规范和 API 契约。

A 线后续提交 5c760f0 增加定价引擎、测试和冷启动示例，上游 CI 显示通过，已更新团队档案快照。
