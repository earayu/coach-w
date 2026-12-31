# coach-w

[English](README.md)

一个一直在你身边的实时语音运动教练。Apple Watch 看着你的身体，耳机里有人陪你说话。

戴上 Apple Watch、带上 iPhone、戴上耳机（首先支持骨传导）出门运动。手表实时采集心率、配速、步频、功率和跑姿，iPhone 把这些指标和你的声音一起送到服务端的教练 Agent，教练通过实时语音模型（首选 Qwen Realtime）说话：提醒、纠正、鼓励、聊天，你随时可以打断它。

只做跑步。手表同步来的跑步记录存在 PostgreSQL，提供个人和可选公开的主页数据接口。

> 状态：M1 数据通路已写好，待真机验收。M2 服务端（教练 Agent、邀请制 token API、部署文件）已部署到香港云主机，公网端到端语音冒烟通过；iPhone App 已有 LiveKit 语音代码，尚未在真机上与服务端对话。M3 教练大脑（时间线、趋势规则、提示调度、跑步档案、手表震动）代码完成，本机端到端冒烟通过，待真实跑步验收。M4（通用兜底档案；断网本机播报与自动重连续接；跑后总结与本机运动记录；手表 GPS 轨迹）代码完成，单元测试与本机端到端冒烟通过，待跑步户外实测。见 [`docs/spec.md`](docs/spec.md)。

## 工作方式

```
Apple Watch（watchOS App）   HKWorkoutSession、实时指标、震动
        │ 镜像 workout 会话
iPhone（iOS App）            音频会话、LiveKit 客户端、断网兜底播报
        │ WebRTC（音频 + data channel）
服务端                        LiveKit Server + 教练 Agent（Python，LiveKit Agents）
        │
Qwen Realtime（DashScope）
```

- **手表是唯一的运动数据源。** 服务端或网络故障不会丢运动记录。
- **模型不猜数字。** 教练说出的每个数字都来自工具调用或注入的状态。
- **代码决定什么时候说，模型决定怎么说。** 导演、事件引擎和提示队列（优先级、冷却、过期、不打断用户）挑选时机；实时模型把每条提示说成自然的话。
- **一个内核，多个运动档案。** `profiles/` 之外不写运动类型分支。
- **可选的 running_page 同步。** 主人可以把 Apple 健康里的每次跑步发布到 [running_page](https://github.com/yihong0618/running_page) 主页：每次跑完 HealthKit 在后台唤醒 App，原始路线只存在服务器上，主页去掉每条路线的起点和终点后再公开（spec 11.1、`deploy/README.md`）。
- **跑步主页。** 公开主页 `/u/{handle}` 和 App 内嵌页：年度总计、荧光轨迹地图、打卡热力图、路线卡片墙，打开就已画好的 1080×1920 分享海报（一键分享）；全部在浏览器里用已隐私裁剪的路线绘制（spec 11.3、`web/`）。

## 仓库结构

```
apple/CoachKit/     Swift 包：线协议和与平台无关的逻辑
apple/iOS, Watch/   iPhone 和 watchOS App（M1）
server/             Python：教练 Agent、token API、运动档案
web/                跑步主页（Preact + Vite），静态文件由 Caddy 提供
protocol/fixtures/  线协议规范样例，两端共用
deploy/             docker compose：Caddy（含主页静态文件）、LiveKit、token API、教练 Agent、PostgreSQL
docs/               设计文档和准备清单
```

## 开发

需要 macOS + Xcode（Swift 6）、[uv](https://docs.astral.sh/uv/) 和 Node 22+（`web/`）。

```sh
./scripts/check.sh      # 全部检查，提交前必须通过
cp .env.example .env    # 填 DASHSCOPE_API_KEY
./scripts/dev.sh        # 本机起 LiveKit + token API + 教练 Agent，不需要 Docker
```

部署到服务器见 [`deploy/README.md`](deploy/README.md)。需要准备的账号、设备和服务器见 [`docs/setup.md`](docs/setup.md)，贡献规则见 [`AGENTS.md`](AGENTS.md)。

## 许可

[Apache-2.0](LICENSE)
