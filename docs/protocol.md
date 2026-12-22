# HTTP / WebSocket 协议 v1

局域网实时麦克风，无通用文件转写接口。网页默认使用同源/api代理。直接调试 WS 需要允许的 Origin 和有效登录会话，公开访客观看除外。

## 健康检查

`GET /api/v1/health` 返回status(ready/loading/failed)、四模型ready布尔值、busy、backlog_seconds、instance_id与capabilities。ready返回200，其他503；Cache-Control:no-store。capabilities包含BF16、最多4位说话人/2位重叠、不保存内容。返回值不暴露模型路径、正文、音频或声纹。

## 会话建立

`WS /api/v1/realtime`。允许Origin为本机localhost/IPv4/主机名加已配置HTTP前端/后端端口，或HTTPS前端端口；仍拒绝其他外站Origin。其他来源error(origin_denied)并关闭1008；服务未就绪或已有会话时返回not_ready/busy并关闭1013。

首帧10秒内发送：

```json
{"type":"start","sample_rate":16000,"channels":1,"encoding":"pcm_s16le","language":null}
```

Start另允许可选client_token（32～128字符）、broadcast_id与publisher_token（各至多128字符）。非广播客户端可省略；有活动广播时须匹配广播端页面身份与发布凭据。仍拒绝其他未知字段或编码。收到ready(session_id及实际音频格式)后才发送二进制：单声道有符号16位小端PCM，建议每100ms，单包不超过1秒/32000字节，不能为空或奇数字节。

## 控制与完成

- `{"type":"stop"}`：不再发送音频；排空队列及尾部，completed(reason=stopped)后关闭。
- `{"type":"cancel"}`：停止输入并丢弃未完成结果；completed(reason=cancelled)后关闭。
- 积压超30秒：warning(backlog_limit)，停止接收并排空，completed(reason=backlog_limit)。
- 断连：取消，不恢复、不重放。新会话必须重新建立。

浏览器在发送stop前须确认AudioWorklet滤波与未满包的尾部已经发送；取消无需排空。当前模型调用不能强行中断，服务清理完成前保持租约。

## 事件结构

ready：type、session_id、sample_rate、channels、encoding。

partial/final：type、session_id、segment_id、revision、start、end、text、speaker_id(1..4或null)、speaker_status(provisional/confirmed)、overlap_group_id(字符串或null)。start/end时间单位秒，来自原始样本计数，是片段范围，非逐词时间戳。新增start_at/end_at为带服务端系统时区偏移的ISO 8601绝对时间（毫秒精度），例如2026-11-29T14:35:20.000+08:00。

speaker_update：type、session_id、segment_id、revision、speaker_id、speaker_status。只改变归属，不重复发正文。

warning/error：type、code、message（预设说明，不回传异常输入）。错误包括invalid_start、invalid_audio、invalid_control、inference_failed；警告包括backlog_limit、too_many_speakers。

completed：type、session_id、reason。

## 客户端规则

片段key为session_id+segment_id。只接受更高revision。final表示正文结束，不表示身份一定确定。speaker_update只更新已有行。空final可删除旧空/临时行。

同一重叠组有两个独立segment_id，可共享时间范围，必须分别展示。不能覆盖另一条，也不能按输出通道固定绑定身份。未知身份显示待确认。

客户端关闭后来的旧连接、旧权限请求和旧音频回调。清空后旧片段修订不复现；不同会话按会话顺序排列。所有正文只保留页面内存。

## 局域网附加字段与端点

health增加https_port（禁用时null）。GET /api/v1/lan-ca.mobileconfig仅下载公开根证书的iPhone描述文件，GET /api/v1/lan-ca.cer下载公开CA；均no-store，无私钥接口。HTTP5173与HTTPS5174共用API代理，客户端根据当前页面协议自动使用ws/wss。来源检查不替代登录认证。


## 字幕广播协议

所有接口均no-store或持续WS，同源/api代理。GET /api/v1/broadcast返回active、broadcast_id（无广播时null）、state（waiting/recording/draining/ended）、viewers及configuration_error（正常null）；无正文、凭据或历史。状态可每3秒查询。

WS /api/v1/broadcast/control首帧10秒内发送`{"type":"create","client_token":"32至128字符的页面随机身份"}`。成功返回broadcast_created，含broadcast_id、publisher_token、watch_url、state、viewers。凭据只保留在创建页面内存，禁止放入URL、日志或观看事件。中途绑定通过匹配当前收音Start的client_token完成；后续收音须同时携带三个字段。停止广播发送`{"type":"end"}`；不停止源收音。关闭控制连接同样结束广播。

WS /api/v1/broadcast/watch首帧10秒内发送`{"type":"join","broadcast_id":"指定广播"}`。成功返回watch_ready（broadcast_id、sequence、state）；sequence是加入边界，不补发之前事件。不存在返回broadcast_ended(reason=not_found)，人数满返回error(code=viewer_limit)。观看端不能发送音频或其他管理消息。

两种连接接收ping后回复`{"type":"pong"}`，服务端每10秒心跳，30秒无有效pong断连。非法消息关闭连接。观看断线后可重连原广播，但不得请求历史/续传；刷新重新确认加入。

广播中的partial/final/speaker_update沿用原字段，附加broadcast_id和递增sequence；warning/error同样携带广播标识及序号。客户端按广播隔离，拒绝重复序号，按原revision规则修订；未知片段的身份更新不产生空白行。加入后当前句的完整文字修订可含加入前内容，不回放旧段。广播不转发源ready/completed，改以broadcast_state表达等待/收音/尾音。

broadcast_state含公开状态及观看人数。broadcast_ended含broadcast_id、reason（ended/owner_disconnected/server_stopped/not_found），观看端保留已收文字，不重连其他广播。slow_viewer表示发送队列超限，heartbeat_timeout表示心跳超时；须显示原因，禁止将混合文字复制为多路。各端清空仅本地生效。

配置地址生成链接`<broadcast_public_url>/?watch=<broadcast_id>`，实际规范化根地址末尾仅一个斜杠。扫码只进入确认页，不自动建立观看连接；旧二维码不能加入新广播。


## 服务端实际片段时间

每次收音首个有效且接受的PCM包到达应用时，记录服务端接收时间，减去该包样本数/16000得到本次音频原点。随后将start/end采样偏移映射为start_at/end_at，不使用模型出字时间或客户端时钟。后续网络积压、处理延迟或墙钟校准不重建原点；每次新收音独立锚定。由于上行网络与收音链路延迟，该时间是服务端基准下的估计，不保证与真实发声零误差。

绝对时间在Session事件出口、广播分发之前统一添加，源端与观看端收到相同值。partial/final均附带完整起止时间；speaker_update仅修改身份，客户端保留原绝对时间。保留start/end供排序、时间轴及旧接口使用，不改变其语义。

页面按服务端时间戳自带的时区偏移显示HH:mm:ss范围，客户端不得按观看设备时区重算。跨日期时两端均带YYYY-MM-DD；悬浮信息和可访问名称提供完整日期、秒和UTC偏移，time元素datetime属性保留起点ISO值。旧服务或无有效绝对时间时显示“时间待同步”，不从设备时钟反推。左侧收音时长继续使用相对计时。

## 家庭版认证与扩展

- GET /api/v1/family 返回 setup、local、secure、guests、user、httpsPort、publicURL。登录后可见 locked，管理员另见 members、settings、invites。无模板向量、密码摘要或邀请凭据。
- POST /api/v1/family/{action} 要求同源 Origin 和 X-SaySync 请求头值 1。本机回环或通过项目 HTTPS 代理访问。默认 JSON，错误 detail，成功返回 JSON。初始化、登录、注册及改密签发 HttpOnly、SameSite=Strict 会话，TLS 使用 Secure。登出及重启后失效。
- setup、create、register 使用 login、nick、password，register 额外提供 invite。login 使用 login 与 password。logout、invite、delete_voice 传空对象。invite 成功返回一次性凭据，revoke、toggle 使用整数 id，reset 额外提供 password。profile 使用 nick，password 使用 current 和 password。
- voice 请求为单声道 16 kHz PCM16LE 二进制，最大 2880000 字节。无文件路径、音频下载或转写功能。settings 使用 locked、guests 布尔值，open、restore 字符串，members 数组每项为 id、listen、control。
- 三个 WebSocket 均检查来源和登录会话，只有 watch 在允许访客时可免登录。未获准返回 login_required。ready 增加 locked。mode 事件包含 session_id、locked，按音频顺序生效。无有效锁定名单时返回 voice_unavailable。broadcast_state 增加 locked，发现接口另有 guests。
- 文本事件允许携带 nickname，访客在入队前剔除该字段。空正文 final 撤回相同片段的预览。声纹控制成功时不发送口令正文。认证失败、模型未就绪和名单无效均不能通过旧客户端绕开。
