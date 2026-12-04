# 运行记录 · 2026-12-04

实际执行环境为 Linux、Python 3.12.16。每行通过独立 Python 进程调用同一个 SQLite 文件，样例数据全部为模拟。金额单位为分。

| 编号 | 状态 | 来源状态 | 报价条数 | 判断依据 | 拟试价 | 解释路径 | 人工决定 | 实际写价 |
|---|---|---|---:|---|---:|---|---|---|
| cold | awaiting_approval | fixture | 2 | no_history | None | mock_validated | None | False |
| sparse | awaiting_approval | fixture | 2 | hold | None | template | None | False |
| review | awaiting_approval | fixture | 2 | trial_signal | 2100 | mock_validated | None | False |
| limited | awaiting_approval | 429 | 0 | no_history | None | template | None | False |
| timeout | awaiting_approval | timeout | 0 | no_history | None | template | None | False |
| bad | awaiting_approval | fixture | 2 | no_history | None | fallback_ValueError | None | False |
| quota | awaiting_approval | fixture | 2 | no_history | None | fallback_RateLimitError | None | False |
| cold | awaiting_approval | fixture | 2 | no_history | None | mock_validated | None | False |
| cold | closed | fixture | 2 | no_history | None | mock_validated | accept | False |
| review | closed | fixture | 2 | trial_signal | 2100 | mock_validated | reject | False |

## 本项目测试

```text
test_cold_start (test_workflow.PricingTests.test_cold_start) ... ok
test_cost_and_stock (test_workflow.PricingTests.test_cost_and_stock) ... ok
test_live_missing_keys (test_workflow.PricingTests.test_live_missing_keys) ... ok
test_offer_match_dedup_and_provenance (test_workflow.PricingTests.test_offer_match_dedup_and_provenance) ... ok
test_persistent_approval (test_workflow.PricingTests.test_persistent_approval) ... ok
test_review_profit_per_equal_exposure_and_guardrails (test_workflow.PricingTests.test_review_profit_per_equal_exposure_and_guardrails) ... ok
test_source_failure (test_workflow.PricingTests.test_source_failure) ... ok
test_tool_and_structured_reply (test_workflow.PricingTests.test_tool_and_structured_reply) ... ok

----------------------------------------------------------------------
Ran 8 tests in 0.342s

OK
```

## 直接依赖

langgraph 1.2.25、langgraph-checkpoint-sqlite 3.1.3、extruct 0.18.0、openai 2.54.0、httpx 0.29.0。
