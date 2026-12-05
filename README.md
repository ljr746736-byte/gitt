# 定价AI · 项目进度

[查看每一步提交](https://github.com/ljr746736-byte/gitt/commits/windows-updates/) · [查看应用源码](pricepilot) · [下载免安装试算页](https://raw.githubusercontent.com/ljr746736-byte/gitt/windows-updates/try/PricePilot-Try.html)

当前版本为 **1.6.0**。店主可以输入进价和两档售价，先看每件售价减去进价的金额，再进入完整定价会话。顾客口头愿意预约、实际登记和付款分别记录。试用反馈另外统计受邀人数、独立完成情况及下次使用意愿。以上功能已实现，真实门店反馈仍需现场采集。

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
