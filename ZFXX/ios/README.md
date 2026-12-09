# 浙服新享 iPhone 与 iPad 客户端

版本 **1.6.0（7）**，支持 iOS / iPadOS 15.4 及以上。工程名及共享方案为 `ZFXX`。

## 连接会员服务

App 打开部署域名的首页，使用交付包中 `web/` 的会员界面和同域 `/api`。游客可以先浏览首页，在登录入口用名单内的手机号收取验证码。首次开通须主动勾选会员使用协议和隐私政策，开通赠送的 100 积分由服务端按会员账户登记一次。已开通的小程序会员也可以用微信确认登录。三端沿用同一个账户的余额和资料授权。

首次打开需要网络。连接时会显示进度提示，遇到网络故障或服务端错误时可以点「重新连接」。App 保存服务端签发的 HttpOnly 会话 Cookie，并按服务端期限失效。手机号、短信服务密钥和模型密钥均无需写入 Xcode 工程。

## 模拟器

在装有 Xcode 和 iOS Simulator 的 Mac 上打开终端，进入源码包的根目录。保留 `ios/` 与 `server/` 的相对位置。

```bash
bash ios/build-release.sh simulator
```

产物是 `ios/build/DerivedData/Build/Products/Debug-iphonesimulator/ZFXX.app`。默认连接 `server/client-endpoints.json` 中的 `development.iosOrigin`，随包值为 `http://127.0.0.1:8586`。使用此配置时，先在 Mac 的这个端口启动会员服务。若使用已部署的 HTTPS 服务，先按下一节配置域名，然后使用以下命令。将占位值换成 `simctl list` 列出的设备 UDID，脚本会等待模拟器启动、安装并打开 App。

```bash
xcrun simctl list devices available
SIMULATOR_UDID='替换为设备UDID' ZFXX_ENVIRONMENT=production bash ios/build-release.sh simulator
```

## 真机归档与本地 IPA

1. 部署统一服务并确认可用 HTTPS 访问会员首页。在源码根目录执行 `python3 deploy/configure-release.py --domain 协会实际域名`。Xcode Release 构建始终读取 `server/client-endpoints.json` 的 `productionOrigin`，并在地址缺失或使用 HTTP 时失败。
2. 在 Mac 的 Xcode → Settings → Accounts 登录有该应用签名权限的 Apple Developer 团队账号，准备已注册的 Bundle ID、所需签名证书及关联私钥、描述文件。使用开发或测试设备分发时，设备须包含在相应描述文件中。分发证书和私钥由协会在自己的 Mac 钥匙串管理。[Apple 分发指南](https://developer.apple.com/documentation/xcode/distributing-your-app-for-beta-testing-and-releases)
3. 在源码根目录执行下面的命令，替换两个占位值。生成归档后选择一个导出渠道。已经备齐签名资源时可直接运行。需要让 Xcode 下载或更新描述文件时，在相应命令前设置 `ALLOW_PROVISIONING_UPDATES=1`。

```bash
export DEVELOPMENT_TEAM='替换为协会TeamID'
export BUNDLE_ID='替换为已注册的BundleID'
bash ios/build-release.sh archive

# 给已登记的测试设备安装
EXPORT_METHOD=release-testing bash ios/build-release.sh export

# 或为 TestFlight / App Store Connect 导出本地 IPA
EXPORT_METHOD=app-store-connect bash ios/build-release.sh export
```

归档位于 `ios/build/ZFXX.xcarchive`。每次导出会生成独立的 `ios/build/export.*/ipa/` 目录，并打印 IPA 路径。TestFlight 交付还需要由协会在自己的 App Store Connect 账号上传构建并分配测试人员。可选参数 `BUILD_NUMBER` 可在归档时递增构建号，`IOS_OUTPUT_DIR` 可指定产物目录，`ARCHIVE_PATH` 可指定归档路径。已有导出配置时可设置 `EXPORT_OPTIONS_PLIST=/绝对路径/ExportOptions.plist`，其中 `destination` 使用 `export`。[Apple 命令行归档与导出](https://developer.apple.com/library/archive/technotes/tn2339/_index.html)

## 上传、阅读和真机验收

- 「去分享」支持选择一份 PDF、DOC、DOCX、JPG、PNG 或 WebP 文件，单个文件最大 10 MiB。手机上的系统选取器负责文件授权，服务端检查文件内容。会员在「我的」中查看审核状态。[Apple 文件选择器说明](https://developer.apple.com/documentation/webkit/wkuidelegate/webview(_:runopenpanelwith:initiatedbyframe:completionhandler:))
- 在已获授权的资料详情中打开全文，以左右滑动连续翻页，用页脚快速定位。页面从认证接口逐页加载带会员水印的图片，iOS 容器将横向手势交给阅读页。
- 用同一个已登记手机号在 iPhone 和另一端登录，对照账户的余额、积分明细和已授权资料。在 iPhone 重启 App 后验证会话恢复，再退出登录，检查受权限控制的资料无法继续打开。管理员登录后可按分配的权限审核投稿、管理积分或配置模型。
- 切换至后台时应用遮挡会员内容，检测到录屏或屏幕镜像时保持遮挡。普通截屏保留资料页的会员水印。

本次 Windows 交付环境未执行 Xcode 设备编译、模拟器启动、苹果签名及真机测试。归档与 IPA 需在 Mac 上使用协会的正式域名和签名身份生成。
