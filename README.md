# 定价AI · 项目进度

[查看每一步提交](https://github.com/ljr746736-byte/gitt/commits/windows-updates/) · [查看应用源码](pricepilot) · [下载免安装试算页](https://raw.githubusercontent.com/ljr746736-byte/gitt/windows-updates/try/PricePilot-Try.html)

## 给服装店主

同一件短袖，卖 19 元还是 29 元？用一句话录入进价、包装和抽成，就能看到两档售价每件分别留下多少钱、降价后一天至少得多卖几件。试卖后，在同一个聊天窗口补上两档的客流、成交和退货，可以对比每百位顾客带来的贡献，再由店主决定下一批怎么卖。

Windows 1.7.5 支持李书赫工作台的服装商品 JSON。打开「更多工具 → 导入团队商品」，选择导出的 JSON，预览并确认商品、进价及费率。采购件数可用于分摊进货运费，当前库存另行盘点。试卖聊天区分实付与模拟，只有退款金额时会请店主补净售件数。

例如短袖进价 12 元，包装 1 元，抽成 5%。条件相同、两档各 100 位顾客，19 元档成交 20 件、退 12 件，29 元档成交 5 件。按净售件数估算，每百人贡献分别是 40.40 元和 72.75 元，可小批复测 29 元。上述数字是演示算例；未扣退货运费、不可退手续费、货损及固定开销。

团队参考与边界：李书赫负责照片录入、可比报价和销售对账。[服装档案及导出代码](https://github.com/xuyame1978-create/PricePilot/blob/c0d25a505a092b0282ba2d2c0efd6c6674db007a/web/garment.js)。孙老师负责价格实验和需求证据分级，三价随机问卷和选择模型在其独立分支。[商户证据与消费实验](https://github.com/sunhuizhangai-oss/price-pilot/blob/3e2c19020c1abffb16081fb76f2e41118469cc31/docs/V1.1_MERCHANT_INTAKE_WTP_EXPERIMENT.md)。此版本整合服装成本导入和聊天复盘，真实店主的独立使用、复用情况仍待验证。

在 Windows 上，用 VS Code 打开本分支的 `PricePilot.code-workspace`。每完成一步，打开源代码管理，选择这一步的项目文件，填写改动说明，点击「提交」后会自动推送到当前分支。提交失败时查看 VS Code 的 Git 输出。队友刷新上方提交记录即可看到最新进展。

## Windows 更新频道

Windows 桌面程序在「设置 → 更新设置」显示当前版本，启动和运行期间每 30 分钟检查一次。用户可以关闭自动检查、手动检查、下载更新并重启。版本文件独立存放在当前 Windows 用户的数据目录，会话和报价库沿用原位置。安卓和 Vultr 网页入口沿用各自原有的运行方式。

应用代码基于团队 1.3 交付提交 `34c69fd`。首次为既有 Windows 桌面程序启用更新时，迁移工具使用已经安装的 Python 运行时，在旧快捷方式的入口接入版本选择器。无需管理员权限。初次迁移前退出桌面程序。

## 发布后续 Windows 应用更新

在此仓库的 `windows-updates` 分支修改代码，递增 `pricepilot/VERSION` 中的三段版本号。保留先前版本的更新包，不重复使用已发布版本号。执行下面的命令后，提交代码、清单和新 ZIP，一起推送到同一分支。用户下次检查就会收到通知。

```sh
python pricepilot/windows/build_channel.py --notes "写下店主需要知道的变化"
(cd pricepilot && python -m unittest discover -s tests)
git add pricepilot updates
git commit -m "发布 Windows 应用更新"
git push origin HEAD:refs/heads/windows-updates
```

频道仅更新使用现有嵌入式 Python 运行时的业务代码。客户端从本仓库固定 HTTPS 地址读清单，验证大小、SHA-256、版本和允许的文件名，完整下载后再启用；下载中断可重试。维护者需要本仓库的写权限，使用者只读取公开频道。服务端和移动端不会展示桌面更新设置。API 密钥只在应用运行时持有，重启后需要重新填写。

首次为这次比赛启用频道的迁移工具携带此分支的 Git bundle；选择发布时，仅通过用户本机 Git 向本仓库推送该分支，无强制推送。
