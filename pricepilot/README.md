# 定价AI · Windows 与安卓

给服装店主做新品试卖定价。两端都复用孙老师的定价引擎和同一套对话代码。初始代码来自 [孙老师版 5dcc5ab](https://github.com/sunhuizhangai-oss/price-pilot/tree/5dcc5ab5d8198d61169ccb75b4cc5f9557a47e1e)，再接入纪嘉瑞分支的多轮文字对话和 GPT 工具调用。两端的数据分别保存在各自设备上。

## 安装和演示

- **Windows 10/11 x64**　运行 [Windows 安装程序](../releases/1.2/PricePilot-1.2-Windows-x64.exe)。按当前用户安装，安装完成后可从桌面或开始菜单打开「定价AI」。已包含 Python。显示应用窗口需要 Microsoft Edge WebView2 Runtime。此比赛安装程序未做 Windows 商业代码签名。
- **安卓 7.0 及以上**　用 64 位 ARM 手机（或 x86_64 模拟器）打开 [安卓 APK](../releases/1.2/PricePilot-1.2-Android.apk) 安装。从桌面打开「定价AI」。界面使用系统 Android WebView。此包用于团队直接安装演示，后续正式发布应沿用团队自己的签名证书。
- **离线试算**　点击「试试 19 元和 29 元」再发送。示例短袖进价 12 元、每件其他费用 2 元、抽成 5%。报价 19 元时每件留下 4.05 元，报价 29 元时留下 13.55 元。最低贡献设为 7 元时选择 29 元。再输入「每件只留4元，优先成交」，会沿用之前的成本并选择 19 元。
- **启用 GPT**　点「模型设置」，填本人新建的 OpenAI API Key，默认模型为 GPT-6.2 Sol。点「验证并启用 GPT」会通过 Responses API 发一条测试消息，验证成功后显示服务端返回的模型。每轮对话显示实际调用或回退原因。每条回答下方可点「有帮助」或「没答到」，反馈保存在本机。密钥仅在应用进程内保存，使用官方 HTTPS 接口。程序重启后可以继续旧对话，云端调用需要重新输入密钥。
- 卸载 Windows 应用时将保留本地会话。安卓卸载会一并清除应用数据。

## 海纳商品比价

打开「商品比价」后点击「海纳密钥」，粘贴什么值得买海纳开放平台的正式 API Key。密钥只在当前进程使用。Windows 也可以在启动应用之前设置环境变量 `SMZDM_API_KEY`。在「模型设置」中单独配置 GPT，离线试算和海纳查询都可以独立使用。

输入商品名、款号或材质规格，选择商品检索、好价检索、商品基础信息之一，再点击「联网查询」。每次点击请求一个接口。商品检索优先显示页面标价。好价检索显示优惠价和接口提供的条件。商品基础信息用于核对名称、品牌及型号，部分小店商品可能查不到。查到的结果按查询时间保存在本机，查历史记录无需联网。

核对规格、来源和优惠条件后，点「选为当前商品的参考价」。当前定价会话会列出参考价与按本店成本计算的建议售价之间的差额。可移除或重新选择。页面标价、爆料优惠价都不能用来推算实际成交量。

[海纳开放平台接口文档](https://ai.zhidemai.com/haina-platform/product_search_pro)

## 代码与验证

- `backend/` 包含原来的商品事实抽取、价格底线、情景模拟、风险筛查、SQLite 会话及模型工具调用。
- `frontend/ui-v1.html` 是两端共用的聊天和报告页面。
- `native_host.py` 启动仅绑定本机回环地址的服务。每次启动使用随机端口和一次生成的进程令牌，两端都无需配置局域网服务器。
- `windows/` 提供 Windows GUI 启动程序、自带 CPython 的打包脚本和 NSIS 安装程序。
- `android/` 提供安卓原生 Activity 和 Chaquopy 构建工程。构建确认使用 API 35，最低 API 24。
- 在本目录执行 `python -m unittest discover -s tests -v`。模型协议测试使用替代响应，不会消耗个人账号的额度。

## 重新构建

仓库的 GitHub Actions 工作流 **Build PricePilot apps** 在 Ubuntu 构建安卓，在 Windows 构建桌面端，分别输出可下载安装包。手动构建步骤和工具版本见 [工作流](../.github/workflows/pricepilot-apps.yml)。

安卓正式发布时可在构建机上设置 `PRICEPILOT_KEYSTORE`、`PRICEPILOT_STORE_PASSWORD`、`PRICEPILOT_KEY_ALIAS` 和 `PRICEPILOT_KEY_PASSWORD`，使用团队自己的签名。未提供时构建为使用本机调试证书签名的 release 演示包。不同签名不能直接覆盖安装。公开仓库仅包含签名后的安装包，签名私钥由构建者保管。
