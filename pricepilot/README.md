# 定价AI · Windows 与安卓

给服装店主做新品试卖定价。两端都复用孙老师的定价引擎和同一套对话代码。初始代码来自 [孙老师版 5dcc5ab](https://github.com/sunhuizhangai-oss/price-pilot/tree/5dcc5ab5d8198d61169ccb75b4cc5f9557a47e1e)，再接入纪嘉瑞分支的多轮文字对话和 GPT 工具调用。两端的数据分别保存在各自设备上。

## 安装和演示

- **Windows 10/11 x64**　运行 [Windows 安装程序](../releases/1.0/PricePilot-Windows-x64-Setup.exe)。按当前用户安装，安装完成后可从桌面或开始菜单打开「定价AI」。已包含 Python。显示应用窗口需要 Microsoft Edge WebView2 Runtime。此比赛安装程序未做 Windows 商业代码签名。
- **安卓 7.0 及以上**　用 64 位 ARM 手机（或 x86_64 模拟器）打开 [安卓 APK](../releases/1.0/PricePilot-Android.apk) 安装。从桌面打开「定价AI」。界面使用系统 Android WebView。此包用于团队直接安装演示，后续正式发布应沿用团队自己的签名证书。
- **离线试算**　点击「试试 19 元和 29 元」再发送。示例短袖进价 12 元、每件其他费用 2 元、抽成 5%。报价 19 元时每件留下 4.05 元，报价 29 元时留下 13.55 元。最低贡献设为 7 元时选择 29 元。再输入「每件只留4元，优先成交」，会沿用之前的成本并选择 19 元。
- **启用 GPT**　点「模型设置」，填本人新建的 OpenAI API Key 和账号可用的模型名，确认「启用 GPT」，再发送消息。状态栏显示实际模型回复或本地计算回退原因。密钥仅在应用进程内保存，使用官方 HTTPS 接口。程序重启后可以继续旧对话，云端调用需要重新输入密钥。
- 卸载 Windows 应用时将保留本地会话。安卓卸载会一并清除应用数据。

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
