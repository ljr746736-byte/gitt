# C 线 · 数据接入与模拟样例

2026-12-04 从用户提供的公开仓库读取。来源账号为 `xuyame1978-create`，仓库 README 将数据采集与质量验证职责列给李书赫。本次以 Git 子模块登记整份仓库，保留原作者、文件布局与历史。团队仓库中点开[来源快照](team-sources/pricepilot-data)即可查看此版本。

| 同步的内容 | 上游原件 | 本版可用于什么 |
|---|---|---|
| 项目说明 | [README](https://github.com/xuyame1978-create/PricePilot/blob/a139921fcf8d48e9d81a50d4c8068ef72c7f6466/README.md) | 确认 T032 目标、数据职责、当前验证边界 |
| 数据源地图 | [DATA_SOURCE_MAP.md](https://github.com/xuyame1978-create/PricePilot/blob/a139921fcf8d48e9d81a50d4c8068ef72c7f6466/docs/DATA_SOURCE_MAP.md) | 区分同行挂牌价、本店实收和成本，选择下一步需要的来源 |
| 采集与导入设计 | [SCRAPING_DESIGN.md](https://github.com/xuyame1978-create/PricePilot/blob/a139921fcf8d48e9d81a50d4c8068ef72c7f6466/docs/SCRAPING_DESIGN.md) | 给采集失败、规格匹配、重复导入和人工确认制定处理方法 |
| 字段说明 | [DATA_SCHEMA.md](https://github.com/xuyame1978-create/PricePilot/blob/a139921fcf8d48e9d81a50d4c8068ef72c7f6466/docs/DATA_SCHEMA.md) | 对齐线上报价快照与门店日销售汇总的字段 |
| 挂牌样例 | [listing_observations.csv](https://github.com/xuyame1978-create/PricePilot/blob/a139921fcf8d48e9d81a50d4c8068ef72c7f6466/data/samples/listing_observations.csv) | 2 条模拟快照，共用货号标识，由采集时间区分 |
| 门店样例 | [store_sales.csv](https://github.com/xuyame1978-create/PricePilot/blob/a139921fcf8d48e9d81a50d4c8068ef72c7f6466/data/samples/store_sales.csv) | 2 行模拟销售汇总，可复算两天的净销售额与贡献 |

## 随时查看队友最新版本

[打开 PricePilot 最新内容](https://github.com/xuyame1978-create/PricePilot/tree/main) · [查看最新提交与变动文件](https://github.com/xuyame1978-create/PricePilot/commits/main/) · [账号的公开仓库](https://github.com/xuyame1978-create?tab=repositories)

以上入口直接打开队友在 GitHub 发布的内容。上表与团队库里的子模块指向本次核对过的特定提交，用于复查当时采用的样例。

## 实际复核

4 行数据的 `is_simulated` 均为 true。同一模拟挂牌记录两次观察为 29 元和 26 元，表内没有销量。模拟门店按“标价 × 件数 − 优惠 − 退款”复算两天净销售额，分别为 180 元和 168 元，再扣变动成本分别得到 80 元和 98 元。两张表分属线上挂牌和线下经营，不能拼接成同一家店的定价实验。

## 资料范围

`main` 指向 [a139921](https://github.com/xuyame1978-create/PricePilot/commit/a139921fcf8d48e9d81a50d4c8068ef72c7f6466)。检查该仓库公开分支、提交历史、Issue/PR 和 Release 后，找到上述设计与样例，未找到单独的 GPT 对话、真实商家明细或可运行的采集程序。当前进度登记为“设计及模拟样例已同步”。本次为固定版本快照，上游后续提交可在审阅差异后更新。
