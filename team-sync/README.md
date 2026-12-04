# 队友配置 · 每次推送同步 T032

团队仓库为 [ljr746736-byte/gitt](https://github.com/ljr746736-byte/gitt)。两位队友各自在自己的公开项目设置一次。A 线接入 [sunhuizhangai-oss/price-pilot](https://github.com/sunhuizhangai-oss/price-pilot)，C 线接入 [xuyame1978-create/PricePilot](https://github.com/xuyame1978-create/PricePilot)。以后在该仓库推送文档、数据或可公开的 GPT 聊天，来源工作流通知团队，结果写到[共享档案分支](https://github.com/ljr746736-byte/gitt/tree/archive/t032-project-20261204)。

## 一、团队仓库负责人准备专用令牌

使用团队账号 ljr746736-byte 打开 [GitHub 的细粒度令牌设置](https://github.com/settings/personal-access-tokens/new)。资源所有者选 ljr746736-byte，Repository access 选 Only select repositories，只选 gitt。Repository permissions 中给 Actions **Read and write**，其余采用默认值；不需要给 Contents 写权限。给令牌设定适当的过期日。建议每位队友单独使用一枚，以便独立撤销或轮换。

令牌用来唤醒团队仓库的工作流。源仓库的管理员将它填入下面的 Actions secret；请通过团队已有的私密凭据共享方式交接，或由有源仓库设置权限的负责人直接填写。不要放进工作流文本、仓库文件、聊天记录或 Issue。过期后在同名 secret 中更换。

## 二、两位队友分别在自己的仓库操作

1. 在下表点自己的 Secret 设置页。点击 **New repository secret**，Name 填 `PRICEPILOT_DISPATCH`，Secret 填团队负责人准备的令牌。
2. 打开[通知文件模板](notify-team.yml)，复制全文。点下表自己的“创建通知文件”，确认文件名为 `.github/workflows/notify-team.yml`。粘贴内容，提交到本仓库的默认分支。若采用 PR 流程，合并后生效。
3. 在本仓库 **Actions → Notify PricePilot team** 查看配置提交触发的那一次运行。也可以点 **Run workflow** 做一次手动联调。打开团队的[接收运行](https://github.com/ljr746736-byte/gitt/actions/workflows/team-push-sync.yml)，查看相应运行是否成功。

| 队友 | 第一步 | 第二步 |
|---|---|---|
| A 线 · 孙香玉 | [设置 Secret](https://github.com/sunhuizhangai-oss/price-pilot/settings/secrets/actions) | [创建通知文件](https://github.com/sunhuizhangai-oss/price-pilot/new/main?filename=.github%2Fworkflows%2Fnotify-team.yml) |
| C 线 · 李书赫 | [设置 Secret](https://github.com/xuyame1978-create/PricePilot/settings/secrets/actions) | [创建通知文件](https://github.com/xuyame1978-create/PricePilot/new/main?filename=.github%2Fworkflows%2Fnotify-team.yml) |

## 三、怎样算同步成功

- 队友发送运行和团队接收运行都变绿后，到[同步回执](https://github.com/ljr746736-byte/gitt/tree/archive/t032-project-20261204/project-records/sync-events)找对应研究线。文件内给出来源仓库、推送对应的提交号及工作流运行链接。
- 来源的任一普通 Git 推送均可触发通知。团队档案的子模块跟踪来源默认分支的最新提交。其他分支的推送单独留回执，合并到默认分支后反映在子模块中。快速连续推送各记一条，重复派送同一来源运行会复用已有回执。
- `baseline` 表示团队仓库对当时版本的主动核对；`push` 表示真正的来源推送；`workflow_dispatch` 表示队友手动触发。GitHub Actions 会排队，触发后以成功回执为准。
- 通知显示 403 时，核对令牌有效期、资源所有者、指定仓库和 Actions 写权限；只看到单边绿色时，检查团队接收端的日志。接收端可以选来源、输入实际来源运行编号重放一次失败通知。
