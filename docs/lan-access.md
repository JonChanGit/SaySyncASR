# 局域网访问与 iPhone 收音

## 确定访问地址

默认后端监听`0.0.0.0:8000`，HTTP网页监听`0.0.0.0:5173`，HTTPS网页监听`0.0.0.0:5174`。启动脚本打印自动发现的局域网地址；选择手机能够到达的服务器IP，或配置解析到该IP的域名。`0.0.0.0`是监听地址，其他设备的`127.0.0.1`指向它自身，均不能作为手机观看入口。

本文使用`192.0.2.10`作为文档保留地址。所有示例都必须替换为自己的服务器地址；实际IP、域名与路径只写入被忽略的`config/local.toml`。

## HTTP与麦克风权限

HTTP可用于字幕观看；麦克风仍受浏览器安全上下文要求约束，网页或服务端不能自行解除。iPhone/iPad普通浏览器使用HTTPS收音；电脑/安卓Chrome、Chromium Edge可为特定HTTP来源配置测试例外。

参考：[麦克风安全上下文](https://developer.mozilla.org/en-US/docs/Web/API/MediaDevices/getUserMedia)、[Chromium测试来源例外](https://www.chromium.org/Home/chromium-security/deprecating-powerful-features-on-insecure-origins/)。

## iPhone/iPad HTTPS收音

1. 服务器先运行`scripts/setup-lan-tls.sh`生成项目测试证书，并启动服务。
2. Safari打开HTTP网页，例如`http://192.0.2.10:5173`（替换地址），下载测试证书。移动端在“•••”菜单的帮助区查看入口；也可访问`/api/v1/lan-ca.mobileconfig`。
3. 在系统“已下载描述文件”或“通用 → VPN与设备管理”中安装“Qwen ASR 局域网测试证书”。
4. 在“通用 → 关于本机 → 证书信任设置”中，为“Qwen ASR LAN Test CA”启用完全信任。
5. 打开对应HTTPS网页，例如`https://192.0.2.10:5174`（替换地址），允许麦克风后开始收音。

描述文件只包含CA公钥证书，不包含私钥、VPN或设备管理设置。CA私钥保存在服务器被忽略的`runtime/tls`目录中，工具不自动安装任何系统信任。试用结束后可在手机移除描述文件。

参考：[Apple安装描述文件](https://support.apple.com/en-us/102400)、[Apple手动信任证书](https://support.apple.com/en-us/102390)。

## Chrome/Edge HTTP测试例外

在实际收音设备的地址栏打开`chrome://flags/#unsafely-treat-insecure-origin-as-secure`（Edge使用对应`edge://flags/`入口），只添加自己的完整来源，如`http://192.0.2.10:5173`（替换地址），启用后重启浏览器。不要使用通配符。此设置不适用于iPhone/iPad浏览器。

## 配置与证书维护

监听地址、端口、HTTPS开关和广播URL在`config/default.toml`提供通用默认值，在`config/local.toml`进行本机覆盖。配置变更后，在收音和广播都结束时重启。

证书SAN包含自动发现的服务器地址、主机名及配置的广播域名。IP/域名变化或证书即将过期时，运行`scripts/setup-lan-tls.sh`续签，再重启服务。已有CA保持不变时，已信任的手机通常无需重新安装根证书。CA不完整时工具报错，不擅自替换已信任CA。

私钥权限为600，TLS目录为700。`/api/v1/lan-ca.mobileconfig`与`/api/v1/lan-ca.cer`只提供公开根证书，没有私钥接口。Host和Origin按实际服务器地址与配置端口检查；来源检查不等于账号认证，本项目不自动配置公网端口转发。

## 广播与诊断

在`config/local.toml`设置手机可达的`broadcast_public_url`，再开启字幕广播。手机可扫码或打开应用确认加入，HTTP观看不请求麦克风。详见[广播说明](broadcast.md)。

扫码打不开时，先检查手机直接打开配置URL是否成功，再检查同网段连通、Wi-Fi设备隔离、防火墙、DNS和端口。DHCP地址变化或仅服务器有效的代理DNS都可能影响访问。不得将某台设备的测试结果当作所有手机已验收。

空闲时执行`uv run --frozen --no-sync python scripts/verify-lan.py`验证自动发现地址的HTTP/HTTPS、证书链、SAN及私钥权限。该检查不替代iPhone实际安装信任、授权和收音验收。
