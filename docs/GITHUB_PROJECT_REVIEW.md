# GitHub 开源项目评审 · 价有据 PricePilot

2026-12-04，T032，B 线。先看三个项目：AWS 的零售调价示例回答“同行怎么做”，LangGraph 回答“谁有权确认”，extruct 回答“页面上这条报价从哪里来”。涉及无成交历史的初始定价，再看价格敏感度问卷与牛油果优化示例。本文没有采用任何开源项目的演示售价作为商家的真实行情。

## 比较表

| 项目 | 仓库链接 | 许可证 | 技术栈 | 核心能力 | 数据来源 | 可复用部分 | 运行验证 | 风险 |
|---|---|---|---|---|---|---|---|---|
| AWS 零售动态定价 Demo | [仓库](https://github.com/aws-samples/sample-agentic-retail-dynamic-pricing-demo) | MIT-0 | Python、CDK、Bedrock AgentCore、DynamoDB | 多方案排序、成本护栏、按风险分派审批 | seed 脚本写入演示数据，文档明确 MCP 需求与弹性输入为模拟 | **参考**方案对象、审批路由与测试。改为所有建议人工确认 | 上游审批测试 29 项通过；未部署 AWS | 低风险会自动放行；需求预测不具备本地新品的真实数据基础 |
| LangGraph | [仓库](https://github.com/langchain-ai/langgraph) | MIT | Python、StateGraph、检查点 | 持久化步骤、中断与恢复 | 由调用方提供的状态 | **直接使用**图、中断、SQLite 检查点 | 安装 1.2.25，跨进程恢复通过 | 恢复可能重跑中断节点，外部写入需要单独处理 |
| extruct | [仓库](https://github.com/scrapinghub/extruct) | BSD-3-Clause | Python、lxml、JSON-LD 等 | 从已取得的 HTML 提取结构化元数据 | 调用方提供的 HTML | **直接使用**提取器，自己做同款和规格过滤 | 安装 0.18.0，5 条合成记录筛出 2 条 | 不知道成交、运费或券后价；页面可能没有结构化报价 |
| pricesensitivitymeter | [仓库](https://github.com/max-alletsee/pricesensitivitymeter) | MIT，DESCRIPTION 与 LICENSE 配套 | R、survey、ggplot2 | 四问价格敏感度、曲线交点与可接受区间 | 实际使用需目标客群问卷；README 用随机数造样例 | **参考**问卷字段、区间计算与验证方式 | 已核对代码，未装 R | 小样本、自报偏差。支付意愿与实际成交有距离 |
| Gurobi 牛油果定价 | [仓库](https://github.com/Gurobi/modeling-examples/tree/afe69135d8a8540044eecf567312125598c2522c/price_optimization) | 示例代码 Apache-2.0；求解器、第三方数据另计 | Python、Jupyter、statsmodels、gurobipy | 拟合销量，联合选择地区价格和供货量 | HAB 销售数据；早期数据来自 Kaggle | **参考**目标函数、供货与销量的约束 | 已核对 notebook 代码，未运行求解器 | 真实历史来自美国牛油果；回归的价格系数不可直接迁移 |
| StatsForecast | [仓库](https://github.com/Nixtla/statsforecast) | Apache-2.0；另附第三方声明 | Python、NumPy、Numba | 时间序列预测，含间歇性需求模型 | 调用方的 SKU 日期/销量序列 | **后置**。积累历史后作为预测基线 | 静态核查，未运行 | 缺货也会产生零销量；序列预测不能单独回答改价效果 |
| changedetection.io | [仓库](https://github.com/dgtlmoon/changedetection.io) | Apache-2.0 | Python、Docker，可选浏览器 | 比较网页变化，可识别库存与价格 | 配置监控的页面与历史快照 | **参考**重复报价处理、监控历史 | 静态核查，未部署服务 | 多规格页面、登录态、运费会导致误报；运营成本高于单页提取 |
| CrewAI | [仓库](https://github.com/crewAIInc/crewAI) | MIT | Python、Crew、Flow | 组织多角色任务及执行过程 | 调用方工具、模型与任务输入 | 多岗位真正需要独立执行时再评估 | 静态核查，未运行 | 本题多轮互评增加调用次数，难定位错误 |
| Strands Agents | [仓库](https://github.com/strands-agents/harness-sdk) | Apache-2.0 | Python Agent、模型及工具适配器 | 运行模型与工具循环 | 调用方配置的工具/模型 | 已依赖相关云栈时可复用 SDK | 静态核查，未运行 | SDK 自身不提供定价公式或同品匹配；现场仍要管理供应商配置 |
| MCP Python SDK | [仓库](https://github.com/modelcontextprotocol/python-sdk) | MIT | Python、stdio 或 Streamable HTTP | 跨进程发现和调用工具 | 由实现的工具返回 | 多应用共享 C 线采集接口时再引入 | 静态核查，未运行服务 | 多一层进程、超时与权限管理；协议本身不提供行情 |

## 源码笔记

1. **参考价值最高的同行项目**。AWS 的 `get_approval_action` 把风险分三级，低风险自动通过，中风险人工评审，高风险还要理由。真实源码里另有单独的排序和成本护栏。其 README 在“Production Evolution Path”明确写到，模型依赖模拟的 MCP 数据来推断需求和弹性。演示脚本直接构造历史调价周期。借鉴方案、审批记录、测试三者的关联；用本项目的规则替换自动批准，也不能拿它的弹性当成已验证的行业参数。[审批代码](https://github.com/aws-samples/sample-agentic-retail-dynamic-pricing-demo/blob/315a8deea16fb530eee0eb8e9d8bcf649405be20/shared/approval_routing.py) · [排序代码](https://github.com/aws-samples/sample-agentic-retail-dynamic-pricing-demo/blob/315a8deea16fb530eee0eb8e9d8bcf649405be20/shared/scenario_ranking.py) · [种子数据](https://github.com/aws-samples/sample-agentic-retail-dynamic-pricing-demo/blob/315a8deea16fb530eee0eb8e9d8bcf649405be20/scripts/seed_demo_cycles.py) · [作者说明](https://github.com/aws-samples/sample-agentic-retail-dynamic-pricing-demo/blob/315a8deea16fb530eee0eb8e9d8bcf649405be20/README.md)
2. **保证关掉软件后还能继续审批**。LangGraph 的 StateGraph 声明状态和节点；`interrupt` 抛出可恢复中断，`Command(resume=...)` 用同一线程编号继续。SQLite saver 提供持久化。我们的计算与解释先跑完，把人工确认放到独立节点；使用者第二次打开命令行仍可读取和确认原建议。[README](https://github.com/langchain-ai/langgraph/blob/6ebd394d4281792d71f4beee720aeb6ef206a9a1/README.md) · [StateGraph](https://github.com/langchain-ai/langgraph/blob/6ebd394d4281792d71f4beee720aeb6ef206a9a1/libs/langgraph/langgraph/graph/state.py) · [interrupt](https://github.com/langchain-ai/langgraph/blob/6ebd394d4281792d71f4beee720aeb6ef206a9a1/libs/langgraph/langgraph/types.py) · [SQLite](https://github.com/langchain-ai/langgraph/blob/6ebd394d4281792d71f4beee720aeb6ef206a9a1/libs/checkpoint-sqlite/langgraph/checkpoint/sqlite/__init__.py)
3. **竞品价格能拿到哪一层**。extruct 的 `extract` 会按指定语法分派，`JsonLdExtractor` 在 HTML 中寻找 JSON-LD 脚本。调用后仍需识别 Product、Offer、规格、币种与重复记录。示例里同一报价出现两次，另有 100g 装与美元报价。只有两个 50g 人民币挂牌价留下，分别 21 和 27 元。它们来自本地夹具，不能用来推断真实销量。[README](https://github.com/scrapinghub/extruct/blob/d24f5414fd32c874989492ebd04cb1deb6d7d04e/README.rst) · [提取入口](https://github.com/scrapinghub/extruct/blob/d24f5414fd32c874989492ebd04cb1deb6d7d04e/extruct/_extruct.py) · [JSON-LD](https://github.com/scrapinghub/extruct/blob/d24f5414fd32c874989492ebd04cb1deb6d7d04e/extruct/jsonld.py) · [上游测试](https://github.com/scrapinghub/extruct/blob/d24f5414fd32c874989492ebd04cb1deb6d7d04e/tests/test_jsonld.py)
4. **没有销售记录时可收集什么**。R 包的 `psm_analysis` 接收“便宜到怀疑质量、便宜、贵、贵到不考虑”四个价位，验证与清洗后计算经验累计分布，取曲线交点；购买意向扩展是另一个可选步骤。README 以正态随机数构造回答。可将相同问法交给 A 线访谈，并保留答卷人群与样本数。没有真实答卷就把区间标为候选试价。[README](https://github.com/max-alletsee/pricesensitivitymeter/blob/8188de1e95fa0f407073677f6f88baec2f43c8d4/README.md) · [函数](https://github.com/max-alletsee/pricesensitivitymeter/blob/8188de1e95fa0f407073677f6f88baec2f43c8d4/R/psm_functions.R) · [许可证声明](https://github.com/max-alletsee/pricesensitivitymeter/blob/8188de1e95fa0f407073677f6f88baec2f43c8d4/DESCRIPTION)
5. **优化模型吃什么数据**。牛油果 notebook 读入两份历史销量文件，以价格、年份、地区和旺季变量回归销量。优化目标为“各地区售价×销量－损耗费－运输费”之和，销量受分配量和需求约束。它给出的是有历史数据的联动算例。我们的 19/29 元新品可以复用成本和库存约束的写法，缺少销量时只算条件比较。其随机切分也不能替代新商品或未来时段的验证。[示例说明](https://github.com/Gurobi/modeling-examples/blob/afe69135d8a8540044eecf567312125598c2522c/price_optimization/README.md) · [原始 notebook](https://github.com/Gurobi/modeling-examples/blob/afe69135d8a8540044eecf567312125598c2522c/price_optimization/price_optimization.ipynb)
6. **其余项目的取舍也有代码依据**。StatsForecast 提供 `CrostonClassic`，适用于有历史的间歇性序列。changedetection 的库存处理器会去重报价，遇到多价格的单品页仍需业务判断。CrewAI 的 `Crew` 和 Strands 的 `Agent` 是通用执行对象；MCP 示例分别注册工具清单和调用处理器。它们都需要我们注入产品、权限及定价规则。[CrostonClassic](https://github.com/Nixtla/statsforecast/blob/98ce313b089b6e3d29490d2764c9a366d7256d05/python/statsforecast/models.py) · [报价处理器](https://github.com/dgtlmoon/changedetection.io/blob/53db34f6fef655337b289af015d2d6670134264c/changedetectionio/processors/restock_diff/processor.py) · [Crew](https://github.com/crewAIInc/crewAI/blob/5c28cde6f7c540f588792dac0facb285d9ca4fa5/lib/crewai/src/crewai/crew.py) · [Agent](https://github.com/strands-agents/harness-sdk/blob/dba4d02af141c08a77134cccd3cbabfa973564b9/strands-py/src/strands/agent/agent.py) · [MCP 示例](https://github.com/modelcontextprotocol/python-sdk/blob/77001c96f9507be0f4d009b83210a384a5e08bda/examples/servers/simple-tool/mcp_simple_tool/server.py)

## 复核记录

检索词覆盖 dynamic pricing、pricing agent、price optimization、new product pricing、price elasticity、demand forecasting、competitor price monitoring、web scraping 及四种编排/工具方案。通过公开 Git 仓库读取默认分支、README、许可证与源码。下表日期为检索时 HEAD 的提交日期（沿用提交者时区），仅作为近期是否有提交的信号。安装运行的发行版单列在上表。

| 项目 | 源码快照 | 安装、测试或部署入口 |
|---|---|---|
| sample-agentic-retail-dynamic-pricing-demo | [315a8deea](https://github.com/aws-samples/sample-agentic-retail-dynamic-pricing-demo/commit/315a8deea16fb530eee0eb8e9d8bcf649405be20) · 2026-11-16 | 上游 tests/test_approval_routing.py 可独立运行。完整服务需 AWS 账户、CDK、模型权限及部署资源。 |
| pricesensitivitymeter | [8188de1e9](https://github.com/max-alletsee/pricesensitivitymeter/commit/8188de1e95fa0f407073677f6f88baec2f43c8d4) · 2025-09-05 | DESCRIPTION 要求 R ≥3.5，依赖 survey、ggplot2、rlang；有 testthat 测试和 vignettes。 |
| modeling-examples | [afe69135d](https://github.com/Gurobi/modeling-examples/commit/afe69135d8a8540044eecf567312125598c2522c) · 2026-11-16 | 示例 README 有 Colab 入口；完整求解需要可用的 gurobipy 与相应运行许可。 |
| extruct | [d24f5414f](https://github.com/scrapinghub/extruct/commit/d24f5414fd32c874989492ebd04cb1deb6d7d04e) · 2026-10-15 | pip install extruct；有 tests/test_jsonld.py；可作为本地库运行。 |
| langgraph | [6ebd394d4](https://github.com/langchain-ai/langgraph/commit/6ebd394d4281792d71f4beee720aeb6ef206a9a1) · 2026-12-03 | pip 安装主包与独立的 SQLite 检查点包；可本机运行。 |
| statsforecast | [98ce313b0](https://github.com/Nixtla/statsforecast/commit/98ce313b089b6e3d29490d2764c9a366d7256d05) · 2026-11-18 | pip install statsforecast；当前仓库要求 Python ≥3.11，有独立 tests 目录。 |
| changedetection.io | [53db34f6f](https://github.com/dgtlmoon/changedetection.io/commit/53db34f6fef655337b289af015d2d6670134264c) · 2026-12-04 | 有 Dockerfile、docker-compose.yml 和 restock 测试；未开网页监控任务。 |
| crewAI | [5c28cde6f](https://github.com/crewAIInc/crewAI/commit/5c28cde6f7c540f588792dac0facb285d9ca4fa5) · 2026-12-04 | 当前子包要求 Python ≥3.10、<3.14；仓库有 CLI、模板和测试。 |
| harness-sdk | [dba4d02af](https://github.com/strands-agents/harness-sdk/commit/dba4d02af141c08a77134cccd3cbabfa973564b9) · 2026-12-03 | Python SDK 子包要求 Python ≥3.10；仓库含多语言包及测试。旧 sdk-python 地址指向 harness-sdk。 |
| python-sdk | [77001c96f](https://github.com/modelcontextprotocol/python-sdk/commit/77001c96f9507be0f4d009b83210a384a5e08bda) · 2026-11-05 | 所阅主分支要求 Python ≥3.11；示例支持 stdio 与 streamable-http；按部署时实际 SDK 版本核对。 |

本项目通过包接口调用上游库，未复制上游源码或转存上游数据。完整验证命令和结果见[验证 Demo](../demo/pricepilot/README.md)。
