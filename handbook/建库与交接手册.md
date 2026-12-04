# 用 GitHub 搭一个别人也能维护的知识库

**完成标志**　交接时，对方能从首页查到一个真实问题的答案、点回原始资料，并独立提交下一次修改。这个流程适用于项目交接、个人学习笔记和小团队操作手册。

## 1　先拿一份资料，写出第一条知识

对方带来一份允许入库的资料，例如一份活动报名说明。问他「你希望别人打开知识库，第一件能查到什么？」假如他回答「报名截止后怎么改信息？」，就把它写成条目标题。如果原说明没提及，写「待确认」并记录该向谁核实。

| 位置 | 本次要填的东西 | 完成后怎样检查 |
|---|---|---|
| 资料/ | 原文件或网址、来源编号、日期、使用范围 | 另一人能打开原件 |
| 知识/ | 一个问题、一句短答、依据、适用边界 | 答案中的数字或结论能查回原文 |
| 决策/ | 谁在何时确认了什么，还有什么待定 | 后来者看得懂当时为什么这么做 |
| README.md | 项目名称、读者、常见问题到条目的链接 | 从首页点两下能到原始资料 |

做第二条时，复制「模板/知识条目.md」到「知识」目录，按问题改文件名，再把链接加回首页。新文件使用 UTF-8 和 .md 扩展名。

## 跟视频用 VS Code 做一遍

电脑先安装 Git for Windows 和 VS Code。打开 VS Code 的终端，输入 `git --version`，看到版本号即可开始。若提交时提示需要作者信息，可在当前仓库终端运行 `git config user.name "你的显示名"` 和 `git config user.email "你的提交邮箱"`。

| 顺序 | 在哪里操作 | 看到什么才算完成 |
|---|---|---|
| 克隆 | 按 Ctrl + Shift + P，输入 `Git: Clone`，粘贴对方仓库的 HTTPS 地址，选本地父目录，点 Open | 左下角显示当前分支，资源管理器显示仓库已有文件 |
| 开分支 | 在已克隆的项目中按 Ctrl + Shift + P，选 `Git: Create Branch`，输入 `docs/knowledge-base` | 左下角出现新分支名 |
| 录入与整理 | 将准备好的知识库文件夹复制进仓库。编辑首页、条目与来源，按 Ctrl + S | 左侧「源代码管理」出现本次有变化的文件 |
| 暂存与提交 | 按 Ctrl + Shift + G，检查每个文件的差异，点文件旁的 +，填写提交说明，点 Commit（提交） | 源代码管理图形或历史里出现本次提交 |
| 推送 | 点 Publish Branch（发布分支）。同一分支后续更新可点 Sync Changes（同步更改） | GitHub 网页的分支选择器里出现该分支和新文件 |
| 审核 | 在 GitHub 点 Compare & pull request，base 选默认分支，compare 选刚刚发布的分支。创建后请同伴查看 Files changed，再合并 | 合并请求显示 Merged，网页默认分支能打开新条目 |
| 同步 | 回 VS Code，点左下角分支名切回默认分支，在命令面板执行 `Git: Pull` | 本地默认分支也能打开刚合并的知识条目 |

若远端仓库完全空白，先在 GitHub 网页添加 README.md 并提交，使默认分支有第一个版本，再克隆。已存有文件的仓库直接从「克隆」开始。下文还列有 GitHub Desktop 的按钮，选用一种客户端即可。

## 2　用对方自己的账号建仓，再克隆到电脑

- **已有仓库**。打开目标仓库，复制绿色 Code 按钮里的 HTTPS 地址，直接克隆。
- **给别人新建**。请对方登录自己的 GitHub，点 New repository，填写仓库名，按其意愿选择可见性，首次建库可以勾选 Add a README file，点 Create repository。若你要持续维护私有库，由对方在 Settings 的协作者设置中邀请你的独立账号。
- **图形界面克隆**。打开 GitHub Desktop，选 File → Clone repository → URL，粘贴仓库地址。Local path 选一个空的仓库目录，点 Clone。如果电脑上已克隆过这个仓库，选 File → Add local repository，选择已有克隆目录。
- 克隆完成，用 Repository → Show in Explorer 打开真正的本地仓库。也可从 Repository 菜单选择外部编辑器，用 VS Code 编辑 Markdown。默认分支名称可在 GitHub 网页的分支选择框确认，后文以 main 举例。

## 3　放入资料，提交，推送

1. 将交付包中的「通用知识库模板」改成对方的项目名，例如「活动报名知识库」，把这个整个目录复制到刚克隆的仓库里。使用已填好的项目实例时，复制该实例目录。这样原仓库首页及其他文件均可保留。
2. 填好第 1 步的四项。若希望从仓库根首页进入，打开克隆目录最外层的 README.md，在末尾追加一行 Markdown 链接，例如 `[进入活动报名知识库](活动报名知识库/README.md)`。文件不存在时新建。
3. 打开 GitHub Desktop 的 Changes。勾选这次要收录的文件，查看右侧差异，在 Summary 填「建立知识库首页并收录第一条资料」，点 Commit to main。History 里应能看到这次提交。
4. 点 Push origin。在 GitHub 网页刷新，打开首页链接，检查知识条目和它引用的来源。如果默认分支要求审查，从第 4 节新建分支开始，提交到分支后通过合并请求进入默认分支。

## 4　让第二个人完成一次更新

1. **取最新版本**　队友在自己的电脑克隆同一仓库，或在已有副本点 Fetch origin，若有更新再点 Pull origin。私有库需要相应访问权限。
2. **建分支**　在默认分支点 Current branch → New branch，命名为 docs/first-update。从这里开始修改。
3. **编辑知识**　在 VS Code 里为一条知识补上新来源、更正过时的答案，或标出适用范围。更新资料目录和首页中受影响的链接。
4. **保存变更**　回到 GitHub Desktop，检查 Changes，填写本次修改原因，点 Commit to docs/first-update。首次上传该分支点 Publish branch，后续提交点 Push origin。
5. **提出合并**　打开 GitHub 网页，点 Compare & pull request。若未出现提示，进入 Pull requests → New pull request，base 选默认分支，compare 选 docs/first-update。说明「改了哪个答案、依据在哪、请核对什么」，点 Create pull request。
6. **审核并合并**　请维护者点 Files changed，打开引用来源，核对事实和链接。有问题就回原分支修改并再次推送；确认后由有权限的人点 Merge pull request 和确认按钮。若仓库设有审批或检查规则，按页面提示完成。
7. **同步验收**　队友切回默认分支，点 Fetch origin → Pull origin。两个人从首页重新打开同一条知识，能看到合并后的内容。需要全新验证时，用另一空目录重新克隆一次。

## 5　教对方处理一次错误

- **已经推错了一条结论**。GitHub Desktop → History，找到那次提交，右键 Revert Changes in Commit，核对产生的反向提交，再推送。共享库由此保留错误和更正的可追踪记录。受保护的分支通过新分支和合并请求提交更正。
- **两人改了同一行发生冲突**。打开冲突文件，对照来源判断留下哪条表述，删除冲突标记，和作者核对后提交解决结果。两份资料各自有效时，在条目写清各自的适用范围。
- **别人看不到更新**。依次看本地 History 是否已有提交、是否已推送、网页处于哪个分支、合并请求是否已合并，以及对方是否有私有仓库访问权限。

## 6　交给别人时怎么教

先让对方提供一份资料。你演示把它登记、写成条目并提交。换对方操作，让他从首页找到答案、改一个细节、建立分支并发起合并请求。你审核，他在自己的电脑拉取。这次成功后，把账号、维护人和下次更新触发条件写进库中。

| 交付检查 | 可见结果 |
|---|---|
| 能查 | 从首页走到答案，再走到来源 |
| 能改 | 对方自己产生了一次有说明的提交 |
| 能审 | 合并请求里看得到具体改动与依据 |
| 能恢复 | 能找到旧版本或演示反向提交 |
| 能接手 | 另一份新克隆也能打开相同条目 |

## 对照原视频

下面的时间是对应讲解中可定位的画面，便于回看。

| 约在 | 教程画面 | 知识库里的用途 |
|---|---|---|
| 00:30、02:30 | 工作区、暂存区、本地与远程仓库 | 区分保存文件、提交版本、推送到 GitHub |
| 09:00、11:20、12:30 | VS Code 提交、提交 ID、revert | 查一条知识何时修改、怎样纠错 |
| 15:00、18:00、20:00 | 分支、worktree、合并冲突 | 多人并行维护时用分支，遇冲突按来源核对 |
| 24:10、25:00、26:40 | 建远程仓、克隆、同步 | 把同一个知识库交给第二台电脑 |
| 33:00、34:40、37:00 | fork、pull request、审阅 | 对方有写权限可用同仓分支，允许 fork 的仓库也可从个人副本提变更 |
| 40:50 | rebase 的含义 | 进阶整理个人分支历史，本次基础演练使用 merge |

## 官方操作参考

[VS Code 源代码管理](https://code.visualstudio.com/docs/sourcecontrol/quickstart) · [克隆仓库](https://docs.github.com/en/desktop/adding-and-cloning-repositories/cloning-a-repository-from-github-to-github-desktop) · [创建分支](https://docs.github.com/en/desktop/making-changes-in-a-branch/managing-branches-in-github-desktop) · [提交修改](https://docs.github.com/en/desktop/making-changes-in-a-branch/committing-and-reviewing-changes-to-your-project-in-github-desktop) · [发起合并请求](https://docs.github.com/en/pull-requests/how-tos/create-pull-requests/creating-a-pull-request) · [撤回某次提交](https://docs.github.com/en/desktop/managing-commits/reverting-a-commit-in-github-desktop)
