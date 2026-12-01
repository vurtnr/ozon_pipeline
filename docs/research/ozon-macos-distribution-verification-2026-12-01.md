# Ozon 运营助手在 macOS Tahoe 上提示「已损坏」的原因

发布方发出的 DMG 可以正常校验和挂载，但里面的 **Ozon 运营助手 `.app` 签名不完整**。签名要求验证应用资源，包中却缺少记录这些资源的签名文件。原包的这个缺陷最能解释 Finder 的「已损坏，无法打开，你应该推出磁盘映像」。接收端是否拿到同一份文件，可以用下方的 SHA-256 核对。

## 原包检查

发布方在 macOS 26.7.1 上对发出的 DMG 运行 `hdiutil verify`，校验成功。只读挂载后检查 `.app`，发现 `Contents/_CodeSignature/CodeResources` 缺失。`codesign -dvv` 显示 `flags=0x20002(adhoc,linker-signed)`、`TeamIdentifier=not set`、`Sealed Resources=none`。`codesign --verify` 严格验证与 `spctl --assess` 执行评估均报签名要求的资源不存在，退出码均为 `1`。Apple 的技术说明列出了 `CodeResources` 如何记录包内资源和嵌套代码。[Apple 签名资源说明](https://developer.apple.com/documentation/technotes/tn3126-inside-code-signing-hashes#Resources)

对同一个 `.app` 运行 `syspolicy_check distribution`，退出码为 `70`。三个诊断各自说明了不同的问题。

| 级别及原文 | 对本次问题的意义 |
| --- | --- |
| Fatal · `Code has no resources but signature indicates they must be present` | 应用包与其签名对资源的要求不一致，完整性验证失败。 |
| Warning · `Adhoc Signed App` | 应用带有临时签名，缺少可供用户 Mac 验证的 Developer ID 发布者身份。 |
| Fatal · `Notary Ticket Missing` | 本次检查未找到公证票据。Apple 可以在线提供票据，发布方也可以将票据附在分发文件上。此项结果不足以单独确定 Finder 为何选择这句提示。[Apple 公证说明](https://developer.apple.com/documentation/security/notarizing-macos-software-before-distribution) |

Apple 在 Tahoe 使用手册中将这类提示解释为「其代码与原始签名代码不匹配」，并另行说明了无法验证开发者、无法检查恶意软件时的提示。接收端的 Finder 提示没有列出底层错误，具体拒绝原因只能结合本地实测推断。[Tahoe 使用手册](https://support.apple.com/zh-cn/guide/mac-help/mh40619/26/mac/26) · [Apple 支持](https://support.apple.com/zh-cn/102445)

**芯片和最低系统版本均匹配。** 从原 DMG 读取的主程序、PyInstaller 后端和 `moli` 都是 Apple 芯片原生的 `arm64`。三者声明的最低 macOS 版本依次为 11.0、11.0、13.0，用户的 M1 Pro 与 macOS Tahoe 26.6.2 满足这三项要求。[Apple 架构说明](https://developer.apple.com/documentation/apple-silicon/building-a-universal-macos-binary)

旧版先用 PyInstaller 打包 Python 后端和 `moli`，再由 Tauri 将整套资源放进应用。两层各有签名状态，因此交付验收要覆盖装好全部资源的最终 `.app`。[旧版后端打包脚本](../../desktop/scripts/build-backend.mjs) · [Tauri 资源配置](../../desktop/src-tauri/tauri.conf.json) · [PyInstaller 签名说明](https://pyinstaller.org/en/stable/feature-notes.html#macos-binary-code-signing) · [Tauri macOS 签名说明](https://v2.tauri.app/distribute/sign/macos/)

此前验收检查了后端、磁盘映像和文件摘要，漏掉了整个 `.app` 的签名和分发评估。发布方可在终端输入 `app=`，从只读挂载的 DMG 拖入 `.app` 并按回车，再运行以下只读检查。

```sh
codesign --verify --deep --strict --verbose=2 "$app"
spctl --assess --type execute --verbose=4 "$app"
syspolicy_check distribution "$app"
```

## 核对微信收到的文件

发布方发出的原始 DMG 的 SHA-256 为

```text
636c723c7644e69d567d328cb98c583dc39a86b0a88d45be8f4e3b28b0584ab5
```

在接收端的「终端」输入 `shasum -a 256`，再输入一个空格，把微信保存的 `.dmg` 文件从 Finder 拖进终端，按回车。比较输出最前面的 64 位摘要。

- **SHA-256 相同**。两端 DMG 的文件内容一致。发布方已经能从这些字节中重现签名验证失败，换渠道重传同一文件仍会带着同一缺陷。
- **SHA-256 不同**。先核对发送的是同一版本、同一份构建，再从发布方可信来源重新获取并比对。不同摘要只说明两份文件的内容不同，无法据此确定是微信、下载中断，还是选了另一份包。

## 发布方如何处理

先在资源和可执行文件就位后，用 **Developer ID Application** 为内嵌代码和最终 `.app` 按从内到外的顺序签名，启用 Hardened Runtime 并加入安全时间戳，再签署 DMG。将最终 DMG 提交 Apple 公证，通过后将票据附到 DMG，最后计算这份交付文件的 SHA-256。[Apple 签名与公证要求](https://developer.apple.com/documentation/security/notarizing-macos-software-before-distribution) · [Apple 打包与分发指南](https://developer.apple.com/documentation/xcode/packaging-mac-software-for-distribution)

发布前从最终 DMG 验证应用。用 `codesign --verify --deep --strict` 检查包内签名一致性，用 `syspolicy_check distribution` 检查直接分发条件，再在一台未安装过该产品的另一台 Mac 上按用户的实际流程首次打开。[Apple 签名验证说明](https://developer.apple.com/documentation/technotes/tn3161-inside-code-signing-certificates#Verify-a-code-signature) · [Apple 分发测试建议](https://developer.apple.com/documentation/xcode/packaging-mac-software-for-distribution#Test-your-distributed-product)
