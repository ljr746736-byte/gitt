# A 线 · 定价理论与引擎接口

2026-12-04 核对团队提供的公开仓库 `sunhuizhangai-oss/price-pilot`。仓库 README 及任务书将定价理论与模型验收列给孙香玉。首次归档基于 [d4695a8](https://github.com/sunhuizhangai-oss/price-pilot/commit/d4695a887410884613c468dc8e64642fb5efd53f)。在网页上可直接打开[团队已同步的子模块](team-sources/pricepilot-theory)、[来源 main 最新内容](https://github.com/sunhuizhangai-oss/price-pilot/tree/main)或[来源提交记录](https://github.com/sunhuizhangai-oss/price-pilot/commits/main/)。

| 项目 | 上游原件 |
|---|---|
| 整体说明 | [README.md](https://github.com/sunhuizhangai-oss/price-pilot/blob/d4695a887410884613c468dc8e64642fb5efd53f/README.md) |
| 原始分工 | [docs/TEAM_TASKS.md](https://github.com/sunhuizhangai-oss/price-pilot/blob/d4695a887410884613c468dc8e64642fb5efd53f/docs/TEAM_TASKS.md) |
| 定价理论知识库 | [docs/PRICING_THEORY.md](https://github.com/sunhuizhangai-oss/price-pilot/blob/d4695a887410884613c468dc8e64642fb5efd53f/docs/PRICING_THEORY.md) |
| 专题一：支付意愿与冷启动 | [docs/RESEARCH_01_WTP_COLD_START.md](https://github.com/sunhuizhangai-oss/price-pilot/blob/d4695a887410884613c468dc8e64642fb5efd53f/docs/RESEARCH_01_WTP_COLD_START.md) |
| 专题二：价格弹性与因果推断 | [docs/RESEARCH_02_PRICE_ELASTICITY_CAUSAL_ML.md](https://github.com/sunhuizhangai-oss/price-pilot/blob/d4695a887410884613c468dc8e64642fb5efd53f/docs/RESEARCH_02_PRICE_ELASTICITY_CAUSAL_ML.md) |
| 专题三：动态定价与在线学习 | [docs/RESEARCH_03_DYNAMIC_PRICING_ONLINE_LEARNING.md](https://github.com/sunhuizhangai-oss/price-pilot/blob/d4695a887410884613c468dc8e64642fb5efd53f/docs/RESEARCH_03_DYNAMIC_PRICING_ONLINE_LEARNING.md) |
| 数学模型规范 | [docs/MATHEMATICAL_MODEL_SPEC.md](https://github.com/sunhuizhangai-oss/price-pilot/blob/d4695a887410884613c468dc8e64642fb5efd53f/docs/MATHEMATICAL_MODEL_SPEC.md) |
| 定价引擎 API 契约 | [docs/ENGINE_API.md](https://github.com/sunhuizhangai-oss/price-pilot/blob/d4695a887410884613c468dc8e64642fb5efd53f/docs/ENGINE_API.md) |

在这个提交中，已跟踪的 8 个文件全部是 Markdown。引擎契约可供 B 线对齐成本、价格下限、需求情景及可行性判断；此版本没有附带可执行实现、测试文件或单独的 GPT 聊天原文。

## 2026-12-04 第二次同步 · 计算引擎已提交

上游新增了 [Python 定价引擎](https://github.com/sunhuizhangai-oss/price-pilot/blob/5c760f04647f89f5235b7c4b75da2ede3ff01020/backend/pricing_engine/engine.py)、[11 个单元测试方法](https://github.com/sunhuizhangai-oss/price-pilot/blob/5c760f04647f89f5235b7c4b75da2ede3ff01020/tests/test_pricing_engine.py)、[新品冷启动场景示例](https://github.com/sunhuizhangai-oss/price-pilot/blob/5c760f04647f89f5235b7c4b75da2ede3ff01020/examples/cold_start_demo.py)及自动测试工作流。引擎包含单位经济核算、价格上下限、盈亏平衡和需求情景函数。本档案快照更新到 `5c760f0`；该提交的 [GitHub Python tests 运行](https://github.com/sunhuizhangai-oss/price-pilot/actions/runs/47290043944) 显示成功。这是队友本身的代码测试记录，与团队仓库跨库同步的联调结果分别记录。
