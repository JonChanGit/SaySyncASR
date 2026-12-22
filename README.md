# 随声 ASR · SaySync ASR

> 说话成字幕，打字能发声。

**随声 ASR（SaySync ASR）** 是面向听障人士与家人的本地实时沟通工具，让说话内容成为可阅读的字幕。SaySync 由 **Say（说话、表达）** 与 **Sync（同步）** 组成，呼应“字幕随声呈现”。

当前已实现实时麦克风转写、说话人区分、双人重叠识别、局域网字幕广播和扫码观看。**打字后通过 TTS 朗读属于后续规划，尚未实现**；标语表达产品的发展方向。

识别使用 Qwen3-ASR-1.7B **BF16**，支持中英混合、同次收音最多4位说话人、最多2人重叠时分离后分别转写。前后端独立，模型在本地 Mac 运行，观看设备无需安装模型。命令入口暂沿用 `qwen-asr`。

## 克隆与首次安装

目标平台为 Apple Silicon Mac。Python 固定为3.12.8，由uv管理；还需Node.js/npm，前端依赖由锁文件固定。

```bash
git clone https://github.com/JonChanGit/SaySyncASR.git
cd SaySyncASR
cp config/local.example.toml config/local.toml
```

按需编辑 `config/local.toml`。默认模型根目录为项目内的 `.cache/models`，以“组织名/模型名”布局保存；也可在本地覆盖文件中指定现有模型目录，不复制权重到源码目录。

```bash
./scripts/setup.sh
./scripts/download-models.sh
./scripts/doctor.sh --deep
./scripts/start.sh
```

首次安装与模型下载需要网络；完成准备后运行时只读取本地权重。setup冻结安装uv/npm依赖、生成项目私有的局域网测试证书并构建网页；不会自动向系统或手机安装证书信任。

## 家庭版首次使用与升级

更新已有部署时请在收音和广播都结束后停止旧版，在项目根执行 `npm run build --prefix clients/web` 再启动。前后端必须配套升级。原有匿名收音客户端需要改用登录会话。

在服务端本机创建管理员，使用「家庭成员」创建账号或邀请家人注册。成员在「我的账号」登记声纹。首次使用默认开放转写，管理员可以分别设置转写名单和语音控制名单。锁定后可用独立口令“随声，开放转写”和“随声，恢复锁定”切换。默认夜蓝，暖白可在桌面顶栏或手机工具中切换。

详见[账号与权限](docs/user-management.md)、[声纹使用及限制](docs/voiceprint.md)和[界面说明](docs/ui-design.md)。锁定效果仍需家庭现场验证，特别是短句及重叠语音。

## 使用

本机打开 [http://127.0.0.1:5173](http://127.0.0.1:5173)，选择麦克风并点击“开始收音”。“结束收音”会送完尾音并等待转写完成；“取消本次”丢弃未完成结果。清空只影响当前页面，复制使用当前可见的说话人标签。

```bash
./scripts/stop.sh
uv run --frozen --no-sync qwen-asr status
```

服务默认监听所有IPv4网卡，后端8000、HTTP网页5173、HTTPS网页5174。启动脚本不下载模型、不升级依赖、不自动更换端口，只管理本项目登记且身份匹配的进程。其他页面正在收音时，新会话会收到繁忙提示。

移动端顶栏保留开始/结束收音，右上角“•••”打开麦克风、广播、复制和清空等工具；观看端的字号和退出也在菜单中。字幕占满其余可用高度，片段时间按服务端时钟显示。

独立启动可使用 `scripts/start-server.sh` 或 `scripts/start-web.sh`。开发网页在 `clients/web` 运行 `npm run dev`，需先释放对应网页端口。

## 本机配置与字幕广播

个性化路径、局域网地址和域名只写入 **`config/local.toml`**。此文件被Git忽略，优先于 `config/default.toml`；`.env` 也被忽略，但项目目前不自动加载 `.env`。

默认 `broadcast_public_url` 为空，普通转写可用，开启广播前需要配置观看设备实际可访问的完整应用根URL：

```toml
# config/local.toml
model_root = ".cache/models"
# Documentation-only address: replace with your server's reachable address.
broadcast_public_url = "http://192.0.2.10:5173"
```

`192.0.2.10` 是文档保留地址，不能直接作为真实部署地址。可填写自己的服务器局域网IP或域名，包含协议和端口；不填写额外路径、账号密码、查询参数或片段。更改配置后需在收音与广播结束后重启服务。

点击“开启字幕广播”，其他设备可扫码确认加入，或打开应用后接受广播邀请。只同步加入后的字幕，不传音频、不补历史；广播可跨多次收音持续连接，最多32个观看者，各端独立清空。管理员允许免登录后，局域网HTTP可以匿名观看，不需要麦克风权限。

局域网收音受浏览器安全上下文要求约束；iPhone/iPad收音需使用HTTPS，并手动安装、信任项目测试证书。详见[局域网与iPhone说明](docs/lan-access.md)和[广播使用说明](docs/broadcast.md)。域名解析、设备可达性与证书信任由部署者配置。

## 模型与依赖

四个模型由 `config/models.toml` 固定来源、revision及必需文件：

- `mlx-community/Qwen3-ASR-1.7B-bf16`：BF16转写，MLX/Metal。
- `mlx-community/diar_streaming_sortformer_4spk-v2.1-fp32`：说话人活动，MLX/Metal。
- `alibabasglab/MossFormer2_SS_16K`：双人分离，MPS；CPU为较慢参考路径。
- `speechbrain/spkrec-ecapa-voxceleb`：会话内说话人特征匹配，CPU。

模型默认位于 `.cache/models/<组织>/<模型名>`。下载后生成完整性清单，doctor支持深度校验；模型缺失、存储未挂载或revision不符时明确报错，不自动改用其他权重。

uv管理Python依赖与`.venv`，`uv.lock`固定完整版本；npm使用`package-lock.json`。模型、虚拟环境、缓存、前端依赖、构建产物与日志均不纳入源码版本管理。

## 内容与能力边界

登记样本仅用于提取特征，跨会话保存已登记的家庭声纹。无文件转写、真实姓名推断或录音历史。说话人编号仅在当前收音会话内有意义，不确定时显示待确认。重叠两路独立显示，超过两人同时讲话只提示超出能力，不声明已分别还原。

正文仅留在页面内存，刷新或关闭后不恢复；服务日志不记录正文、波形和声纹。旧控制台探针的`--show-text`只用于主动终端诊断，不应重定向保存。

识别质量受声线、语言、噪声、混响和距离影响。四人、相似音色、长期身份稳定性等需现场验收；工程测试通过不代表所有场景的准确率保证。

## 验证与贡献

```bash
python3 scripts/check_repository.py
uv run --frozen --no-sync pytest -q
npm test --prefix clients/web
npm run build --prefix clients/web
```

隔离广播/移动端浏览器检查不占用正式模型会话：

```bash
PLAYWRIGHT_BROWSERS_PATH="$PWD/.cache/playwright" node clients/web/node_modules/@playwright/test/cli.js install chromium
uv run --frozen --no-sync python scripts/verify-broadcast.py mobile.spec.ts broadcast.spec.ts readability.spec.ts app.spec.ts
```

真实模型及局域网检查需要已启动服务，并会占用唯一会话，仅在无真人收音或广播时执行。命令和匿名参考基准见[验证说明](docs/verification.md)。

提交前运行仓库检查，并审阅暂存内容。个性化设置只放本地覆盖文件；不要提交真实用户路径、设备域名、实际IP、运行实例、密钥、录音或权重。示例使用保留文档地址或`.example`域名，提交身份建议使用GitHub隐私邮箱。仓库检查CI只依赖Git与Python标准库，不加载模型。

## 文档

- [字幕广播与扫码观看](docs/broadcast.md)
- [局域网与iPhone收音](docs/lan-access.md)
- [项目PRD](docs/PRD.md)
- [系统设计](docs/system-design.md)
- [HTTP/WebSocket协议](docs/protocol.md)
- [验证说明与能力限制](docs/verification.md)
