# 价有据 · 定价到审批的最小验证

运行后得到可复核的候选价、引用的合成报价、解释和待确认状态。关掉终端，再用同一编号打开可以继续确认。代码和已保存的验证结果都在这个目录。

## 在 Windows 上运行

在解压的文件夹或仓库中打开 `demo\pricepilot`，点击资源管理器地址栏，输入 `powershell` 后回车。需要 Python 3.12；首次安装依赖需网络。使用虚拟环境的解释器，无须激活脚本。

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m unittest -v
```

输入下列第一行会生成一条方案。默认使用合成商品和本地模型替身，不需 API Key。第二行可在另一个终端运行（同一目录）；第三行由经营者决定是否执行，拒绝时可把 accept 换成 reject。

```powershell
.\.venv\Scripts\python.exe workflow.py start --id haikou-01 --case cold --model mock
.\.venv\Scripts\python.exe workflow.py show --id haikou-01
.\.venv\Scripts\python.exe workflow.py accept --id haikou-01
```

第一次应显示 `awaiting_approval`、`mock_validated`、`tool_reads: 1`、`trial_range_cents: [1900, 2900]`；确认后 `status` 为 `closed`，`decision` 为 `accept`。所有场景的 `shop_price_written` 都是 false。再次开始同名编号会提示已存在，请换一个新的编号。其他系统可用 Python 3.12 虚拟环境执行相同的 Python 命令。

## 换一个经营场景

| 在 start 命令后追加的选项（每次换新 id） | 应看到什么 |
|---|---|
| --case sparse | 两组各 8 次曝光，无成交；保持当前价 |
| --case review | 各 100 次曝光，模拟贡献 56/85 元；提议试 21 元并等待确认 |
| --case cooldown | 最近一次改价为 1 天前，先观察 |
| --stock 0 或 --cost 3000 | 暂停建议，提示检查成本或库存；cost 单位为分 |
| --source timeout 或 --source 429 | 无市场引用，保留失败原因；仍能按已知成本演示 |
| --model badtool、--model badjson 或 --model model429（三选一） | 本地注入故障，解释回退到模板 |
| --model offline | 默认离线模式，无模型请求 |

真实模型为可选联调：在本机为当前进程提供 `OPENAI_API_KEY` 和 `OPENAI_MODEL`，选择账户可用且支持工具调用、结构化输出的模型，改用 `--model live`。不要把密钥写入代码或提交。成功时 `explanation.status` 为 `live_validated`；否则查看 fallback 状态。此轮仅验证 SDK + 模拟 HTTP，未用真实额度。

## 可复现的验证范围

- 在 Linux、Python 3.12.16 的新虚拟环境安装 requirements 中列出的发行版并执行。固定的是直接依赖版本；Windows 的完整依赖树与现场安装仍需在 A 机确认。
- extruct 实际读入 fixtures/market.html，来源标签为 simulated。SQLite 文件包含图的检查点，多个 CLI 进程读写同一 run_id。并发审批与店铺执行接口不在此演示范围。
- 仓库里另有可独立复核的 AWS 上游审批测试。克隆其仓库，检出 315a8deea16fb530eee0eb8e9d8bcf649405be20，在装有 pytest 的 Python 环境内执行 `python -m pytest -q tests/test_approval_routing.py`。本地执行的是该项目原测试，无需 AWS 部署；结果为 29 项通过。
- 同一次交付的演示运行结果和场景输出见 [VERIFICATION.md](VERIFICATION.md)。
