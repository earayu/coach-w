# coach-w 产品设计与技术架构

| | |
|---|---|
| 版本 | v0.1 |
| 日期 | 2026-11-21 |
| 状态 | 草案。M1 待户外真机验收；M2 服务端已部署上云，iOS 已接入 LiveKit（手机端开口对话待实测）；M3 教练大脑代码完成，待真实跑步验收；M4 扩展（骑行 / 兜底档案、断网兜底与重连续接、跑后总结与本机记录、手表 GPS）代码完成，待两种运动户外实测（第 13 节）。COCH-24 起只做跑步和骑行，COCH-25 起只做跑步，跑步记录存进 PostgreSQL，并提供个人与公开主页的数据接口（11.2）。 |

这是 coach-w 最核心的文档。产品范围、领域模型、架构、技术选型都以本文为准；改动这些内容时先改本文，再改代码。

## 1. coach-w 是什么

**一个一直在你身边的实时语音运动教练。** 手表看着你的身体，耳机里有人陪你说话。

用户戴着 Apple Watch、带着 iPhone、戴着耳机（首先是韶音骨传导）去运动。手表实时采集心率、配速、步频、功率、跑姿等指标，iPhone 把指标和用户的声音一起送到服务端的教练 Agent，教练用实时语音模型（首选 Qwen Realtime）在耳机里说话：给指令、纠正、鼓励，也能随时聊天、随时被打断。

目标体验：**像一个骑着电瓶车的教练一直在你边上**，看着你跑，知道什么时候该说话、什么时候该闭嘴。

### 1.1 三个核心点

1. **实时双工语音。** 不是"生成一句台词再播放"，而是像打电话一样的对话：用户随时插话，教练随时被打断，延迟以秒内为目标。
2. **数据驱动、不靠猜。** 教练说出的每个数字都来自手表数据（工具调用或注入的状态），模型不估计、不编造。
3. **通用内核，运动档案。** 数据通路、语音通路、教练编排与运动类型无关；每种运动的差异只写在运动档案（Activity Profile）里。只做跑步（维护者 2026-12-30 起要求做减法：COCH-24 删掉了散步、徒步和"其他"，COCH-25 删掉了骑行）。其余运动名（例如旧版 App 发来的 `cycling`、`walking`）由通用兜底档案接住，不报错。

### 1.2 一等对象是"这次运动"，教练是陪伴者

用户面对的是"今天这次 5 公里"和"我的教练"，不是"一个语音会话"。LiveKit 房间、模型会话、重连都是内部实现。会话断了可以重建，这次运动不能丢：运动数据以手表的 `HKWorkoutSession` 为准，语音中断不影响记录。

### 1.3 与同类项目的区别

| 项目 | 它是什么 | coach-w 的不同 |
|---|---|---|
| [aarc](https://github.com/alphato-o/aarc)（Apache-2.0） | iPhone + Watch 跑步 App，Claude 写台词、ElevenLabs 播放；回话走 Siri 转写 | 学它的编排（Director、优先级队列、过期丢弃、等音乐间隙）和"手表是唯一数据源"；但我们是实时双工语音，教练大脑在服务端，覆盖多种运动 |
| [pace-pilot](https://github.com/fabianferno/pace-pilot)（未声明许可） | iOS → WebRTC → Pipecat → Gemini Live 的跑步教练 | 架构最接近，学它"数据只能通过工具拿"和"运动中只开放少量工具"的思路；**未声明许可，不复制代码** |
| Apple 健身 / Workout App 自带提醒 | 阈值提醒、Pacer | 不能对话，不看趋势，没有人格 |

### 1.4 不做的事

- 自己做 STT → LLM → TTS 的级联作为默认实现。默认是原生 speech-to-speech 实时模型；级联只作为断网兜底或模型不支持时的降级。
- 游泳的实时语音（蓝牙在水下不可用），只做手表震动。
- 在客户端持有模型厂商的 API Key。
- 让模型自己决定什么时候主动说话（见 4.2）。
- 第一版不做账号体系、社交、排行榜、训练计划市场。

## 2. 用户旅程

1. 安装 iPhone App，手表上的 App 随之安装（watchOS App 打包在 iOS App 内）。首次打开授权 HealthKit、麦克风、定位。
2. （可选）运动前在 iPhone 上点「和教练聊聊」，和教练商量今天怎么练（轻松跑、配速 5'30"、心率不超过 Z3、只是随便走走聊聊）。
3. 开始：在 iPhone 上点「跑步」，或者直接在手表上开始。手表开始 workout，**教练随之自动接通**（7.6），用一句话打招呼。用户不需要单独"连接教练"。
4. 运动中：教练按阶段和节点陪跑，异常时主动提醒，用户随时说话。关键提醒同时在手表上震动。
5. 用户说"安静一会儿"或按耳机键，教练静音几分钟；紧急情况（心率过高）除外。
6. 结束：手表保存 workout 到 Apple 健康；教练做一句话总结，接着和用户复盘；双方安静一会儿后教练自己下线。App 里留下本次的指标曲线和教练说过的话。

## 3. 领域模型

```mermaid
erDiagram
  ATHLETE ||--o{ WORKOUT : "每次运动"
  WORKOUT ||--|| ACTIVITY_PROFILE : "按运动类型加载"
  WORKOUT ||--o{ METRICS_FRAME : "手表上报"
  WORKOUT ||--|| COACH_SESSION : "一次教练会话"
  COACH_SESSION ||--o{ COACH_EVENT : "事件"
  COACH_SESSION ||--o{ CUE : "要说的话"
  ATHLETE ||--|| PERSONA : "教练人设"
```

| 对象 | 含义 |
|---|---|
| **Athlete（运动者）** | 用户。年龄、最大心率、心率区间、习惯配速等。第一版存在 iPhone 本地，开始时随会话发给服务端。 |
| **Workout（运动）** | 一次运动，对应手表上的一个 `HKWorkoutSession`。有运动类型、目标、开始/暂停/结束状态。 |
| **Activity Profile（运动档案）** | 一种运动的教练定义：关心的指标和单位、阶段、事件规则、模式（教练 / 陪伴 / 引导）、说话频率、可用工具。见第 5 节。 |
| **Metrics Frame（指标帧）** | 手表每 1–2 秒发出的一帧原始指标。见 6.3。 |
| **Metrics State（指标状态）** | 服务端对指标帧的聚合：最新值、30 秒 / 2 分钟 / 全程窗口、趋势、分段。 |
| **Coach Event（事件）** | 由规则或导演产生的"值得说点什么"的事：心率超区间、整公里、半程、站住不动等。带类型、优先级、负载。 |
| **Cue（提示）** | 准备说出口的一条话：来源事件、优先级、冷却键、过期时间、是否允许打断、是否同时震动。 |
| **Coach Session（教练会话）** | 服务端一次 LiveKit 房间里的 Agent 会话，内部持有实时模型会话。可重建。 |
| **Persona（人设）** | 教练的性格与语气（严厉 / 温和 / 毒舌）、声音、话多话少。 |

### 3.1 用户与扩展

目标是以后像 Keep 一样开放注册，但现在只有维护者和几个朋友用。原则：**留好接缝，不提前建系统。**

**现在（M2 起，邀请制）：**

- 每台 iPhone 首次启动生成一个 `athlete_id`（UUID，存 Keychain）。运动者资料（最大心率、心率区间、习惯配速）存在手机上，开始运动时随会话发给服务端。
- token API 用**邀请码**换 LiveKit token：服务端环境变量里配一组邀请码，每个码对应一个人（名字和每日语音分钟上限）。不建数据库。
- 服务端教练状态只在会话内存里，按 `athlete_id` 区分；日志只记 `athlete_id`，不记名字。
- 每日语音分钟上限从第一天就有：实时语音模型按时长计费，朋友用也要防止意外超支。

**M2 的实现（`server/src/coachw/api/`）：**

- 邀请码在环境变量 `COACHW_INVITES`：逗号分隔的 `code:name:daily_minutes`，码至少 12 个字符。比较用常量时间。名字只给运维看，不进日志、不进 token、不发给 Agent。
- `POST /v1/session`，请求体 `{invite_code, athlete_id}`（`athlete_id` 必须是 UUID）。成功返回 `{server_url, room, token, token_expires_at, max_session_s}`；未知邀请码 401，`athlete_id` 不合法 422，当日分钟不足 429（见下）。
- token：每次新建一个房间 `coach-<随机>`，只能加入这个房间；identity 是 `athlete_id`；有效期 `COACHW_TOKEN_TTL_S`（默认 10 分钟，只管"多久内能加入"）；房间配置里 dispatch 教练 Agent（`coach-w`），最多 2 个参与者。participant metadata 里签入 `{athlete_id, max_session_s}`，客户端改不了。
- 分钟上限按邀请码（即按人）计，"一天"按 `COACHW_QUOTA_TZ`（默认 Asia/Shanghai）。签发 token 时预占本次会话上限 `min(当日剩余, COACHW_SESSION_MAX_MINUTES)`，剩余不足 `COACHW_MIN_SESSION_S`（默认 60 秒）时返回 429。LiveKit webhook（`participant_joined` / `participant_left`，只在本机回环地址可达）把预占结算成实际在房间里的时长；token 过期仍未加入的预占自动释放。并发拿多个 token 也不会超额。同一 `athlete_id` 再次申请（断线重连、加入失败后重试）时，它之前的会话不再按预占计，只计实际在房间里的时长：手机同一时间只有一路语音，LiveKit 还没察觉断线的旧会话不能让重连因"分钟用完"失败（会话上限等于每日分钟时必现）。
- 会话时长上限由 Agent 执行：到 `max_session_s` 时说一句告别，然后删除房间。只有上限被当日剩余分钟压低（小于 `COACHW_SESSION_MAX_MINUTES`）时才说"今天的时长用完了"；单次会话到顶时说"这一次的时长到了，可以重新连接"。
- ~~计数只在 API 进程内存里，进程重启当日用量清零。~~ COCH-45 起已结算的时长存 PostgreSQL（见下方"免费数据 + Pro 语音"），重启不清零。

**必须守住的接缝：**

- 服务端所有接口和会话都带 `athlete_id`，不出现"只有一个用户"的假设（全局单例状态、写死的个人参数）。
- 运动者资料是会话的输入，不写死在提示词或代码里。
- 邀请码校验集中在 token API 一处，以后整体换成正式登录。

**Sign in with Apple 账号（2027-01-01，维护者要求，COCH-39 · P2.1a 服务端底座）：**

任何跑者从 App Store 下载即可用 Apple ID 登录，不再需要邀请码；邀请码在 iOS 切到 Apple 登录（P2.1b）并验证前继续可用（双模）。

- 数据：`users` 行仍然就是运动者（`athlete_id` 仍是教练、LiveKit identity、跑步记录的键），加 `apple_sub`（唯一）、`email`（Apple 给的地址，常是隐私中继，私有，不返回、不进日志）、`subscription_tier`（默认 `free`，P2.3 收费预留，目前全部功能对所有人开放）。`refresh_tokens` 只存 SHA-256（迁移 `0003_apple_auth.sql`）。
- `POST /v1/auth/apple` `{identity_token, nonce?, display_name?, invite_code?, athlete_id?}`：用 Apple 官方 JWKS（`https://appleid.apple.com/auth/keys`，内存缓存 1 小时，未知 `kid` 最多每分钟提前刷新一次；Apple 不可达时用已缓存的公钥，一个都没有时 503）验 RS256 签名、`iss == https://appleid.apple.com`、`aud == APPLE_BUNDLE_ID`（默认 `com.earayu.coachw`）、`exp`（60 秒时钟偏差）、`iat`、`sub`；带 `nonce` 时校验 token 里的 `nonce` 等于它的 SHA-256。失败 401。
  - 新 Apple ID：新建一行，服务端生成 `athlete_id`，不绑邀请码，`is_public=false`、`privacy_trim_m=200`、随机可读 handle `runner-xxxxxx`。同一 Apple ID 再登录得到同一账号。
  - 种子用户认领：首次登录时带上原来的邀请码 + `athlete_id`，把 Apple ID 绑到原来那一行，跑步记录和教练记忆原样保留。仅当这个邀请码就是该运动者绑定的邀请码、且该行还没绑任何 Apple ID 时允许；邀请码不对、不存在或已被别的 Apple ID 绑定一律 403；这个 Apple ID 已有别的账号时 409。邀请码只在 Apple 验签通过后才查，所以这个接口不能拿来试邀请码。认领后该行保留 `invite_name`，旧版 App 用邀请码照常可用。
  - 返回 `{token_type: "Bearer", access_token, expires_in, refresh_token, refresh_expires_in, user: {athlete_id, handle, display_name, is_public, privacy_trim_m, subscription_tier}, created, claimed}`。
- 会话：access token 是 HS256 JWT（`JWT_SECRET`，至少 32 字节，`sub` = `users.id`，默认 15 分钟 `COACHW_ACCESS_TOKEN_TTL_S`）；每个请求都按 `sub` 查用户，账号删了 token 立刻失效。refresh token 32 字节随机，默认 60 天（`COACHW_REFRESH_TOKEN_TTL_DAYS`）。`POST /v1/auth/refresh` 每次轮换，旧的立即作废；已作废的再被使用视为泄露，该用户全部 refresh token 作废。`POST /v1/auth/logout` 作废一个（幂等 204）。**没有默认密钥**：未设 `JWT_SECRET` 时这些接口 503、不接受任何 Bearer，邀请码照常；设了但太短时 API 启动失败。
- 双模鉴权（`api/deps.py`，唯一判断"是谁"的地方）：`/v1/me/*`、`/v1/session`、`/v1/providers`、`POST /v1/running-page/workouts` 先认 `Authorization: Bearer`（有这个头就必须有效，否则 401，不回退到邀请码），运动者取 token 用户那一行的 `athlete_id`，请求里带的任何 `athlete_id` / 邀请码都忽略；没有 Bearer 时照旧认邀请码 + `athlete_id`。Apple-only 账号没有邀请码，用邀请码访问它的 `athlete_id` 一律 403。
- 语音分钟：认领过的账号沿用原邀请码的每日分钟（和旧 App 共用同一份账本与房间）；没有邀请码的账号用免费额度（COCH-45 起是 `COACHW_FREE_DAILY_MINUTES`，默认 15；旧名 `COACHW_ACCOUNT_DAILY_MINUTES` 在新名未设时仍生效）。
- ~~running_page 上传仍受 `RUNNING_PAGE_ALLOWED_ATHLETE_IDS` 约束，新账号上传 403。~~ COCH-45 起所有合法用户都能把跑步存进自己的记录，白名单只管发布到 running_page（11.1）。
- 注销（App Store 审核指南 5.1.1(v)）：`DELETE /v1/me`，只接受 Bearer（邀请码 401），一个事务内删掉该用户的 `coach_memories`、`refresh_tokens`、`workouts` 和 `users` 行，只按这个 `user_id` 删；公开主页立刻 404；重复调用 204。COCH-42 起同时删掉这个 `athlete_id` 的会话记录文件、`memory/<athlete_id>.json` 和 `feedback/*.jsonl` 里属于他的行（`api/erase.py`；生产 compose 给 api 也设了 `COACHW_TRANSCRIPT_DIR` 并挂上 agent 的同一个 `transcripts` 卷）。单个文件读不了、被截断或不是合法 UTF-8 时只记错误类型并跳过，继续删其余文件，接口仍返回 204。改写反馈文件时和 agent 追加反馈共用同目录的 `<日期>.jsonl.lock`（`fcntl.flock`，`coachw/filelock.py`），整段读-滤-写唯一临时文件-`os.replace` 都在锁内，不会吃掉别人刚追加的反馈。会话记录只在开头写身份行时创建文件，之后的追加不带 `O_CREAT`：注销时还在进行的会话不会把删掉的文件重新建成一个没有身份行、以后再也删不掉的孤儿文件。已经发布到 running_page 公开仓库的数据不在这次删除里，待后续处理。

**免费数据 + Pro 语音（2027-01-01，维护者要求，COCH-45 · P2.3a 服务端底座）：**

商业模型：跑步统计、轨迹、主页、海报永久免费；只有实时语音教练按分钟计，免费体验 + Pro 订阅解锁更多分钟。

- 每日分钟：没有邀请码的账号 `COACHW_FREE_DAILY_MINUTES`（默认 15）；邀请码（含认领后的 Apple 账号）沿用邀请码的 `daily_minutes`，不降级；有效 Pro 订阅取 `max(邀请码或免费额度, COACHW_PRO_DAILY_MINUTES)`（默认 180）。`POST /v1/session` 和 `GET /v1/me/entitlement` 用同一段逻辑（`api/entitlement.py` 的 `Allowances`）。`POST /v1/session` 查 Pro 时数据库慢（2 秒）或出错只少给这一次的 Pro 分钟，不影响拿 token。
- 账本持久化（迁移 `0004_quota_entitlements.sql`）：`voice_usage_daily(quota_key, day, used_seconds, updated_at)`，主键 `(quota_key, day)`，`day` 按 `COACHW_QUOTA_TZ`。`quota_key` 是 `account:<users.id>`，或 `invite:<邀请码 SHA-256 前 32 位十六进制>`（邀请码是密钥，不入库）。LiveKit webhook 结算（`participant_left`、`room_finished`）时把该 key 当天的累计秒数（不是增量）交给单线程写入队列，`used_seconds = GREATEST(used_seconds, 累计值)` 幂等写入，按顺序执行，不阻塞事件循环；写失败记日志（key 前缀和日期），待写缓冲里每个 key 只留最大的累计值，下一次写入、`flush()` 或关闭时重试，提交成功才移出。PG 已提交但确认丢失（连接断开）时重试写同一个累计值，不会重计（不丢、不重计）。`account:` 的结算在同一事务里先 `SELECT 1 FROM users WHERE id = … FOR KEY SHARE`，账号已注销（通话中 `DELETE /v1/me`）就丢弃，不留孤儿行。API 启动时读回当天所有 key 的已用秒数；读不到时和迁移一样启动失败（容器自动重启重试），不静默从零开始一整天。预占和进行中的会话仍只在内存（内存锁处理在途并发预留，规则同上）。只有一个 API 进程拥有账本（生产 compose 就是一个）。注销账号时删掉它的 `account:` 账本行；邀请码的账本是共用的，不删。
- 权益表：`user_entitlements(user_id 主键 → users ON DELETE CASCADE, plan 'free'|'pro', product_id, original_transaction_id, expires_at, updated_at)`，`original_transaction_id` 部分唯一索引。`plan = 'pro'` 且 `expires_at > now` 才算 Pro。`users.subscription_tier`（COCH-39 预留列）不再用于判断，以权益接口为准。
- `GET /v1/me/entitlement`（Bearer 或 `X-Invite-Code` + `X-Athlete-Id`，只读不建行）：`{plan: "free"|"pro", is_pro, daily_voice_minutes, used_voice_minutes, remaining_voice_minutes, product_id, expires_at}`；分钟保留一位小数，`used` 含当前预占（与 `POST /v1/session` 的判断一致）；不是有效 Pro 时 `product_id` / `expires_at` 为 null。不返回任何交易 id。邀请码不对 403、未登录 401。
- `POST /v1/me/subscription/apple`（只认 Bearer，邀请码 401）`{signed_transaction}`：StoreKit 2 的 `Transaction.jwsRepresentation`。验签（`billing/storekit.py`）：header `alg = ES256`，`x5c` 恰好三张证书；根证书与内置的 Apple Root CA - G3 逐字节相同（SHA-256 `63343abf…3e9179`，有测试）；中间证书由根签发、叶子由中间证书签发（签名 + issuer），中间证书是 CA 且带 Apple WWDR 标记 OID `1.2.840.113635.100.6.2.1`，叶子不是 CA、带 App Store 收据签名标记 OID `1.2.840.113635.100.6.11.1`、是 P-256 公钥；JWS 签名用叶子公钥校验；三张证书的有效期按签名覆盖的 `signedDate` 判断（与 Apple 官方库离线验签一致：年订阅几个月后恢复时，当初签发的叶子证书可能已轮换过期），`signedDate` 比服务器时钟超前 5 分钟以上则拒绝，缺省时按当前时间；订阅是否到期（`expiresDate`）始终按当前时间。没有跳过验签的开关，测试只能换成自己的根证书。然后：`bundleId == APPLE_BUNDLE_ID`、`productId ∈ APPLE_PRO_PRODUCT_IDS`（默认 `com.earayu.coachw.pro.monthly,com.earayu.coachw.pro.yearly`）、`environment` 为 `Production`，或在 `APPLE_STOREKIT_ALLOW_SANDBOX`（默认开：TestFlight 和 App 审核都走沙盒）时为 `Sandbox`、未撤销、`expiresDate > now`；App 设了 `appAccountToken` 时必须等于本账号的 `athlete_id`（或 `users.id`），否则 403。不满足 422（不回显 JWS）；带 `revocationDate` 的交易先把本账号上这笔订阅降为 free 再 422。通过后写 `user_entitlements`；同一笔订阅再次提交只会把 `expires_at` 往后推，旧的续订不会缩短。**一笔订阅（`original_transaction_id`）同时只解锁一个账号**：已绑在别的账号上时 409，防止一个 Apple ID 的订阅被无限账号共用；那个账号注销后（行级联删除）才能绑到新账号。返回与 GET 同结构。日志只记 `user_id`、环境和拒绝原因，不记 JWS 和交易 id。
- 未做（P2.3 后续）：App Store Server Notifications V2（续订、退款的服务端推送）和 App Store Server API 主动查询；现在靠 App 在购买、恢复、启动时重新提交最新交易。

**轻量限流（COCH-45）：**

`POST /v1/auth/apple`、`POST /v1/auth/refresh`、`POST /v1/session`、`POST /v1/running-page/workouts` 按（接口，客户端地址）做 60 秒滑动窗口内存限流（`api/ratelimit.py`），超限 429 + `Retry-After`（向上取整的秒数，至少 1），被拒的请求不计数。默认每分钟 20 / 60 / 30 / 120 次（`COACHW_RATE_LIMIT_AUTH_APPLE`、`_AUTH_REFRESH`、`_SESSION`、`_WORKOUTS`，0 = 不限；`COACHW_RATE_LIMIT_ENABLED=0` 全关）。上传 120 次 / 分钟即每分钟 6000 条历史跑步，不误伤分批导入和断线重连。客户端地址取 uvicorn 解析的地址：生产 Caddy 在同机 127.0.0.1 反代，uvicorn 默认信任它的 `X-Forwarded-For`。最多跟踪 2 万个 key，超了先清空闲的。只防失控循环和脚本刷接口，不防分布式攻击。

**以后：**

- iOS 切到 Sign in with Apple（P2.1b），之后下线邀请码。
- iOS 接 StoreKit 2 购买 / 恢复并调用上面两个接口（P2.3b）；App Store Server Notifications V2。

## 4. 教练如何工作

### 4.1 分层

```text
MetricsFrame ─▶ MetricsState（多窗口趋势）
                    │
       ┌────────────┼──────────────┐
       ▼            ▼              ▼
  Director     EventEngine    Tools（get_metrics / adjust_target …）
 （阶段+节点）  （阈值+趋势）          ▲
       └─────┬──────┘                │
             ▼                       │
   CueQueue（优先级 / 冷却 / 过期 / 闭嘴规则）
             │                       │
             ▼                       │
   Realtime 模型会话 ─────────────────┘
  （把 cue 说自然 + 自由对话）
             │
             └─▶ 关键 cue 同时下发手表震动
```

### 4.2 原则：时机由确定性代码决定，表达交给模型

- **说不说、什么时候说**由 Director、EventEngine、CueQueue 决定，是可测试的普通代码，没有例外。COCH-28 删掉了写稿模型、定时唤醒和按间隔的陪伴闲聊（原 4.2.1、4.2.2 的折中）；安全提醒、纠正、节点播报和用户交代的事仍由程序触发。
- **怎么说**交给模型：CueQueue 放行一条 cue 时调用 `generate_reply`，内容里带上事实（"心率 178，已连续 25 秒高于 Z4 上限 172"）和语气要求，模型说成一句自然的话。v2 教练内核（流水线提供方，4.2.1）用 `generate_reply(instructions=...)`；旧的 Qwen Realtime（`qwen`，只为 A/B 保留）仍以**用户角色的文字消息**（`generate_reply(user_input=...)`，以"【教练提示】"开头）传入：Qwen 把 `instructions=` 做成的会话中途 system 消息基本不理会（14.1），它的系统提示词另附一段说明【运动状态】/【教练提示】不是用户说的话。
- **常识交给模型，但要在开口那一刻提醒**：不为"骑车被当成跑步"之类的情形写专门规则（覆盖不全）。系统提示词说明教练懂运动常识、数据不合常识时直说并问用户、【教练提示】里的"鼓励"只是默认语气；除安全提醒外，每条【教练提示】还带一句"说之前先用常识想一想，这些数据放在用户正在做的某运动里说不说得通"。2026-11-22 实测（COCH-15，`qwen-audio-3.1-realtime-flash`，纯文本探针）：只写在系统提示词里时，"第 3 公里 4 分 22 秒、心率 127、步频 72"三次都照念或夸；cue 里带上这句后五次中四次指出步频不对并问用户，另一次只播报不夸；正常的 5 分 30 秒公里五次都没有误报。
- **自由对话**是实时模型的正常行为。用户问数据时，模型必须调用工具（`get_metrics` 等），系统提示词里明确禁止估计数字。

#### 4.2.1 v2 教练内核与 Route A（COCH-28）

- **短人设代替提示词墙**：`agent/coach.py` 的 `INSTRUCTIONS` 不超过 400 字（数字只来自工具或注入的状态、禁止估计；不复读；数据先过常识；不是医生；结束时复盘）。具体做法写在各工具的说明里。旧 Qwen 路径额外附 `LEGACY_NOTES`。
- **实时状态以 system 上下文注入**：v2 下，用户一句话说完（`on_user_turn_completed`），把那一刻的【运动状态】作为 `role="system"` 消息加进**这一次回复的上下文副本**，紧挨在用户的话之前；不写进会话历史，所以历史里不堆积旧读数，也没有定时刷新。旧 Qwen 路径保留原做法：用户角色的状态摘要、30–60 秒刷新和开口即刷新（`agent/loop.py`，只在 `legacy` 时开）。
- **Qwen 绕行只留在 `qwen` 路径**：空转写打断（`TurnGuard`）、暂存用户音频等搬到 `providers/qwen_turns.py`，由 `providers.attach_workarounds` 只对 `qwen` 装上；v2 用原生工具调用。
- **Route A 流水线**（`providers/route_a.py`）：ASR `qwen3-asr-flash-realtime`（DashScope 实时 WebSocket，`server_vad` 静音 500 ms，`providers/dashscope_asr.py`）+ Silero VAD（打断检测）→ 大脑 → 分句（`providers/sentences.py`：第一段到逗号且不少于 10 字就送出，之后按整句，单段最长有上限）→ 双工 TTS `qwen-audio-4-tts`、音色 `longanhuan_v4`（`providers/dashscope_tts.py`：连接池复用一个 WebSocket，每次回复一个 task；被打断时直接丢弃这条连接，晚到的旧音频不会播出；服务端欠着 `task-started`、已发文字的音频或 `task-finished` 时超过流的超时不吭声就按超时失败、丢弃连接并预热新连接，等大脑写下一句不算欠）。ASR 建连超时和传输层错误映射为 LiveKit 可重试的 `APITimeoutError` / `APIConnectionError`，断了会重连。
- **两个提供方**：`v2_pipeline_sol`「深度教练」：大脑是 Magpie 的 `codex/gpt-6.2-sol`（低推理强度），用 `llm.FallbackAdapter` 兜底到极速大脑：单次尝试超时（`COACH_SOL_TIMEOUT_S`）、5xx、429、网络错误时这一轮立刻由极速大脑回答，后台探测恢复后切回。`v2_pipeline_fast`「极速教练」：DashScope `qwen4-35b-a3b`，关思考。配置了 `MAGPIE_API_KEY` 时默认深度教练，否则极速教练；`COACHW_PROVIDER` 可覆盖。`qwen`（Qwen Realtime）保留作 A/B。
- **客户端零 Key、产品名**：所有模型 / ASR / TTS 密钥只在服务端环境变量里。`/v1/providers` 的 `label` 是面向跑者的名字（COCH-42 起是 4 位教练，见 4.2.3），不出现模型名、厂商名或环境变量名，`missing_env` 恒为空；服务端没配好的提供方在 `/v1/session` 返回 400。

#### 4.2.2 跑者记忆与画像卡（COCH-28）

- **跑者是谁**：token API 用邀请码和 `athlete_id` 在 PostgreSQL 里找到或建出用户（`workouts/store.ensure_user`），把 `user_id` 签进 `SessionMeta`；没有数据库、邀请码对不上、数据库出错或 2 秒内没查到时为空（不拖慢手机 15 秒的取 token），教练照常工作，只是没有记忆。
- **`coach_memories` 表**（迁移 `0002_coach_memories.sql`，`runner/memories.py`）：`kind` 为 `injury` / `goal` / `preference` / `note`，按用户隔离、随用户删除。教练调用 `remember_preference(kind, content)` 记下长期偏好：同一内容不重复存，同类相近内容更新原条；`forget_preference(content)` 删除。每人保留的条数有上限。
- **RunnerProfileCard**（`runner/card.py`、`agent/runner_context.py`）：会话开始时一条只读 SQL 取跑步汇总，加上记忆，生成不超过 300 字的【跑者画像】（总次数、近 7 天、距上次多久、常见心率区间、配速变化、伤病 / 目标 / 偏好），附在系统提示词后面；新跑者给"新跑者"兜底。取卡超时 3 秒或数据库出错时不带卡。日志只记条数。
- **`get_history`** 先直接查 PostgreSQL 的跑步记录（最近 N 次或最近 N 天），没有用户或库、查询出错或 3 秒没结果时退回手机 RPC。同一跑者的记忆写入先锁住他的 `users` 行，新跑者并发的第一次写入也不会存成两条。
- **用户交代的事**（`coach/requests.py`）：教练调用 `remember_request(text, every_minutes, every_km, lasting)` 记下来，`forget_request(id)` 取消（0 取消全部）。支持**按时间**（`every_minutes`，最短 30 秒）和**按距离**（`every_km`，最短 0.1 公里；模型未传 `every_km` 时也会从 `text` 里解析"每公里 / 每 500 米 / 每两公里"等表达）两种周期，最多 10 条。到时间或到距离（只算运动进行中、手表数据新鲜、用户真正开始运动后）由 brain 放出一条节点优先级的 cue；与公里分段同时到达的距离要求会合并进分段播报。所有要求都写进【运动状态】的"用户交代过：#1「…」"，不带周期的（"别叫我加油"）靠这条让模型照做。要求和口述的产品意见仍存在 `COACHW_TRANSCRIPT_DIR/memory/<athlete_id>.json` 和 `feedback/<日期>.jsonl`（`agent/memory.py`、`agent/feedback.py`），只存用户的原话。

#### 4.2.3 「选跑步教练」人格体系（2027-01-01，维护者要求，COCH-42）

跑者在 App 里选的是一位教练，不是一条技术线路。客户端看不到任何模型名、厂商名或"内测""对比"字样。

- **单一真源**：`providers/__init__.py` 的同一张表。`COACH_SPECS` 是 4 位教练，每位是"人格 + 引擎 id + 音色"；`ENGINE_SPECS` 是它们跑在上面的引擎和开发对比线路（`experimental=True`）。没有第二套配置。

  | id | 名字 | 引擎 | 风格 |
  |---|---|---|---|
  | `warm`（默认） | 林教练 · 温和私教 | `v2_pipeline_sol` | 沉稳温和、懂鼓励，结合近期跑量和心率给具体不焦虑的建议 |
  | `strict` | 雷教练 · 硬核备赛 | `v2_pipeline_sol` | 盯配速和心率区间，直给间歇 / 阈值建议，干脆利落 |
  | `buddy` | 小满 · 轻松跑友 | `v2_live_duplex`（Route B 全双工 + 后台顾问） | 夜跑搭子，随时插话打断，聊着天跑完 |
  | `pacer` | 阿风 · 极速配速员 | `v2_pipeline_fast` | 开口最快、一句话，专注每公里节奏与呼吸 |

- **人格只换第一行**：`agent/coach.py` 把提示词拆成 `IDENTITY`（一行身份）+ `RULES`（数字只来自实时数据、禁止估计、不复读、不是医生等）。选了教练时，身份行换成教练自己的，再加一两行风格，`RULES` 一字不改；每位教练的完整提示词不超过 450 字（测试断言）。没选教练（旧版 App 发的引擎 id）时提示词与之前完全相同。
- **音色**：每位教练可用 `COACH_VOICE_<ID>`（如 `COACH_VOICE_STRICT`）单独设音色，Route A 进 TTS 的 `voice`，`buddy` 进 4-live 的 `voice`；没设时用引擎默认音色（`longanhuan_v4` / `yunshu`）。代码里不写死未实测的音色名：4-live 遇到不认识的音色会直接 1011 断开（见 `qwen_live.py`），所以各教练的音色等在 DashScope 控制台试听确认后再在 `.env` 里设（待验证）。
- **一次选择怎么到 Agent**：`POST /v1/session` 收到教练 id 时，`SessionMeta.voice_provider` 写它的引擎 id、新字段 `coach_id` 写教练 id（可缺省）；比教练更早的 Agent 只看 `voice_provider`，照样跑起来。Agent 的 `worker.resolve_coach` 取 `coach_id`，否则取 `voice_provider`，都没有就用服务端默认（`COACHW_PROVIDER`，默认 `warm`），再据此选引擎、人格（`persona_of`）和音色（`coach_voice`）；v2 内核、状态进 instructions、后台顾问、Qwen 绕行都按引擎判断。
- **列表与兼容**：`POST /v1/providers` 默认只返回 4 位教练（`id`、`label`、`title`、`detail`、`tagline`、`kind`、`configured`、`is_default`，另有恒为空的 `missing_env`），`default_provider` 是 `warm`；服务端设 `COACHW_SHOW_EXPERIMENTAL_PROVIDERS=1`、或请求体 `experimental: true`、或 `?experimental=1` 时才附上引擎和开发对比项（`qwen`、`v2_live_omni`、`openrouter`、`openai`、`gemini`、`xai` 等）。`POST /v1/session` 同时接受教练 id 和 Build 16/17/18 发的旧 id（`v2_pipeline_sol`、`v2_pipeline_fast`、`v2_live_duplex`、`v2_live_omni`、`qwen`），旧 id 原样跑原来的引擎、不加人格。`COACHW_PROVIDERS` 只限制实验项；它点名了某位教练时，教练也只留点名的。
- **门禁**：`server/tests/test_coach_personas.py`（秒级、无网络无模型）断言默认列表里 `title` / `label` / `detail` / `tagline` 不出现 `qwen`、`gpt`、`claude`、`opus`、`sol`、`magpie`、`dashscope`、`openai`、`gemini`、`grok`、`内测`、`实验`、`对比`，并覆盖 `configured` 随 Key、4 位教练的 `SessionMeta` 与 `resolve_coach`、人格提示词互不相同且共用 `RULES`、旧 id 兼容、音色到达 TTS / 4-live。
- 用户的提问照常由模型直接回答，必须调用工具或使用注入的状态。

### 4.3 Director：一次运动的时间线

- 阶段由运动档案定义，例如跑步：准备 → 热身 → 主训练 → 放松 → 结束。
- 节点：开始、每公里（或每 N 分钟）分段、半程、最后一公里、结束。
- 节点之间没有按间隔的陪伴闲聊（COCH-28 删除）：没有节点、纠正或用户交代的事时教练不主动开口，用户随时可以聊。
- **真正开始运动的时间**（COCH-22）：手表可能早就开始计时了（那次用户先开了 6 分钟车）。档案可以给一个 `moving(读数)`，判断这一秒像不像在做这项运动（跑步：步频 ≥ 120 且速度不超过 7.5 米/秒；没有步频时速度 1.5–7.5 米/秒）。`MetricsState.moving_since_s` 记下第一次像的时刻。在那之前 Director 不播开始、分段、阶段和陪伴，期间跑过的分段以后也不补报；开始节点在真正开始时才播，晚于 60 秒的还会说明"手表已经计时 6 分钟，用户现在才真正开始跑步"。热身等阶段和规则的 `after_s` 从真正开始算（`effort_s`）。【运动状态】写明"用户从手表计时 6 分起才真正开始跑步，实际跑步了约…"，`get_progress` 多了 `moving_since_elapsed_s`、`active_s`。安全规则（心率）不受影响。

### 4.4 EventEngine：看趋势，不看瞬时值

- 输入 MetricsState，输出 CoachEvent。规则写在运动档案里。
- 规则基于窗口而非单点，例如"心率连续 20 秒高于区间上限"、"最近 2 公里每公里掉速超过 10 秒"、"后半程触地时间比前半程增加 8%"。
- 传感器缺失时规则自动失效，不能产生误报（例如没有跑步功率就没有功率规则）。
- **地形与海拔累计**（COCH-22）：`MetricsState` 保留 10 分钟窗口并做 2 米死区滤波累计整场爬升/下降（`session_ascent_m` / `session_descent_m`）。`MetricsState.climb(window_s)` 用窗口两端各 3 个样本的平均海拔之差除以这段距离（至少 80 米，避免慢走或气压抖动误报）得到坡度。规则 `Grade` 同时检查坡度与最小海拔变化（`min_alt_m`），跑步档案配了短陡坡（60 秒、坡度 ≥ 3%、海拔变化 ≥ 4 米）和长缓坡（180 秒、坡度 ≥ 2%、海拔变化 ≥ 6 米）两条规则（共用 `terrain` 冷却键，冷却 5 分钟）："上坡心率升高、配速变慢是正常的，步子收小、保持步频、按用力感跑"。最近 1 分钟（坡度 ≥ 2% 且海拔变化 ≥ 3 米）或 3 分钟（坡度 ≥ 2% 且海拔变化 ≥ 6 米）满足条件时，【运动状态】和每条非安全 cue 都带上地形说明，累计爬升/下降 ≥ 10 米时也一并写入；`get_metrics` 给出 `alt_change_1min_m`、`grade_pct`、3 分钟坡度及本场累计爬升/下降。跑步档案的指标加了海拔。
- **分段掉速不重复**：`SplitTrend`（`pace_drift:<n>`）对 `coach.resume` 恢复的旧分段不回放，且每个新分段索引只触发一次（`cooldown_s = inf`），避免续接或慢走停顿时重复念前几公里用时。

### 4.5 CueQueue：闭嘴比说话更难

- **优先级**：紧急（安全类，如心率过高）> 纠正 > 节点播报 > 陪伴闲聊。
- **冷却**：同一冷却键在冷却时间内不重复。
- **过期**：每条 cue 有过期时间，过期直接丢弃，不迟到播报（借鉴 aarc）。
- **不插话**：用户在说话时不放行非紧急 cue；教练正在说话时，只有紧急 cue 可以打断。
- **静音**：用户要求安静时，在静音时长内只放行紧急 cue。
- **密度**：档案定义每分钟最多说几次、两条至少间隔几秒。

### 4.6 三种模式

| 模式 | 适用 | 行为 |
|---|---|---|
| 教练 | 跑步 | 有目标，主动纠正和鼓励，节点播报完整 |
| 陪伴 | 通用兜底（COCH-24、COCH-25 删掉散步、徒步、骑行后没有专属档案用它） | 以自由聊天为主，偶尔报距离和时间，加安全关怀；几乎不纠正 |
| 引导 | 瑜伽、拉伸、冥想（后续） | 慢语速，按节奏带着做 |

### 4.7 工具

运动中只开放少量工具，降低延迟（pace-pilot 的经验）。通用工具：`get_metrics`、`get_progress`、`get_trend(minutes)`（按分钟回看最近 2–10 分钟的心率、配速/速度、步频、海拔趋势）、`get_history(activity, limit)`（经 LiveKit RPC `coach.history` 向手机查询最近已保存的本机运动摘要，不含坐标和对话全文）、`set_quiet(minutes)`、`end_workout_summary`。档案可增加自己的工具，例如跑步的 `adjust_target_pace`。

Qwen Realtime 的 function calling 经 `livekit-plugins-aliyun` 1.8.10 端到端可用（14.1），但插件有一个缺陷要绕开：Qwen 常在用户这句话的转写到达之前就调用工具，插件在工具返回后同步上下文时，把这条还没有文字的语音消息当成空消息**从服务端会话里删掉**，模型随后回答的是更早的一条文字消息（实测表现为重复开场白或答非所问）。`coachw.providers.qwen` 在同步时保留这类待转写的用户消息，修复后连续 3 轮冒烟全部答对。升级插件时先跑冒烟（7.2），确认问题是否已在上游修复。

工具结果以 JSON 字符串返回（框架会把非字符串结果 `str()` 成 Python 表示）。不可用时的退路仍是"每次 cue 的指令里带上最新指标"。

M3 的工具：

| 工具 | 返回 |
|---|---|
| `get_metrics` | 最新一帧里有的指标、`age_s`、`pace_per_km`（档案按速度读的运动改为 `speed_kmh`）、`spoken`（档案给出的各指标口语读法，如跑步"每公里 5 分 30 秒"）；超过 10 秒没有新帧时 `available: false`；不含坐标 |
| `get_progress` | 阶段、用时、距离、最近 5 个分段（用时和分段平均值）、目标与剩余距离、静音剩余时间 |
| `set_quiet(minutes)` | 静音 0–30 分钟（0 取消），期间只放行紧急 cue |
| `end_workout_summary` | 总用时、距离、档案关心的各指标全程平均值及口语读法、能量、全部分段、最快 / 最慢分段、各类提醒次数 |
| `start_workout(activity)` | 运动前用户说"开始吧"时，经 RPC `coach.start` 让手机在手表上开始（7.6）；已有运动在进行、运动类型不认识或手机没回应时返回 `ok: false` |
| `pause_workout` / `resume_workout` / `end_workout` | 经 RPC `coach.control` 让手机暂停、继续、结束手表上的运动（7.6）；没有运动在进行或手机没回应时 `ok: false`。结束不能撤回，提示词要求用户明确说结束才调用 |
| `remember_request(text, every_minutes, lasting)` / `forget_request(request_id)` | 记下 / 取消用户交代的事（4.2.2） |
| `note_feedback(text)` | 把用户口述的产品意见追加到 `COACHW_TRANSCRIPT_DIR/feedback/<日期>.jsonl`（11） |
| `adjust_target_pace(pace_min, pace_sec, goal_km?)`（跑步档案） | 设置或取消目标配速（2'30"–15'00"），可同时设置目标距离（0–100 公里） |

档案工具在收到第一帧、知道运动类型后才注册到会话（`Agent.update_tools`），同时把档案的提示词片段追加到系统提示词（`update_instructions`）。

### 4.8 实现（M3，`server/src/coachw/coach/`）

```text
coach.metrics ─▶ CoachBrain.on_frame ─▶ MetricsState
                                    （按 activity 选档案，换运动类型时重建状态）
CoachLoop（每秒一次）─▶ CoachBrain.tick ─▶ EventEngine + Director ─▶ CueQueue
                     │                                              │ Delivery
                     ├─▶ session.interrupt()（紧急且教练在说话）       │
                     ├─▶ session.generate_reply(user_input=…)  ◀───┘
                     ├─▶ coach.cue（有震动的 cue）
                     └─▶ 每 45 秒 Agent.inject_status（空闲时）
```

- **`MetricsState`**（`metrics_state.py`）：时间轴用手表的 `elapsed_s`，所以手机后台恢复时批量补发的帧也落在正确位置；新鲜度用服务端收帧时间，超过 10 秒判为过期。只有 `state == running` 的帧进入窗口、分段和基线。提供任意长度的滑动窗口（均值 / 最值，至少 3 个样本、覆盖窗口 60% 才算数，例如 10 / 30 / 60 / 120 秒）、"连续满足条件多久"（缺测的样本打断连续）、按档案分段长度切分（跨分段点时线性插值）、基线（档案定义的时间段，跑步为第 5–15 分钟，用来做前后半程对比）、全程均值。只保留最近 5 分钟的样本，坐标不进入任何聚合。
- **`EventEngine`**（`events.py`）：通用规则类型 `Sustained`（连续高于 / 低于阈值多久）、`WindowVsBaseline`（窗口均值相对基线变化）、`WindowVsTarget`（窗口均值偏离目标，可先换算成配速等单位）、`SplitTrend`（连续几个分段单向变化）。阈值可以是常数，也可以是会话目标的名字，**目标或传感器缺失时规则不触发**；数据过期或 workout 暂停时全部规则静默；规则可设起始时间（例如热身期间不提配速）。
- **`Director`**（`director.py`）：阶段按档案定义（按用时或按目标距离比例进入）；节点：开始、阶段切换、每个分段、半程、最后一个分段、完成目标、结束，每个只触发一次；手表数据中断 30 秒提示一次（只看进行中的运动：暂停时手表不发心跳，安静是因为暂停）；没有节点时不找话题（COCH-28 删掉了按间隔的陪伴 cue）。没有距离分段的档案可设时间节点（每 N 分钟，M4 兜底档案为 10 分钟），会话中途加入时不补报已过去的节点。开始节点的话术由档案的 `start_hint` 给出。结束节点即跑后一句话总结（M4）：用时、距离、档案前两个指标的全程均值（如平均心率、平均配速 / 时速）、能量、最快分段，加档案的 `end_hint`（"用一句话总结，提醒放松拉伸，再问用户这次感觉怎么样"），数据与 `end_workout_summary` 同源，不需要模型再调工具。总结之后教练进入运动后复盘：聊用户的感受，给下一次训练一条具体建议，不把数据逐项念一遍（COCH-19）。
- **`CueQueue`**（`cue_queue.py`）：4.5 的全部规则。同一冷却键已在队列里时不重复入队，更紧急的替换掉不那么紧急的；不那么紧急的 cue 的冷却挡不住更紧急的（心率"偏高"刚播过，"过高"照样能播），反之更紧急的播过后同键的次级提醒在其冷却期内不再出现。密度：非紧急 cue 每滚动一分钟不超过档案上限，两条之间至少间隔档案的 `min_gap_s`；紧急 cue 不受密度和静音限制。用户说话（`user_state == speaking`）或教练说话 / 思考（`agent_state` 为 `speaking` / `thinking`）时只放行紧急 cue，教练在说话时紧急 cue 先 `interrupt()` 再说。开启静音时清掉队列里的非紧急 cue。
- **`CoachBrain`**（`brain.py`）：一个会话一个，按 `athlete_id` 区分，全部是内存态。语音会话可以跨好几场运动：上一场结束后（或结束帧丢了、运动时间倒退超过 5 秒）来的下一场运动重新载入档案、从零开始教练状态。把 cue 转成给模型的指令（"【教练提示】事实 + 语气要求 + 只用这里的数字"），有震动的紧急 / 纠正 / 节点 cue 同时生成 `coach.cue`（陪伴 cue 不震动）。也负责回答工具。
- **Agent 接入**（`agent/loop.py`、`agent/coach.py`、`agent/worker.py`）：Agent 一进房间就注册数据回调（`AthleteInbox`），在知道运动者身份前先暂存数据包，避免手机在 Agent 加入瞬间发的 `coach.resume` 丢失；开场白最多等 2 秒的 `coach.resume`，收到则改为"语音刚连上、运动没中断（用时、距离）"的一句话，否则是首次问候。开场白先发、`CoachLoop` 后启动：开场白是 `instructions=` 回复，Qwen 只在会话里还没有用户消息时照做，而 cue 是用户消息（14.1）。`CoachLoop` 每秒调用一次 `tick`；状态摘要每 45 秒替换一次（`update_chat_ctx`，删掉上一条再加新的，对话里始终只有一条摘要），定时替换只在双方都没说话时写；用户开口时另外立即替换一次（4.2）入。日志只记 cue 的 id、类型、优先级，不记事实文本（含指标值）。
- 运动者的最大心率还没有从手机传上来（3.1），跑步档案暂时按 190 计算心率上限（90% → 171）和安全上限（97% → 184）；`Athlete.max_hr_bpm` 已留好接缝。

## 5. 运动档案（Activity Profile）

### 5.1 结构

每个档案是一份声明式配置加少量代码，放在 `server/src/coachw/profiles/`：

- `activity_types`：对应的 `HKWorkoutActivityType`（如 `running`）。
- `mode`：教练 / 陪伴 / 引导。
- `metrics`：关心哪些指标、怎么读（跑步说"配速 5 分 30"）。
- `phases`、`milestones`：Director 用。
- `rules`：EventEngine 用。
- `cadence`：每分钟最多几次、两条最小间隔。
- `tools`：额外工具。
- `prompt`：档案专属的系统提示片段。

**通用内核里不出现运动类型的分支判断**，差异全部在档案里。

### 5.2 首批档案

| 档案 | 优先级 | 指标 | 说明 |
|---|---|---|---|
| 跑步（室外 / 跑步机） | P0 | 心率、配速、距离、步频、功率、步幅、触地时间、垂直振幅、GPS、海拔 | 维护者的手表是 Apple Watch Series 8（watchOS 26.6.1），支持跑步功率和跑姿指标；实际上报情况待实测（14.2） |
| 通用兜底 | P1 | 心率、时长、卡路里 | 接住没有专属档案的运动名（含旧版 App 的 `cycling` / `walking` / `hiking` / `other`），陪伴模式 |
| 力量 / HIIT | P2 | 心率 | 只能按组间休息和心率引导 |
| 游泳 | 不做语音 | — | 只做手表震动 |

### 5.3 实现（M3）

- 结构是 `profiles/base.py` 的 `ActivityProfile`（冻结的 dataclass）：`activity_types`、`mode`、`metrics`（字段、名称、口语读法）、`phases`、`split_m` 与分段播报文案、`rules`（4.8 的通用规则实例）、`cadence`（每分钟上限、最小间隔）、`prompt`、默认目标、`tools`、基线时间段。
- 注册表 `profiles/registry.py`：按线协议 `activity` 查档案，一个运动类型只能属于一个档案；没有专属档案的运动用兜底档案。
- 兜底档案（`fallback.py`）M3 是最小版本，M4 已补全（见下文 5.4）。
- 测试 `tests/test_profiles.py` 检查 `coach/` 里没有出现运动类型名字。

跑步档案（`running.py`）：

| 项 | 内容 |
|---|---|
| 模式 | 教练 |
| 阶段 | 热身（开始）→ 主训练（10 分钟后）→ 放松（完成目标距离 90%，需设目标）；准备 / 结束由内核给出 |
| 分段 | 每公里，播报用时、平均心率、平均步频 |
| 心率过高（紧急） | 连续 15 秒高于安全上限；冷却 90 秒；震动 `failure` |
| 心率偏高（纠正） | 连续 30 秒高于目标上限；冷却 180 秒；与上一条共用冷却键；震动 `direction_down` |
| 配速偏慢 / 偏快（纠正） | 设了目标配速、热身后，最近 60 秒平均配速偏离目标超过 15 秒/公里；冷却 180 秒；震动 `direction_up` / `direction_down` |
| 持续掉速（纠正） | 连续 2 个公里每公里都比上一公里慢 10 秒以上；每个新分段最多一次 |
| 步频下降（纠正） | 最近 60 秒平均步频比基线（第 5–15 分钟）低 5% 以上；冷却 5 分钟 |
| 触地时间上升（纠正） | 最近 120 秒平均触地时间比基线高 8% 以上（即后半程跑姿走样）；冷却 10 分钟 |
| 密度 | 不按间隔闲聊（COCH-28），每分钟最多 3 条，两条至少间隔 10 秒 |
| 工具 | `adjust_target_pace` |

阈值是按常识定的初值，要在真实跑步里调（14.2）。

### 5.4 实现（M4）

`ActivityProfile` 新增字段（都有默认值，跑步档案不变）：`start_hint` / `end_hint`（开始节点、结束总结的话术）、`speed_as_pace`（速度读作配速还是时速，决定 `get_metrics` 给 `pace_per_km` 还是 `speed_kmh`）、`time_mark_s` / `time_mark_facts`（没有距离分段时的时间节点）。注册表：`running` → 跑步，其余 → 兜底（COCH-25 起没有骑行档案）。内核仍不出现运动类型（`tests/test_profiles.py` 检查）。

COCH-24（2026-12-30）删掉了散步 / 徒步档案（`walking.py`）和 iOS 的"其他"：App 只能选跑步和骑行，`start_workout` 只接受这两种，说"散步""爬山"也不再自动开始。旧版 App 或手机本地旧记录里的 `walking` / `hiking` / `other` 不会报错：服务端交给兜底档案，手机的 `WorkoutActivity(wireName:)` 按跑步读（配速、步频），记录列表仍显示原来的名称（步行 / 徒步 / 其他）。

COCH-25（2026-12-31）删掉了骑行档案（`cycling.py`）：App 和手表只剩「跑步」，`start_workout` 只接受 `running`，HealthKit 不再申请骑行的距离、速度、功率、踏频读取权限。用户说"骑车""出发，骑起来"不会开始跑步（`voice_start.NOT_OFFERED`），教练告诉他目前只陪跑步。旧版 App 或手机本地旧记录里的 `cycling` 照样不报错：服务端交给兜底档案，手机按跑步读，记录列表仍显示"骑行"，`get_history` 对旧的骑行记录仍不算配速。内核里按时速读速度的能力（`speed_as_pace = False`）保留为通用字段，目前没有档案用它。

通用兜底（`fallback.py`）：陪伴模式，只用心率、时长、能量；不分距离段，每 10 分钟一个时间节点（"已经运动 20 分钟，消耗了 150 千卡"）；心率过高（紧急，15 秒）和心率偏高（纠正，60 秒，冷却 10 分钟）；提示词要求不提距离、配速。

单元测试：`tests/test_activities.py`（各档案用合成帧端到端跑 `CoachBrain`：节点、规则、缺传感器不误报、读法、结束总结、坐标不进工具结果）、`tests/test_resume.py`（会话续接，见 7.4）。

## 6. 数据通路

### 6.1 手表：唯一的运动数据源

- watchOS App 运行 `HKWorkoutSession` + `HKLiveWorkoutBuilder`，用 `HKLiveWorkoutDataSource` 按运动类型自动采集。
- workout 结束时由手表保存到 Apple 健康。
- iPhone 不另起一份 workout，不另行计算距离（避免两套数字）。iPhone 单独运动（不戴手表）作为后续选项。

### 6.2 手表 → iPhone

- 首选 **HealthKit 镜像 workout 会话**（iOS 17 / watchOS 10 起）：iPhone 用 `startWatchApp(toHandle:)` 拉起手表 App；手表 `startMirroringToCompanionDevice()`；iPhone 在 `workoutSessionMirroringStartHandler` 里接住会话；双方用 `sendToRemoteWorkoutSession(data:)` 双向传数据。镜像会话也让 iPhone App 在后台保持运行（待实测，14.2）。
- 备选：`WatchConnectivity`。
- 参考：Apple 示例 [Building a multidevice workout app](https://developer.apple.com/documentation/healthkit/building-a-multidevice-workout-app)（WWDC23 10023，MIT 许可）。M1 按它的结构重写，没有逐字复制文件。
- 实现：手表 `apple/Watch/WorkoutController.swift`（主会话、采集、发帧），iPhone `apple/iOS/MirrorReceiver.swift`（接镜像会话、解帧、统计）。读数换算成线协议单位、节流（最多 1 帧/秒，状态变化立即发）、由步数推算步频都在 `CoachKit.FrameBuilder`，命令行可测。运动进行中手表每秒发一帧心跳（没有新读数也发），保证时长持续更新；这样收不到帧就能判断为链路断开，而不是"暂时没有新数据"。首次真机运行时只靠 HealthKit 回调驱动，平均间隔为 1.82 秒，所以加了心跳。
- GPS（M4）：跑步时手表用 `CLLocationManager` 定位（`apple/Watch/LocationFeed.swift`，首次使用时请求"使用期间"定位权限，水平精度差于 50 米的点丢弃），定位点写进 `HKLiveWorkoutBuilder.seriesBuilder(for: .workoutRoute())` 返回的 `HKWorkoutRouteBuilder`，随 workout 一起保存到 Apple 健康（不单独调 `finishRoute`）；最新一个点经 `FrameBuilder` 填进指标帧的 `lat` / `lon` / `alt_m`（没有有效垂直精度时不更新海拔）。坐标不打日志。
- 步频：HealthKit 的跑步数据没有直接的步频类型，由累计步数在 15 秒窗口内推算。
- 手机端统计在 `CoachKit.FrameStats`：收到、丢失、乱序帧数，平均间隔，最近一帧的手机与手表时间差（包含时钟偏差）。界面上的"数据流"一节用来回答 14.2 的频率和后台问题。

### 6.3 线协议 v1

指标帧、提示和控制消息都用 JSON，带版本号 `v`。iPhone 收到手表的帧后补上 `phone_ts` 转发给服务端，不改字段含义。

`coach.metrics`（手表 → iPhone → 服务端）：

```json
{
  "v": 1,
  "seq": 128,
  "ts": 1763726400123,
  "activity": "running",
  "state": "running",
  "elapsed_s": 642.5,
  "hr_bpm": 152,
  "distance_m": 2034.1,
  "speed_mps": 3.21,
  "cadence_spm": 172,
  "power_w": 245,
  "stride_m": 1.12,
  "gct_ms": 248,
  "vo_cm": 8.4,
  "energy_kcal": 168.2,
  "lat": 39.9042,
  "lon": 116.4074,
  "alt_m": 45.2
}
```

- 除 `v`、`seq`、`ts`、`activity`、`state`、`elapsed_s` 外都可缺省；缺省表示"这次没有"，不是 0。
- `state`：`running` / `paused` / `ended`（指 workout 状态，与运动类型无关）。
- `ts`：手表的 Unix 毫秒时间。
- 规范样例在 `protocol/fixtures/`，按消息命名（`metrics_frame_*`、`coach_cue_*`），Swift（`CoachKit`）和 Python（`coachw.protocol`）的测试都解析同一份样例。**改协议时三处同一次提交改。**

`coach.cue`（服务端 → iPhone → 手表）：

```json
{
  "v": 1,
  "id": "cue-000017",
  "ts": 1763726460000,
  "expires_at": 1763726475000,
  "priority": "emergency",
  "kind": "hr_emergency",
  "haptic": "failure",
  "text": "心率过高，放慢"
}
```

- 服务端在放行一条带震动的紧急 / 纠正 / 节点 cue 时，经 LiveKit data channel（topic `coach.cue`，可靠传输，只发给房间里的运动者）下发；陪伴 cue 不发。语音照常由模型说。
- 必填：`v`、`id`、`ts`、`expires_at`、`priority`。`ts`、`expires_at` 是服务端的 Unix 毫秒时间。`priority`：`emergency` / `correction` / `milestone` / `companion`。
- 可缺省：`kind`（事件类型，如 `hr_emergency`、`split:3`，只用于日志和展示）、`haptic`（`notification` / `direction_up` / `direction_down` / `success` / `failure` / `retry` / `start` / `stop` / `click`，对应 `WKHapticType`；不认识的值按 `notification` 处理）、`text`（手表上显示的短文案，不含指标值）。
- iPhone 收到后到期的直接丢弃，未到期的经镜像会话 `sendToRemoteWorkoutSession` 原样转给手表；手表再检查一次是否过期，然后震动并在表盘顶部显示文案，最多 4 秒且不超过 `expires_at`。iPhone → 手表这条通道传 cue 和下面的 `coach.status`，手表按字段区分（cue 必有 `id` / `priority`，status 必有 `coach_status`），都解不出的丢弃。
- 手机和手表用自己的系统时间判断过期，依赖三端时钟大致同步（NTP），偏差会直接加减在剩余时间上。

`coach.status`（iPhone → 手表，COCH-21）：教练此刻在不在，手表运动页的小圆点用（7.6）。只走镜像会话，服务端不收不发，所以只有 Swift 端解析（`CoachKit.CoachStatus`）；规范样例 `coach_status_v1_full.json`。

```json
{
  "v": 1,
  "ts": 1763726400000,
  "expires_at": 1763726490000,
  "coach_status": "online"
}
```

- 全部必填。`ts`、`expires_at` 是手机的 Unix 毫秒时间，有效期 90 秒。`coach_status`：`online`（已接通）/ `connecting`（拿 token、连房间、重连中）/ `offline`（链路断了，手机本机播报，7.4）/ `off`（没接通、已挂断或被拒）；不认识的值按 `off` 处理。
- 手机在语音状态每次变化、每次镜像会话开始时发，另外每 15 秒补发一次；手表只采纳 `ts` 更新的一条，过期后不再显示（说明手机已经好一会儿没消息了）。

`coach.resume`（iPhone → 服务端，M4）：语音会话（重新）加入一个已经在进行的运动时，手机把它从手表帧里统计的运动摘要发给新会话，让教练接着这次运动继续，而不是从头开始（7.4、8.1）。

```json
{
  "v": 1,
  "ts": 1763727660000,
  "activity": "running",
  "state": "running",
  "elapsed_s": 1260.5,
  "distance_m": 3845.2,
  "energy_kcal": 286.4,
  "km_marks_s": [318.4, 640.1, 965.8],
  "means": { "hr_bpm": 151.3, "speed_mps": 3.08, "cadence_spm": 171.2 },
  "samples": 1180
}
```

- data channel topic `coach.resume`，可靠传输。手机在连上房间时（Agent 已在）和 Agent 加入房间时各发一次，服务端只采纳第一份。
- 必填：`v`、`ts`（手机 Unix 毫秒）、`activity`、`state`、`elapsed_s`。可缺省：`distance_m`、`energy_kcal`、`km_marks_s`（第 i+1 公里完成时的运动用时，单调不减；服务端按档案分段长度取）、`means`（全程均值，键是指标帧字段名）、`samples`（均值对应的运行帧数）。空列表 / 空对象不上线。
- **不含坐标。** 只有分段时刻和均值，没有任何位置。
- 服务端（`CoachBrain.resume`）：按 `activity` 加载档案，用公里时刻重建已完成分段（分段编号接着来，当前分段从上一个分段点开始计时）、写入全程均值；Director 把开始节点、已完成的分段和时间节点标为已播。已有本会话亲眼看到的分段时不覆盖；分段内均值、跑姿基线、提醒次数和 `adjust_target_pace` 设的目标不恢复。

`coach.control`（双向：开始、暂停、结束、静音）仍然用不到：静音由用户对教练说、模型调用 `set_quiet` 完成；断网兜底在手机本地完成，不需要和服务端交换控制消息。

### 6.4 iPhone → 服务端

指标帧走 LiveKit data channel，topic 即 `coach.metrics`，可靠传输。iPhone 本地按 1 秒节流。

## 7. 语音通路

### 7.1 链路

```text
韶音耳机 ⇄ iPhone（AVAudioSession + LiveKit Swift SDK）
          ⇅ WebRTC（音频轨 + data channel）
LiveKit Server（自部署）
          ⇅
Python Agent Worker（LiveKit Agents）⇄ Qwen Realtime（DashScope WebSocket）
```

- 复用 voicelab 已跑通的链路（维护者本地仓库 `~/voicelab/voice-playground`，未公开）：`livekit-agents` 1.8.10 + `livekit-plugins-aliyun` 1.8.10，模型 `qwen-audio-3.1-realtime-flash`。
- 转向检测默认 `server_vad`。voicelab 实测：`smart_turn` 下打断要约 5 秒才生效，`server_vad` 约 0.5 秒。结束一句话的静音 `silence_duration_ms` 默认 1200 毫秒（`QWEN_VAD_SILENCE_MS`，Qwen 允许 200–6000）：2026-11-22 真实跑步（COCH-15）用 Qwen 默认值时，跑步换气的停顿把一句话切成两三段，教练在第一段后就抢话。待下次户外实测确认 1200 是否合适。
- iOS 不直连 Qwen，不持有模型 Key；token 由服务端签发，限定房间和 Agent。

### 7.2 服务端实现（M2）

- 教练 Agent：`server/src/coachw/agent/`。`worker.py` 是 `AgentServer` 入口（`python -m coachw.agent dev|start`），每个房间一个会话；`coach.py` 是系统提示词和工具；`loop.py` 是 M3 的每秒教练循环（4.8）。指标状态在 `coachw.coach.MetricsState`（M2 的 `metrics.py` 只存最新一帧，M3 并入）。
- Agent 只接受房间里那位运动者（token 的 identity）在 `coach.metrics` 上发的帧，用 `MetricsFrame` 解析；坏帧丢弃并只记错误类型。按 `(ts, seq)` 只保留更新的帧，迟到的帧不覆盖。
- `get_metrics` 返回最新一帧里有的指标、`age_s` 和换算好的 `pace_per_km`；超过 10 秒没有新帧时返回 `available: false`。坐标不给模型。缺省的指标不出现，不报 0。
- 语音模型与多厂商切换（COCH-22）：会话由 `coachw.providers.create_agent_session(name)` 创建（实时模型也保留 `get_realtime_model(name)`），默认取 `COACHW_PROVIDER`；没设时配置了 `MAGPIE_API_KEY` 用 `v2_pipeline_sol`，否则 `v2_pipeline_fast`（COCH-28，4.2.1）。插件和厂商 SDK 只在 `server/src/coachw/providers/` 里引用。当前支持七种后端：
  - `v2_pipeline_sol`「深度教练」/ `v2_pipeline_fast`「极速教练」：Route A 流水线（4.2.1），走 v2 教练内核。
  - `qwen`：Qwen Realtime（`livekit-plugins-aliyun` 1.8.10，`DASHSCOPE_API_KEY`）。
  - `openrouter`：OpenRouter 语音通道（`livekit-plugins-openai` 1.8.10 + `livekit-plugins-silero` 1.8.10，仅需一个 `OPENROUTER_API_KEY`）。OpenRouter 官方文档明确不提供 `/v1/realtime` WebSocket，因此用 OpenRouter 兼容 OpenAI 的 `/api/v1/audio/transcriptions`（STT，默认 `openai/gpt-4o-mini-transcribe`）、`/api/v1/chat/completions`（LLM，默认 `google/gemini-2.5-flash`）、`/api/v1/audio/speech`（TTS，默认 `google/gemini-2.5-flash-tts` / `Kore`，`mp3` 格式由 LiveKit 自动解码重采样）配本机 Silero VAD 组成实时语音会话。
  - `openai`：OpenAI Realtime（`livekit-plugins-openai` 1.8.10，`OPENAI_API_KEY`，支持 `OPENAI_REALTIME_BASE_URL` 接兼容中转）。
  - `gemini`：Google Gemini Live（`livekit-plugins-google` 1.8.10，`GOOGLE_API_KEY` / `GEMINI_API_KEY`，开启输入与输出转写）。
  - `xai`：xAI Grok Voice（`livekit-plugins-xai` 1.8.10，`XAI_API_KEY`）。
  - 手机端可按会话切换：`POST /v1/providers`（需邀请码）返回服务端允许（`COACHW_PROVIDERS`）的后端列表、默认后端及各后端是否可用（产品名 `label`，不返回密钥值，也不返回模型名或缺哪个环境变量，COCH-28）；`POST /v1/session` 接收 `voice_provider`（空字符串表示跟随服务端默认），服务端校验 Key 已配置后签进 `SessionMeta.voice_provider`（未配置返回 400，只说这个后端不可用），且切换后端时不复用旧后端的活跃房间。除 `qwen` 外的四个新后端尚未在真机/生产 Key 下做端到端语音实测（待验证）。
- 同一主机预热的空闲进程数 `COACHW_AGENT_IDLE_PROCESSES`（默认 2；LiveKit 生产默认 8，2 核 4G 吃不消）；进程初始化超时放宽到 30 秒（负载高时默认 10 秒不够，实测会导致派单失败）。
- 本机一条命令起全套：`./scripts/dev.sh`（LiveKit 二进制 + token API + Agent，日志在 `logs/`）。`./scripts/dev.sh --lan` 让同一 Wi‑Fi 下的手机连这台 Mac：LiveKit 监听所有网卡并以 en0 地址对外宣告（`--node-ip`），token API 监听 `0.0.0.0`，发给手机的 `server_url` 是 `ws://<局域网IP>:7880`。端到端冒烟：`server/tests/e2e/smoke_voice.py`，用 macOS `say` 提问，用合成指标帧，检查回答里的数字来自工具；`server/tests/e2e/smoke_coach.py`（M3）从运动开始发合成帧，检查开始节点和心率过高时教练主动开口、`coach.cue` 下发、教练说话时紧急 cue 打断、`get_progress` / `set_quiet` 被调用、状态摘要不引起回复。

### 7.2.1 iOS 实现（M2）

- 语音模块 `apple/iOS/Voice/`：`VoiceSession.swift` 是唯一引用 LiveKit Swift SDK（2.19.0，锁定版本）的文件；`TokenClient.swift` 调 `POST /v1/session`（带 `voice_provider`；旧版还带的 `cue_writer` 服务端 COCH-28 起忽略）和 `POST /v1/providers`（在设置页展示各后端在服务端的可用状态）。
- 身份与配置 `apple/iOS/Settings/AppSettings.swift`：`athlete_id` 首次启动生成，存钥匙串（锁屏后仍可读，`AfterFirstUnlock`）；邀请码存钥匙串；token API 地址、`voice_provider`、`cue_writer`（COCH-28 起服务端忽略，设置项待 iOS 移除）存 UserDefaults，在 App 的"设置"里选择（模型 Key 不下发也不保存在手机端）。
- 音频会话交给 LiveKit 的自动配置：开麦后是 `.playAndRecord`，选项含 `allowBluetoothHFP` 和 `allowBluetoothA2DP`（SDK 2.19.0 源码 `AudioSessionConfiguration.swift`）。Info.plist 开 `audio` 后台模式、麦克风说明、本地网络说明，ATS 只放开 `NSAllowsLocalNetworking`（开发时连局域网 http/ws）。
- 指标转发：`MirrorReceiver.onFrames` 把镜像收到的每批帧（已带 `phone_ts`）交给 `VoiceSession.send`，以可靠模式发到 data channel 的 `coach.metrics`。按到达顺序串行发送（上一批发完再发下一批），后台恢复时补发的一批帧不会乱序。语音没连上时不发、不缓存：教练只需要最新状态。
- 提示转发（M3）：`VoiceSession` 收 `coach.cue`，解出 `CoachKit.CoachCue`（LiveKit 类型不出语音模块），过期的丢弃，其余交给 `MirrorReceiver.sendToWatch` 经镜像会话转给手表（6.3）。手表 `WorkoutController.present` 震动（`WKInterfaceDevice.play`）并在运动表盘顶部显示文案。
- 连接竞态：`start()` 每次带一个代数，`stop()` 让代数加一；拿 token、连房间、开麦这几步之间发现代数变了就放弃并断开刚连上的房间，所以"连接中"点结束语音后不会再连上开麦。`RoomDelegate` 回调只处理当前房间的事件。
- 设置：邀请码和服务器地址在判断"已配置"、发请求、持久化时都去掉首尾空白和换行，设置页关闭时内存里的值也一并裁剪；服务器地址只接受 `http` / `https`（`CoachKit.ServerAddress`）。"静音"按钮只在已连接时可用。
- 开发构建（DEBUG）可在启动时用环境变量配置：`COACHW_API_BASE_URL`、`COACHW_INVITE_CODE`（写入设置并保存），`COACHW_AUTOCONNECT=1` 启动后自动连接，方便用 `xcrun devicectl device process launch --environment-variables` 免手输测试。正式构建不读这些变量。
- 界面（`apple/Shared/DesignSystem.swift`，维护者 2026-11-23 要求：尽量简洁，参照 Apple Watch「体能训练」和 Apple 原生风格）：纯黑底、系统深色配色、圆体数字，一种强调色（健身圆环绿），每类指标一种颜色（时长黄、心率粉、配速蓝、距离绿）；不用渐变、发光、品牌徽标和自绘卡片，列表和设置用原生 `List` / `Form`。未运动态（`LobbyView`）是原生分组列表：教练状态一行（圆点 + 文字；未接通时是「和教练聊聊」，接通后是静音 / 断开）、"开始"的运动列表（点一行接通教练并在手表上开始，该行显示进度，7.6）、"上次运动"一行；左上角"记录"、右上角"设置"（未配置时带橙点）。运动中（`WorkoutDashboardView`）按体能训练 App 排版：时长、心率（含区间）、配速 / 时速、距离四行大号数字，下面三列小字只列出本次运动有值的其他指标，一行灰色小字给出数据流统计（6.2），底部"结束""暂停 / 继续"两个圆形按钮（结束要确认）；语音状态在右上角，麦克风按钮轻点静音、长按可断开。记录（`RecordsView`）是原生列表（左滑删除），详情按健身 App 的"体能训练详情"排版：运动详情两列网格、每公里分段、教练对话。设置（`SettingsView`）是原生表单。watchOS（`apple/Watch/ContentView.swift`）：开始页是体能训练 App 式的运动磁贴；运动中左右分页，默认是指标页（时长、心率、配速 / 时速、距离；标题旁是教练在线 / 离线的小圆点，7.6），右滑到控制页（结束、暂停 / 继续），`coach.cue` 在顶部横幅显示。DEBUG 构建支持 `COACHW_UI_PREVIEW` 环境变量在模拟器预览各页面，正式构建不生效。
- 教练说过的话（M4）：livekit-agents 把双方的转写以文字流发到 `lk.transcription`；`VoiceSession` 注册这个 topic，发送者不是自己（用户自己的话以用户身份发出）的整段文字交给 `WorkoutRecorder` 记下。
- LiveKit 的 WebRTC 二进制包约 690 MB，从 GitHub Releases 下载，国内网络下 xcodebuild 自带的下载会超时。可先用 `curl -C -` 断点续传，再按 SwiftPM 的命名放进 `~/Library/Caches/org.swift.swiftpm/artifacts/`（见 `docs/setup.md`）。

### 7.3 音频与耳机

- `AVAudioSession` 用 `playAndRecord` + 允许蓝牙（HFP）以使用耳机麦克风。HFP 下音质降为窄带单声道，对语音足够，音乐会变差。备选：手机麦克风 + A2DP 输出（风噪大）。待户外实测（14.2）。
- 教练说话时压低音乐（`duckOthers`），说完恢复。
- iOS 开启 `audio` 后台模式；锁屏下持续运行依赖后台音频 + 镜像 workout 会话。
- 风噪与喘息可能误触发 VAD。兜底：按键说话（耳机多功能键 `MPRemoteCommandCenter`，或手表按钮）。

### 7.4 断网兜底

- 网络断开时语音会话中断，运动记录不受影响（在手表上）。
- iPhone 本地用 `AVSpeechSynthesizer` 播报紧急类和节点类 cue 的模板文本（由本地规则产生），手表震动照常。
- 网络恢复后自动重连，新会话带上当前状态摘要。

实现（M4）：

- **手机跟踪这次运动**：`CoachKit.WorkoutTracker` 吃手表发来的每一帧（只算 running 帧，时间轴用 `elapsed_s`，不保留坐标），得到公里时刻（跨公里点插值）、全程均值、最高心率、能量。`WorkoutRecorder`（`apple/iOS/Records/`）在镜像会话开始时新建一份，用于续接摘要、本地兜底和运动记录。
- **本地兜底规则**：`CoachKit.LocalCoach`，纯逻辑、命令行可测。只有紧急和节点：心率连续 15 秒高于 184（与服务端默认安全上限一致；缺测打断连续；冷却 90 秒）、每 N 公里（跑步 1 公里，与服务端档案的分段一致，表在 `WorkoutActivity.offlineCoach`）、结束。每条带 20 秒过期时间。它在联网时也跑，所以断网那一刻不会补报之前的节点；只有"想要教练但当前没连上"（`VoiceSession.needsLocalFallback`，含重连中）时才由 `LocalSpeaker` 播报并经镜像会话发给手表震动；联网时这些由服务端负责。过期的不播。
- **播报**：`LocalSpeaker` 用 `AVSpeechSynthesizer`（zh-CN）。LiveKit 还占着 `.playAndRecord` 时直接借用；否则临时切到 `.playback` + `voicePrompt` + `duckOthers`，说完交还。紧急提醒打断正在播的本地话。已建立的连接断开时先说一句"网络断了，教练暂时离线…"。
- **自动重连**：`VoiceSession` 把断开分两类（`CoachKit.ReconnectPolicy`）：服务端有意结束（房间被删——会话时长到了、被移出、身份重复）和被拒（邀请码无效、当日分钟用完、其他 4xx）不重连；其余（网络、5xx、LiveKit 自身重连失败、心跳连续不通）按 1、2、5、10、20、30 秒退避重试（之后每 30 秒），每次重新向 token API 申请 token；`NWPathMonitor` 发现网络恢复时立即重试。状态栏显示"网络断开，本机播报中，正在重连…"和自动重连次数。用户点"结束语音"停止一切重试。
- **一次运动一个房间**（COCH-15）：token API 记住每个（邀请码，`athlete_id`）当前的房间，LiveKit 发来 `room_finished` 之前再申请都签同一个房间，所以无论是 LiveKit SDK 自己重连还是应用层重连，手机都回到原来的房间、原来的教练。房间配置和 `livekit.yaml` 把 `departure_timeout` 设为 120 秒（LiveKit 默认 20 秒）：2026-11-22 户外蜂窝网络实测，手机掉线后 30–90 秒才回来，默认值下房间和教练早已关闭。分钟账本按房间计，重进同一房间不另占预留；掉线连接和重进连接在 LiveKit 里短暂并存时只算一次。复用前 token API 经 LiveKit 服务端 API 确认房间里还有教练；教练的会话一结束（用户主动挂断、模型出错），Agent 就退出房间，不留一个不会说话的教练，这样的房间不再复用，下次换新房间、新教练（带对话续接）。
- **心跳**：手机连上后每 5 秒向教练发一次 LiveKit RPC `coach.ping`（教练回 `pong`，常量在 `server/src/coachw/session.py`），5 秒内没回算一次失败，连续 3 次（约 15–20 秒）才认定链路已死，断开并重进房间，同时本机播报"教练暂时离线"。只把超时 / 断连 / 发送失败 / 目标未找到（`1501 / 1502 / 1503 / 1505 / 1401`）计为失败，忽略服务端已响应的应用错误（`1500`），诊断日志记录具体的 `RpcError` 错误码和消息；教练不认识该方法（`1400`）时手机关掉心跳。实测掉线时 LiveKit 自己 30 多秒才察觉（服务端 15:31:10 已判定断开，手机 15:31:44 才进入重连），这段时间用户说话没人听。
- **对话续接**：房间关了、只能换新教练时（掉线超过 120 秒、Agent 重启），新教练从对话全文记录里取这名运动者最近 30 分钟、最多 30 句的对话（`transcript.recent_conversation`）放进系统提示词，开场白换成"我回来了，接着刚才的话题"，不重新自我介绍。只在开着对话记录时有效。
- **状态续接**：新会话连上（或 Agent 加入）时发 `coach.resume`（6.3）。服务端接着原来的分段和节点继续，开场白换成"我在线了，继续陪你跑，目前用时…"。本机冒烟见 14.1。
- **断网时说的话与后台音频保活**（COCH-15、COCH-22）：语音会话启动且麦克风权限已授时，手机启用 LiveKit `AudioManager.shared.setRecordingAlwaysPreparedMode(true)`，让 `.playAndRecord` 音频引擎在静音预备状态下跨房间重连持续存活（会话真正结束且不再续接时才关闭），避免房间断开后 iOS 回收后台音频导致锁屏重连开麦失败（`-3001`）和 App 被后台挂起。链路一断（`onLinkLost`，没静音时），`OfflineVoiceRecorder` 不再另起会被后台拒绝的 `AVAudioRecorder`，而是等待旧房间断开完成后直接挂到 LiveKit 共享 `AudioManager` 的本地音频渲染回调（`startLocalRecording` + `add(localAudioRenderer:)`），将 PCM 帧在串行队列上转为 16 kHz 单声道 AAC 写入 Application Support/offline-voice/`<时间>.m4a`；重连开麦前移除回调但不停引擎，连上后用 `SFSpeechRecognizer`（zh-CN，设备支持时只在本机识别）转成文字，记进本机对话记录和运动记录（显示为"我"），再以 LiveKit 文本流 `lk.chat` 发给教练："（刚才断网的时候我说了：…）"。转写成功后删掉音频，失败的保留。用户主动挂断时只转写、记在本机。
- **重连时麦克风起不来**（COCH-22）：2026-11-24 跑步时 21:10 链路断开，之后 37 分钟手机反复重连又立刻离开；2026-11-26 锁屏期间心跳断开后再次出现 `-3001` 与后台挂起。现在：除上述后台音频保活与共享引擎离线录音外，房间断开与新房间连接按串行任务排队（避免旧房间 WebRTC 销毁与新房间开麦竞争）；开麦仍失败时不离开房间，只听不说，每 5 秒重试开麦，连接失败和开麦失败原因写进诊断日志。待真机验证。
- **运动结束后挂断**：见 7.6。

### 7.5 位置与周边（COCH-15）

- 教练工具 `look_around(query)`：用户问"我在哪""附近有什么""哪里有厕所 / 便利店"时调用。Agent 经 LiveKit RPC `coach.places`（请求 `{"query": "厕所"}`，常量在 `server/src/coachw/session.py`）问用户的手机，10 秒超时；结果原样给模型：`{available, here, places: [{name, category, distance_m, direction}], reason}`。
- 手机端 `PlaceFinder`（`apple/iOS/Places/`）用 Apple 地图：位置优先用手表帧里 2 分钟内的 GPS（WGS-84），否则用手机自己的定位（使用期间权限）；`CLGeocoder` 反查所在街道，`MKLocalSearch`（有关键词）或 `MKLocalPointsOfInterestRequest`（没关键词）查 1.5 公里内最近的 5 个地点，给出距离（米）和八方位。坐标不出手机给模型，只给地名、距离、方向；不打日志。
- 选 Apple 地图的理由：Apple 地图在中国大陆用的是高德的数据，不用另外申请地图 Key、不付费，也不用把坐标交给第三家；查询在手机上做。如果实测发现 POI 覆盖不够，再在服务端接高德 Web 服务 API（需要 Key，坐标要从 WGS-84 转 GCJ-02）。
- 待真机验证：锁屏跑步时手机能否完成 Apple 地图查询；国内 POI 的覆盖和准确度。

### 7.6 教练会话的生命周期（COCH-21）

维护者 2026-11-23 要求：运动前后都能和教练聊，操作简单、用户心智少。原则：**教练跟着"这次运动"走（1.2），用户只管开始和结束运动，不管理语音连接。**

| 阶段 | 怎么进入 | 教练 |
|---|---|---|
| 未接通 | 默认 | 不占语音分钟 |
| 运动前 | 首页点「和教练聊聊」 | 【运动状态】写"还没开始运动"，开场白问今天怎么练、不说数字；用户说"开始吧"，教练调用 `start_workout` 在手表上开始 |
| 运动中 | 在手机上点一种运动，或者在手表上开始 | 手机上点运动时先接通教练再唤起手表，教练的开场白正好盖住唤起手表的等待（COCH-17）；在手表上开始时，手机在镜像会话开始时（`MirrorReceiver.onSessionStarted`）自动接通。会话在运动开始 60 秒内接通时（`JOINED_AT_START_S`），服务端不采纳 `coach.resume`，照常播开始节点，而不是"我回来了，已用时 3 秒" |
| 运动后 | 运动结束 | 跑后总结、复盘（4.8） |

- **自动接通**：设置里的「运动开始时接通教练」，默认开（`AppSettings.coachJoinsWorkouts`）。关掉后只由手表记录和震动，需要时点「和教练聊聊」。没配置邀请码和服务器时不接通。
- **自动挂断**（`CoachKit.CoachPresence`，手机每 15 秒检查一次）：运动中从不挂断；运动结束后双方 2 分钟没说话（按 `lk.transcription` 的整句计）就挂断，最长 10 分钟；运动前接通、10 分钟没开始运动也没人说话就挂断。挂断后手机本机播报一句"教练先下线了"。网络重连不重置运动后的计时。
- **会话到时长上限时续上**：单次会话上限（`COACHW_SESSION_MAX_MINUTES`，默认 60 分钟）到了，Agent 删除房间，手机原先把它当成服务端有意结束、不再重连，长于一小时的运动后半程就没有教练。现在运动还在进行、这个会话已经接通超过 2 分钟（更短的说明是被移出或身份重复，不是时长上限，重连会循环）时，手机 3 秒后重新申请会话，新教练从 `coach.resume` 和对话续接接着陪（7.4）。告别语改成"换一下线路，几秒后自动回来"。当日分钟用完时 token API 返回 429，不再重试。
- **说"开始吧"就开始**：工具 `start_workout(activity)`（`activity` 只能是 `running`，`session.STARTABLE_ACTIVITIES`）。只在用户明确要开始时调用。服务端发现手表正在记录（有 10 秒内的非结束帧）时直接拒绝；否则经 LiveKit RPC `coach.start`（`{"activity": "running"}`，5 秒超时）请手机调用 `MirrorReceiver.startOnWatch`，手机不等手表响应就回 `{"ok": true, "status": "waking the watch"}`，首页对应那一行显示进度。失败时教练让用户在手表上点开始。教练只是替用户按了"开始"，开始的时机仍由用户决定。
- **不靠模型记得调用工具**：2026-11-24 生产冒烟（`smoke_start.py`）里，模型三次中两次只口头答应"好嘞，开起来"，或把"[工具调用] start_workout"当成话说出来，手表没开始；提示词加重后三次全错。所以 Agent 也看用户自己的话（`agent/voice_start.py`）：还没在运动时，用户这一句的最终转写里有"开始 / 开跑 / 出发 / 走起 / 开练"、又没有"别 / 等一下 / 还没 / 吗"这类词、也没提到不支持的运动（"骑 / 散步 / 徒步 / 爬山 / 游泳"）时，直接请手机开始。运动类型取这句话里提到的，否则取运动前聊天里最近提到的（档案的 `spoken_names`，跑步"跑"）；都没提到就不动，交给模型去问。工具和这条路径 30 秒内只请手机开始一次。改完后生产冒烟三次全部开始成功。
- **用嘴操作手表**（COCH-22）：用户说"帮我暂停"，教练回"我没法控制手表"。现在教练有 `pause_workout` / `resume_workout` / `end_workout`，经 LiveKit RPC `coach.control`（`{"action": "pause" | "resume" | "end"}`，`session.CONTROL_ACTIONS`，5 秒超时）请手机执行，和仪表盘上的按钮走同一条路（`MirrorReceiver.pause / resume / end`）。和开始一样不只靠模型：运动进行中，用户的话里有"暂停"就暂停，暂停中有"继续跑 / 恢复 / 取消暂停"就继续；带"别 / 先不 / 了吗 / 是不是 / 应该 / 能够 / 功能 / 待会"这类词的不算（用户说"教练应该能帮我暂停"是在提意见）。结束只能由模型调用，因为不能撤回。工具和这条路径 10 秒内同一个动作只执行一次。旧版 App 不认识这个 RPC，教练会得到 `ok: false` 并让用户自己按。
- **手表上的教练圆点**：手表运动页标题旁一个小圆点，绿色在线、橙色连接中或离线、灰色没接通；手机超过 90 秒没发 `coach.status`（6.3）就不显示。
- 运动前定下的目标：提示词让教练记住，开始后再调用 `adjust_target_pace` 设上（档案工具要等第一帧才注册）。模型是否照做待真机验证。
- **待真机验证**：教练在手机锁屏时调用 `start_workout`，后台的 `startWatchApp` 能否拉起手表。从手表开始、手机锁屏在口袋里时，iOS 是否允许被镜像会话在后台拉起的 App 新开麦克风、接通 LiveKit。不允许时的退路：手机发通知"点一下接通教练"。

## 8. 整体架构

```text
┌──── Apple Watch（watchOS App）────┐
│ HKWorkoutSession / LiveBuilder   │
│ 指标帧、震动、抬腕显示              │
└──────────────┬───────────────────┘
               │ 镜像 workout 会话
┌──────────────▼───────────────────┐
│ iPhone（iOS App）                 │
│ 协议转发、音频会话、LiveKit 客户端    │
│ 本地兜底播报、重连续接、运动记录       │
└──────────────┬───────────────────┘
               │ HTTPS（token）/ WebRTC
┌──────────────▼───────────────────┐
│ 服务端（一台云主机，docker compose） │
│ Caddy（TLS）· LiveKit Server        │
│ coachw api（签发 token）            │
│ coachw agent（教练大脑）             │
└──────────────┬───────────────────┘
               │
         DashScope（Qwen Realtime）
```

### 8.1 可靠性

- 运动数据以手表为准，服务端和语音的任何故障都不能丢运动记录。
- 服务端的教练状态是内存态，会话重建时由 iPhone 重新上报当前状态摘要恢复。
- 迟到的 cue 不播（过期丢弃）。

## 9. 技术选型

### 9.1 语言

| 部分 | 选型 | 理由 |
|---|---|---|
| iOS + watchOS | **Swift 6 + SwiftUI** | HealthKit workout、镜像会话、watchOS 只能用原生 |
| 共享 Swift 逻辑 | **SwiftPM 包 `CoachKit`** | 协议模型和纯逻辑，`swift test` 可在命令行测试，不依赖模拟器 |
| Xcode 工程 | **XcodeGen**（`project.yml`） | 工程文件可读、可 diff，coding agent 能改；`.xcodeproj` 不入库 |
| 服务端 | **Python 3.12 + uv** | LiveKit Agents 的 Python SDK 最成熟；直接复用 voicelab |
| token API | Python（与 agent 同一个包，FastAPI，M2 引入） | 服务端只有一种语言 |
| 部署 | docker compose + Caddy | 单机足够 |

### 9.2 工具链

- Swift：`swift test`（CoachKit）、`xcodebuild`（App，M1 起）；格式用 Xcode 自带的 `swift format`（M1 时确认版本后启用）。
- Python：`uv`、`ruff`（lint + format）、`pytest`。
- CI：GitHub Actions，`server` 在 Ubuntu 上跑，`CoachKit` 在 macOS 上跑。

### 9.3 代码结构

```text
apple/
  CoachKit/          SwiftPM 包：线协议（MetricsFrame、CoachCue、CoachResume）、FrameBuilder、FrameStats、ServerAddress、WorkoutTracker、LocalCoach、ReconnectPolicy、WorkoutRecord，iOS 和 watchOS 共用
  project.yml        XcodeGen 工程定义（Bundle ID com.earayu.coachw，手表 .watchkitapp）
  Shared/            两个 App 共用、依赖 HealthKit 的小文件（运动类型表、显示格式）
  iOS/               iPhone App
  Watch/             watchOS App
server/
  src/coachw/
    protocol.py      线协议 v1
    session.py       token API 与 Agent 之间的约定：Agent 名、SessionMeta、athlete_id 校验
    agent/           LiveKit Agent：worker（入口、会话上限）、coach（提示词、工具）、loop（每秒教练循环）
    api/             token API：app（FastAPI）、auth（Sign in with Apple、会话、注销，COCH-39）、deps（双模鉴权）、invites、quota（分钟账本）、tokens、config；running_page（11.1）、profiles（个人 / 公开主页数据，11.2）、migrate_running_page（旧 JSON 导入）
    db/              PostgreSQL 连接池与幂等迁移（migrations/*.sql，`python -m coachw.db.migrate`，11.2）
    workouts/        跑步记录：store（入库、合并、导出）、privacy（起终点裁剪 + polyline）、dashboard（统计）
    coach/           MetricsState、Director、EventEngine、CueQueue、CoachBrain（M3，4.8）
    profiles/        运动档案：base（结构）、registry、running、fallback（5.3、5.4）
    providers/       语音后端注册表；qwen.py、qwen_turns.py（从 voicelab 迁移，含插件缺陷绕行，4.7）；route_a.py 与 dashscope_asr / dashscope_tts / sentences（4.2.1）
    runner/          跑者记忆与画像卡（4.2.2）
  tests/             单元测试；tests/e2e/smoke_voice.py 是需要真 Key 的端到端冒烟，不被 pytest 收集
  Dockerfile         api 和 agent 共用的镜像
protocol/fixtures/   线协议规范样例，两端测试共用
deploy/              docker compose、Caddyfile、LiveKit 配置（生产 / 本机）、.env.example
spikes/              技术验证脚本，不属于产品代码
docs/                文档
```

### 9.4 AirBuild 等 AI App 构建平台

不用于开发。[AirBuild](https://air.build/) 是"AI 团队生成原生 iOS App + 自动处理 App Review"的平台（候补名单制）。我们的难点在 watchOS 镜像会话、实时语音和 Python 服务端，它不覆盖；开发流程已用 Multica + coding agent。上架 App Store 时可以再评估它的 App Review / TestFlight / ASO 自动化。

## 10. 部署

- 一台 Linux 云主机（2 核 4G 起），公网 IPv4，一个域名。
- 地域：中国内地服务器用域名对外提供 80/443 服务需 ICP 备案；未备案时选香港。DashScope 走北京节点。
- 形态：`deploy/docker-compose.yml`，四个服务 Caddy、LiveKit Server（v1.13.11，与本机验证用的二进制同版本）、api、agent，全部 host 网络（与 LiveKit 官方 VM 方案一致：WebRTC 要直接用主机的 UDP 端口）。api 和 agent 共用 `server/Dockerfile` 构建的镜像。操作步骤见 `deploy/README.md`。
- Caddy 给一个域名签 TLS：`/v1/*` 转 token API；`/u/*`、`/app/*`、`/web-assets/*` 是跑步主页的静态文件，打进 Caddy 镜像（11.3）；其余转 LiveKit 信令（WebSocket）。webhook 路径不对外。
- 端口，按 LiveKit 官方文档（[Ports and firewall](https://docs.livekit.io/transport/self-hosting/ports-firewall/)、[Virtual machines](https://docs.livekit.io/transport/self-hosting/vm/)，2026-11-21 核对）：

| 端口 | 用途 | 对外 |
|---|---|---|
| 80/TCP | Let's Encrypt 签发、跳转 HTTPS | 是 |
| 443/TCP | Caddy：token API、跑步主页、LiveKit 信令 | 是 |
| 7881/TCP | WebRTC over TCP（UDP 不通时） | 是 |
| 50000–60000/UDP | WebRTC 媒体（每个参与者用两个端口） | 是 |
| 7880/TCP | LiveKit API / 信令，只绑 127.0.0.1，经 Caddy 访问 | 否 |
| 8000/TCP | token API，只绑 127.0.0.1 | 否 |
| 8081/TCP | Agent 健康检查，只绑 127.0.0.1 | 否 |
| 3478/UDP、5349/TCP | 内置 TURN（UDP / TLS） | 暂不启用 |

- TURN 暂不启用：服务器有公网 IP，UDP 不通时还有 7881/TCP。官方方案里 TURN/TLS 要占 443，需要第二个域名和 Caddy 的 layer4 模块；移动网络实测（14.2）有需要再加。
- 对外通告的 IP 用 `NODE_IP` 显式配置，不用 `rtc.use_external_ip`：后者靠 Google STUN 发现公网 IP，本机（中国内地网络）实测超时，LiveKit 直接启动失败。
- 本机开发不需要 Docker：`./scripts/dev.sh` 用 LiveKit 二进制（`scripts/install-livekit.sh` 从源码编译到 `.tools/`，或已在 PATH 上的 `livekit-server`）和 `deploy/livekit.dev.yaml`。
- 密钥（LiveKit API secret、DashScope key）和邀请码只放服务器的 `deploy/.env`，不入库。
- 容器日志用 json-file 并限制为每个容器 5 × 10 MB（Docker 默认不轮转）。
- 当前生产：阿里云香港 2 核 4G（Ubuntu 24.04），2026-11-22 部署，实测见 14.1。

## 11. 隐私与密钥

- 心率、位置是健康和隐私数据。教练会话里的指标流只在服务端内存里使用，不持久化；日志里不打指标原值和坐标。例外是跑步记录（11.1、11.2）。
- 指标会随工具结果和注入的状态发给模型厂商（DashScope；深度教练另有 Magpie，4.2.1），这是实时教练的前提。坐标不发：`get_metrics`、`get_trend`、`get_history`（`coach.history` RPC，不含坐标和对话全文）都不返回 `lat` / `lon`，服务端的窗口、分段、摘要、cue 都不含坐标（有单元测试），`coach.resume` 也不带坐标。
- GPS（M4）：手表把轨迹存进 Apple 健康（随 workout），最新坐标随指标帧经 iPhone 转给服务端，只在会话内存里；手表、iPhone、服务端都不打印坐标。
- 本机运动记录（M4）：iPhone 在 Application Support 下每次运动存一个 JSON（指标摘要、每公里用时、教练说过的话和用户说过的话（服务端转写的最终句，2026-11-22 COCH-13 起），不含坐标），文件保护级别 `completeUntilFirstUserAuthentication`，只在本机，可在记录列表里左滑删除。运动中每分钟存一次进度（同一个文件覆盖），镜像会话断开 2 分钟内手表没有重新镜像就在手机上结束并保存：结束信号没传到手机时记录也不丢（2026-11-22 COCH-15，一小时跑步结束时镜像断开、记录全丢）。
- 日志只记 `athlete_id` 和房间名，不记名字、邀请码、指标值；坏帧只记错误类型。iPhone 和手表各自在 Application Support/diagnostics 下留一份诊断日志（`apple/Shared/Diagnostics.swift`，每份不超过 512 KB，保留一份旧的）：按钮点击、workout / 镜像 / 语音状态变化和耗时，不含指标值、坐标和对话文本；iPhone 可在设置里分享，也可用 `xcrun devicectl device copy from` 拉取。LiveKit Agents 在 DEBUG 级别会打印对话文本（可能含说出口的心率），所以 Agent 在本机和生产都用 INFO 级别。
- 对话全文记录（2026-11-22，维护者要求，COCH-13）：服务端 Agent 把每个会话的完整对话按 JSON Lines 写到 `COACHW_TRANSCRIPT_DIR`（生产为 docker 卷 `transcripts`，`<日期>/<房间>.jsonl`，类型 `user` 用户说的话 / `coach` 教练说的话 / `cue` 教练系统的主动提示），不设该变量则不记。iPhone 也把每句对话（不论有没有在运动）按天追加到本机 Application Support/conversations/`<日期>.jsonl`。对话文本可能含说出口的心率等数字，所以只留在主机和手机本地，不入库、不进日志；指标流本身仍不落盘。用户口述产品意见时教练调用 `note_feedback`，成功后复述要点；记录关闭时工具返回失败，教练如实说记不下来（COCH-15；COCH-28 起这条写在工具说明里，不在系统提示词里）。
- 用户交代的事和产品意见（2026-11-24，COCH-22）：开着对话记录时，教练把用户交代的要求存到 `COACHW_TRANSCRIPT_DIR/memory/<athlete_id>.json`（4.2.2），把口述的产品意见存到 `feedback/<日期>.jsonl`（时间、`athlete_id`、原话）。只有用户的话，没有指标值；和对话记录一样只留在主机上。
- 跑者记忆（COCH-28，4.2.2）：`coach_memories` 存跑者说过的伤病、目标、偏好和备注（只有文字，没有指标值），按用户隔离，随用户删除；【跑者画像】只在会话开始时读一次，日志只记条数。
- 客户端不持有模型 Key：模型、ASR、TTS 的密钥都只在服务端环境变量里（COCH-28 起 `/v1/providers` 也不再返回缺哪个环境变量）。LiveKit token 短期有效、限定房间。
- 仓库公开：不提交任何凭据、`.env`、个人数据、真实运动记录。测试样例使用合成数据。
- running_page 同步（COCH-23，11.1）与跑步主页（COCH-25，11.2）：上传的跑步记录（含原始路线）存在服务器的 PostgreSQL 里；原始路线只用于 token 保护的 running_page 导出和重算裁剪，任何展示接口只给裁剪后的 polyline。

### 11.1 running_page 同步（2026-12-30，维护者要求，COCH-23）

替代付费的 Health Auto Export：把 Apple 健康里**全部跑步**（coach-w 记录的和手表自带「体能训练」记录的）发布到维护者的公开 running_page 主页（`earayu/running_page`）。这是第 11 节"健康数据不持久化"的一个例外，由维护者在 COCH-23 提出。

- **链路**：iPhone 读 HealthKit → `POST /v1/running-page/workouts`（邀请码 + `athlete_id`）→ 服务端按（运动者，workout id）存进 PostgreSQL（11.2；COCH-23 时是 `RUNNING_PAGE_DATA_DIR` 里每次跑步一个 JSON，COCH-25 用 `migrate_running_page` 一次导入）→ 服务端用 `workflow_dispatch` 触发 running_page 的 `run_data_sync.yml` → workflow 用只读 token `GET /v1/running-page/workouts` 拉取 → running_page 的 `health_auto_export_sync.py` 导入，`IGNORE_START_END_RANGE: 200` 裁掉每条路线起终点 200 米后再写进公开仓库。原始路线只在服务器上，不进任何公开仓库。
- **格式**：Health Auto Export Workouts JSON v2（`{"data": {"workouts": [...]}}`），字段 `id`（`HKWorkout.uuid`）、`name`（`Outdoor Run` / `Indoor Run`，看 `HKMetadataKeyIndoorWorkout`）、`start` / `end`（`yyyy-MM-dd HH:mm:ss Z`，跑步所在时区 `HKMetadataKeyTimeZone`，没有就用手机时区，`en_US_POSIX`）、`duration`（秒）、`distance`（米）、`isIndoor`，可选 `avgHeartRate`（bpm）、`elevationUp`（`HKMetadataKeyElevationAscended`，米）、`route`（`HKWorkoutRouteQuery` 的经纬度，室内跑不带）。样例 `protocol/running_page/workouts_hae_v2.json`（不是 LiveKit 线协议，所以不放 `protocol/fixtures/`），两端测试共用。转换在 `CoachKit/RunningPage.swift`（不依赖 HealthKit）。
- **手机端**（`apple/iOS/RunningPage/RunningPageSync.swift`）：设置里「running_page 同步」默认关。打开时申请 HealthKit 读取权限，对 workout 和 workout route 两种类型注册 `HKObserverQuery` + `enableBackgroundDelivery(.immediate)`（entitlement `com.apple.developer.healthkit.background-delivery`），App 启动（包括被 HealthKit 后台拉起）时重新注册。每次同步：`HKAnchoredObjectQuery` 从保存的锚点取新增跑步（首次只看打开前 24 小时，更早的交给「同步全部历史跑步」），再重读最近 48 小时的跑步以补上晚到的路线；本机账本记着每个 id 已上传版本的指纹，只传服务端还没有的；按每批 25 条、从旧到新上传，只有最后一批带 `trigger_sync: true`；网络错误和 5xx 重试 3 次。处理完才回调 observer 的 `completionHandler`。手机锁屏（受保护数据不可读）时跳过，解锁或回到前台时补同步。账本、锚点存在 Application Support/running_page，只有 id 和指纹，不含坐标。
- **服务端**（`server/src/coachw/api/running_page.py`）：不设 `COACHW_DATABASE_URL` 时两个接口都是 404（COCH-23 时看 `RUNNING_PAGE_DATA_DIR`）。写入：COCH-45 起任何合法用户（Bearer 账号、有效邀请码 + 绑定在它上的 `athlete_id`）都能把跑步存进**自己**的记录（按鉴权得到的运动者归属，`WrongInvite` 防跨户 403、`AccountGone` 防注销后复活 401），一律 200；`RUNNING_PAGE_ALLOWED_ATHLETE_IDS` 只决定发布：白名单里运动者的新增 / 变化才触发 GitHub workflow，其他人的上传既不触发、也不留下待触发的变化，响应 `sync_requested` / `sync_triggered`（同值，后者是 COCH-45 的新名）为 false；导出只给白名单里的运动者（空 = 谁都不发布），其他人的原始路线不会离开服务器。（COCH-23 到 COCH-44：不在白名单的写入 403，新注册的 Apple 账号和邀请码朋友都同步不了，COCH-41 暴露。）逐条校验（必填字段、时间格式、时长 > 0、距离 > 0.1 米、经纬度范围、单次最多 50 条、每条路线最多 10 万点），校验错误不回显输入。按（运动者，id）合并：后来的上传缺少可选字段时保留已存的值（与 running_page 合并导出的规则一致），一个请求一个事务。读取只返回 `RUNNING_PAGE_ALLOWED_ATHLETE_IDS` 里运动者的跑步（含原始路线，格式和 COCH-23 完全相同），要求 `Authorization: Bearer <RUNNING_PAGE_READ_TOKEN>`（`hmac.compare_digest`），不设 token 时 404；支持 `?since=<带时区的 ISO 8601>`。GitHub 触发：有新增或变化且请求带 `trigger_sync` 时触发，同一分钟内（`RUNNING_PAGE_DISPATCH_INTERVAL_S`）的请求合并成一次；GitHub 失败只记日志、不影响上传成功，变化留到下次上传再触发。日志只记 `athlete_id` 和条数，不记坐标、邀请码、token。
- **待验证**（14.2）：真机上后台推送的实际延迟；锁屏时 observer 回调读不到数据后，解锁补同步是否可靠；长时间历史导入在后台被系统挂起后能否从账本续上；workflow 实跑把服务端数据导入 running_page。

### 11.2 跑步记录库与主页数据接口（2026-12-31，维护者要求，COCH-25）

coach-w 往"普通跑者的跑步数据 + 分享主页 + 语音教练"演进的底座。这里只有数据和接口；Web 主页（P1.2）、Sign in with Apple（P2.1）不在这一步。

- **存储**：一个 `postgres:16-alpine` 容器（`deploy/docker-compose.yml`，卷 `postgres_data`，只听 127.0.0.1，内存上限 384 MB，`pg_isready` 健康检查），用 `pg_dump` 备份（`deploy/README.md`）。服务端用 psycopg 3 + 小连接池（`coachw/db/database.py`），不用 ORM。`COACHW_DATABASE_URL` 不设时，跑步、个人资料和主页接口都是 404。
- **迁移**：`server/src/coachw/db/migrations/NNNN_*.sql` 按编号执行，在 advisory lock 下记进 `schema_migrations`；每条语句都是 `IF NOT EXISTS`，重复执行安全。API 每次启动自动迁移；也可手动 `python -m coachw.db.migrate`。
- **表**：`users`（`id` UUID、`athlete_id` 唯一——承接现在 App 的运动者 ID、私有的 `invite_name`——第一次写入这个运动者时所用邀请码的名字（见"个人接口"）、`apple_sub` 唯一可空——留给 Sign in with Apple、`handle` 唯一可空且 `^[a-z0-9][a-z0-9_-]{1,29}$`、`display_name` ≤ 40 字、`is_public` 默认 false、`privacy_trim_m` 默认 200 且 0–1000、`created_at` / `updated_at`）；`workouts`（`id` UUID、`user_id`、`external_id` 即 HealthKit uuid，`UNIQUE(user_id, external_id)`；`start_time` / `end_time`、`tz_offset`（如 `+08:00`）、`local_date`（跑步所在时区的日期）；`distance_m`、`duration_s`、`avg_speed_mps`、`avg_heart_rate`、`elevation_gain_m`、`is_indoor`；`summary_polyline`；私有的 `raw_route_json`（原始路线）和 `source_json`（上传的 HAE 记录去掉路线，保证 running_page 导出与合并规则和 COCH-23 一致）。删掉用户时级联删掉他的跑步。
- **路线隐私**（`coachw/workouts/privacy.py`）：写入时就按用户的 `privacy_trim_m` 算 `summary_polyline`：去掉沿路线的前后 `privacy_trim_m` 米，并去掉离起点或终点直线距离不到 `privacy_trim_m` 的所有点（绕回家门口的环线中途也不露）。只删点不够（COCH-26 审查）：8 字形路线穿过家门口、或 GPS 稀疏在家两侧各打一个点时，两边留下的点直接相连会画一条横穿家门口的线。所以相邻两点的连线离起点或终点不到 `privacy_trim_m` 时就在这里断开，只画最长的一段；Douglas-Peucker（5 米）简化时，会离起点或终点不到 `privacy_trim_m` 的捷径也不取（继续细分），保证画出的每条线段都在隐私半径外（测试按解码后的线段到点距离 ≥ `privacy_trim_m` − 1.5 米断言，1.5 米是 polyline 5 位小数的舍入）。结果编码成 Google polyline（精度 5），`summary_polyline` 仍是一列；剩不到两个点就是空。为避免恶意的 10 万点折线拖慢请求，先抽稀到最多 2000 点再切段和简化。用户改 `privacy_trim_m` 时在同一个事务里重算他所有跑步的折线。展示接口只读显示列，从不读 `raw_route_json`。
- **写入**：`POST /v1/running-page/workouts` 请求和响应格式不变（现有 iPhone build 不用改；COCH-45 只多了 `sync_triggered`），按 `athlete_id` 自动建用户并绑定当前邀请码的名字；之后别的邀请码再写这个 `athlete_id` 一律 403。COCH-45（维护者要求，开放注册）起所有合法用户都能写自己的记录；`RUNNING_PAGE_ALLOWED_ATHLETE_IDS` 只管发布到 running_page（11.1）。多用户端到端测试在 `tests/test_multitenant.py`。
- **旧数据**：`python -m coachw.api.migrate_running_page`（默认读 `RUNNING_PAGE_DATA_DIR`，运动者取 `RUNNING_PAGE_ALLOWED_ATHLETE_IDS` 里唯一的那个，或 `--athlete-id`；邀请名取 `COACHW_INVITES` 里唯一的名字，或 `--invite-name`，导入时把运动者绑定到这个名字，已有但还没绑定的行也补上）把 COCH-23 的 JSON 文件按上传同样的校验和合并规则导入；重复执行全部 `unchanged`，导出和原文件逐字段一致（有测试），文件不动；`--dry-run` 只校验。只输出条数。
- **个人接口**：`GET` / `PATCH /v1/me/profile`、`GET /v1/me/dashboard?year=all|YYYY`。现在用请求头 `X-Invite-Code` + `X-Athlete-Id` 认人（`profiles.authenticate`，以后在这里接 Bearer JWT；现在带 Bearer 一律 401）。`athlete_id` 绑定在第一次写入它的邀请码名字上（`users.invite_name`）：之后不管读还是写，邀请码的名字和它不一致（包括还没绑定的行）一律 403，防止拿自己的邀请码加别人的运动者 ID 读改别人的主页；邀请名不进日志、不进任何响应。两个 GET 只查不写：还没有记录的运动者返回默认的私密空资料 / 空 dashboard，不建行，第一次 PATCH 或上传才建。`PATCH` 只改传了的字段（`handle`、`display_name`、`is_public`、`privacy_trim_m`），`handle` 先去空格转小写再校验，保留名（`me`、`u`、`api`、`admin` 等）不能用，重名 409，未知字段 422。
- **公开接口**：`GET /v1/u/{handle}/dashboard?year=all|YYYY` 不需登录；只有用户存在且 `is_public = true` 才返回，不存在、未公开、handle 不合法一律同样的 404。返回结构和个人 dashboard 完全相同。
- **dashboard 结构**：`profile`（`handle`、`display_name`）、`year`、`years`（有跑步的年份，倒序）、`summary`（次数、活跃天数、总距离（米 / 公里）、总时长、平均配速、按时长加权的平均心率、总爬升、最长一次、跑量最多的月份）、`heatmap`（每天的公里数和次数）、`monthly`（每月公里数、次数、平均配速）、`runs`（倒序：`id`、`local_date`、`start_local`、`distance_m`、`duration_s`、`avg_pace_s_per_km`、`avg_heart_rate`、`elevation_gain_m`、`is_indoor`、裁剪后的 `summary_polyline`）。不含 `athlete_id`、`apple_sub`、隐私设置、HealthKit id、原始坐标（有测试）。
- **测试**：`tests/test_db.py`（表结构、约束、迁移幂等）、`tests/test_privacy.py`（裁剪、环线、8 字路线穿过起点、稀疏点跨家两侧、简化不切进隐私圈、随机路线的线段距离、polyline、抽稀上限）、`tests/test_dashboard.py`（统计、按年、权限边界、跨邀请码 403、GET 不建行、handle、重算裁剪）、`tests/test_running_page.py`（上传 / 导出兼容、多租户）、`tests/test_migrate_running_page.py`（112 条导入、无损、幂等）。需要 `COACHW_TEST_DATABASE_URL`（CI 用 `postgres:16-alpine` 服务）；本机没设时这些测试跳过，CI 里没设则失败。
- **待验证**（14.2）：香港机上 112 条真实记录的导入与导出比对；`postgres` 容器在 2 核 4G 上和 LiveKit、Agent 一起时的内存。

### 11.3 跑步主页与分享海报（2027-01-01，维护者要求，COCH-27）

普通跑者从 Apple 健康同步跑步后，立刻有一个好看的跑步主页，并能一键生成分享长图。代码在 `web/`。

- **两个页面**：公开主页 `/u/{handle}`（免登录，调 `GET /v1/u/{handle}/dashboard`；404、不合法的 handle 都显示同一句"该跑步主页未公开或不存在"，不合法的 handle 连请求都不发）；App 内嵌页 `/app/dashboard`（P1.3 的 iOS WebView 加载，调 `GET /v1/me/dashboard`）。两页共用同一套组件，年份用 `?year=YYYY`（只在公开页写回地址栏）。
- **凭证不进 query string**（防日志、Referer）：App 在页面加载前注入 `window.__COACHW_AUTH__ = { inviteCode, athleteId }`（之后注入时再派发 `coachw:auth` 事件），或用 URL 片段 `#invite=…&athlete=…`（片段不发给服务器，读完立刻 `history.replaceState` 清掉）；读到后存进 `sessionStorage`，同一 WebView 刷新还能用。请求只用 `X-Invite-Code` / `X-Athlete-Id` 头，`credentials: omit`，页面 `<meta name="referrer" content="no-referrer">`。没有凭证时显示"请在 Coach W App 内打开"，不报错。
- **Bearer 鉴权**（2027-01-01，COCH-42，与 iOS P2.1b 对齐）：`window.__COACHW_AUTH__` 也可以是 `{ accessToken, athleteId? }`（Sign in with Apple 的 access token），这时请求只带 `Authorization: Bearer <accessToken>`，不再带邀请码头；旧的 `{ inviteCode, athleteId }` 照旧。App 在后台静默刷新 token 后调用 `window.__COACHW_SET_AUTH__(next)`（页面加载前就装好；传 `null` 表示退出），之后的请求立刻用新 token，同一个人不重载、不重挂页面；传入无效值返回 `false` 并保留当前凭证。access token 只在内存和 `sessionStorage` 里：不从 URL 片段读取（片段里出现 `token` / `access_token` / `accessToken` 会被清掉并忽略），不进 `localStorage`，不打日志。本机缓存按"是谁"隔离（`auth.identityOf`）：登录账号用 token 里的 `sub`（不验签，只作缓存键）即 `u:<user_id>`，否则用 `athlete_id`（与旧缓存键相同）；换了人清掉之前那人的副本，退出清掉全部副本。
- **隐私政策页 `/privacy`**（2027-01-01，COCH-42，App Store 审核需要）：静态中英双语页面（按浏览器语言默认，可切换，`?lang=en|zh` 指定），不调任何接口；说明 HealthKit 只读跑步数据同步、主页默认不公开、展示路线隐去起终点 200 米、语音实时识别不存录音、对话文字记录的用途、日志不含心率 / 坐标 / 对话、App 内一键永久注销（`DELETE /v1/me`）。COCH-53 补齐 App Store Guideline 5.1.2(i)：AI 语音陪跑是可选功能，用户主动开启并明确同意后才把语音、对话文字和训练摘要（配速、心率、距离等）发给第三方云端语音识别 / 语音合成 / 大语言模型服务商，仅用于实时生成回答，不出售、不用于广告或跨应用追踪、不用于第三方训练模型；首次使用前 App 内弹窗征得同意（COCH-54），可随时在设置里撤回，撤回后其余功能照常免费。页面只写服务商类别，不写模型或厂商名（有测试）。Caddy 只接精确的 `/privacy`（`/privacy/x` 仍到 LiveKit）。注销会删对话记录这一句靠 api 服务和 agent 共用 `transcripts` 卷（见 3.1 注销）。
- **只做跑步、手机优先**：390×844 竖屏是第一目标（无横向滚动，按钮 ≥ 36 px），桌面 1280×800 自适应。不做 GitHub / 博客链接、配置文案、宽表格。模块：年份切换 + 总距离与 6 个指标卡（次数、活跃天数、平均配速 `M'SS"`、平均心率、最长单次、最热月份）；轨迹地图；打卡热力图（周一开头，手机上横向滑动、默认滚到最近一周，点格子看当天公里数和次数）；月度跑量柱状图；路线海报墙（每次室外跑一张发光路线卡，点开生成单次海报）；跑步卡片列表（全部 / 室外 / 室内筛选，点一下在地图上高亮并显示单次指标）。
- **地图不用底图**：解码服务端已裁剪的 `summary_polyline`（Google polyline 精度 5），Web 墨卡托投影后画在自绘的暗色网格画布上（叠加发光，选中的路线橙色高亮并标起终点）。不依赖任何地图服务和 API Key，中国内地和海外打开一样快，不会有加载失败的灰色瓦片；没有底图也就没有 WGS-84 → GCJ-02 偏移问题。路线按地点分组（中心相距 40 公里内算一组），默认显示跑得最多的一组，出差的路线在"区域 2"里，不会把常跑的城市缩成一个点。单指横向拖动平移（竖向留给页面滚动），双指缩放，鼠标拖动和滚轮，另有放大 / 缩小 / 全部按钮。室内跑和裁剪后没有路线的跑步不画，地图上写明。
- **分享海报**：浏览器里用 Canvas 画 360×640 的版面，按 3 倍输出 1080×1920 PNG（测试也覆盖 2 倍）。两种：年度 / 总计（主要区域的全部路线、总公里数、6 个指标、年度热力图或最近 24 个月柱状图、`Coach W` 落款，公开页带主页地址）和单次（发光路线、距离、配速、时长、心率、爬升；室内跑画一条脉搏线）。只用解码后的折线和数字，不加载任何图片或字体，画布不会被跨域污染，`toBlob` 一定可用；只画服务端已裁剪的折线，不含 `athlete_id`，文件名只有日期或年份。弹窗预览后"保存 / 分享图片"：支持 `navigator.share({ files })` 时调起系统分享，否则下载，并提示长按图片保存。公开页有"复制主页链接"。
- **托管**：Vite 构建成静态文件（`base` 为 `/web-assets/`），`web/Dockerfile` 两阶段把它打进 `caddy:2.11.9` 镜像的 `/srv/web`，compose 的 caddy 服务改为构建这个镜像。服务器上不跑 Node，内存增量只是 Caddy 读几个小文件。Caddy 只新接三个前缀：`/u/*`、`/app/*`（COCH-42 起还有精确的 `/privacy`）→ `index.html`（`no-cache`），`/web-assets/*` → 静态文件（带哈希的 `assets/` 缓存一年 `immutable`）；`/v1/*` 仍到 token API，`/`、`/rtc`、`/twirp` 等其余路径仍到 LiveKit，iOS 现网语音不受影响。`deploy/check-caddy.sh` 在构建好的镜像里校验 Caddyfile 并逐条请求这些路由（CI 跑）。
- **情绪价值与零点击海报**（2027-01-01，维护者要求，COCH-34）：无成本的事不让用户点。数据一到，页面在空闲时间（`requestIdleCallback`，一次只画一张 1080×1920，不挡首屏和地图）自动画好"我的跑步海报"画廊，可横向滑动：① 年度 / 总计高光，② 选中的那次（没选时是最近一次），③ 最远的一次（与 ② 相同时换成 3 公里以上配速最快的一次）。海报按内容缓存（`web/src/lib/autoPoster.ts`），切年份或点选跑步只重画变了的那张；点地图、列表或路线卡片都会把 ② 换成那次跑步。唯一的按钮是"一键分享 / 保存海报"（同上面的三级分享通道），选中跑步的详情里是"分享这次跑步的海报"，原来的生成按钮和弹窗删掉了。文案在 `web/src/lib/story.ts`，全部由真实数字算出、不编造：总里程换算成全马个数（< 42 km、42–200、200–1000、≥ 1000 km 四档，≥ 1000 km 只在年度里说"这一年"）、副标题（活跃天数）、最多 3 个高光胶囊（最长一次达到十公里 / 半马 / 全马、最热月份、晨跑 05–08 点或夜跑 20–23 点占 3 次以上跑步的 40% 以上、连续天数 ≥ 3、活跃天数）、每张海报底部一句不超过 20 字、不含英文的短句、单次海报右上角的里程碑徽章（海报上不画 emoji，CI 无 emoji 字体）；空状态是"你的第一条荧光轨迹正在路上"。
- **App 内秒开与原生手感**（2027-01-01，维护者真机 Build 16 反馈，COCH-34）：App 内嵌页把每个年份的 `/v1/me/dashboard` 存进 `localStorage`（`coachw.dash.v1.<athlete_id>.<year>`，`web/src/lib/dashCache.ts`）。打开页面或切年份时先画本地副本，同时后台请求最新数据，内容有变才重绘（stale-while-revalidate）；第一次拿到最新数据后，在空闲时间把其他年份也取好，第一次切年份也能直接出。断网或服务器出错时不打扰，继续显示本地副本；401 / 403 / 404 删掉该年份的副本并照常提示。只存本人在本机的数据：别的运动者在同一 WebView 登录时清掉之前那人的副本，超过 30 天的副本丢弃，存储满了只留最新一份。App 可以用 `WKUserScript` 注入 `window.__COACHW_BOOT_DATA__`（和 `/v1/me/dashboard?year=all` 同结构），首屏直接用它画，不等第一个请求；它只属于页面打开时登录的那个人。公开页不缓存。viewport 加 `maximum-scale=1.0, user-scalable=no`；`/app/*` 给 `<html>` 加 `in-app`：`touch-action: pan-x pan-y`（禁双指和双击缩放，保留页面滚动、海报横滑和地图自己的手势）、`user-select: none`、`-webkit-touch-callout: none`，并取消 Safari 的 `gesturestart` / `gesturechange`；海报图片保留长按保存。
- **测试**：`web/test/`（Vitest）：polyline 解码（Google 官方样例、截断、往返）、配速 / 时长格式、凭证从片段读取后清除与注入优先、API 错误映射（404 / 401 / 403 / 网络）、空数据 / 室内跑 / 404 / 无凭证页面、地点分组与点选、热力图日历、各种海报（含短句和徽章）导出有效的 1080×1920 PNG（`@napi-rs/canvas`）且文字不重叠；`story.test.ts` 覆盖文案档位与边界（0 跑、1 跑、十公里 / 半马 / 全马、112 跑样例），`autoPoster.test.ts` 覆盖画廊选卡、空闲排队、按内容缓存只重画变化的海报、失败重试。`npm run smoke`（Playwright Chromium）：按 Caddy 的路由起静态服务和假 API（`scripts/fixture.mjs` 合成 112 次跑步，路线是编的），在 390×844 和 1280×800 下走公开页、切年份、点列表和地图、不点任何按钮就等到画廊里三张有效的 1080×1920 海报（并检查页面上没有"生成"按钮、故事和高光胶囊、故事 / 海报 / 指标区域的文字互不重叠）、手机上滑动画廊、切年份后年度海报重画、点列表和路线卡片后 ② 换成那次跑步、总计海报、室内筛选、App 页（片段凭证被清掉、注入凭证、"一键分享 / 保存海报"把 PNG 交给 `coachwShare`）、无凭证、404、空数据，要求 0 console error、0 未捕获异常、0 横向溢出、没有凭证出现在 query string，海报是有效 PNG。
- **待验证**（14.2）：iOS Safari 与 WKWebView 上的 `navigator.share({ files })` 和长按保存；真实数据和生产域名上的效果。

## 12. 参考项目与许可

| 项目 | 许可 | 用法 |
|---|---|---|
| Apple 示例 multidevice workout | MIT（示例包内 LICENSE.txt，Copyright 2025 Apple Inc.） | 学结构，M1 自己重写；以后逐字复制时把版权声明写进 `NOTICE` |
| voicelab | 本人代码 | 迁移 Qwen 适配与 Agent 骨架 |
| running_page | MIT | 跑步主页（11.3）参考它的视觉（暗底、发光路线、路线卡片、打卡热力图），不复制代码；以后复制代码时保留 MIT 声明并写入 `NOTICE` |
| aarc | Apache-2.0 | 学设计；逐字移植文件时保留版权头并写入 `NOTICE` |
| pace-pilot | 未声明 | 只学思路，不复制代码 |

本仓库许可：Apache-2.0。

## 13. 里程碑

| 阶段 | 内容 | 完成标志 |
|---|---|---|
| **M0 准备** | 仓库、文档、协议 v1、CI；开发账号、服务器、域名、Key（见 `docs/setup.md`） | `docs/setup.md` 清单全部打勾 |
| **M1 数据通路** | 基于 Apple 示例的 iOS + watchOS App，镜像会话，iPhone 实时显示指标帧 | 真机跑一次 1 公里：iPhone 锁屏也持续收到 ≥1 Hz 心率和配速 |
| **M2 语音通路** | 服务端部署（LiveKit + agent + token API），iOS 接入 LiveKit，耳机对话 | 户外戴韶音边走边和教练聊天，可打断 |
| **M3 教练大脑** | MetricsState、Director、EventEngine、CueQueue、跑步档案、工具、手表震动 | 真实 5 公里：分段播报、超心率提醒、问配速答得对 |
| **M4 扩展** | 骑行（COCH-25 已删）、通用兜底档案；断网兜底；跑后总结；手表 GPS | 跑步实测一次 |

### 13.1 M0 进度

| 项 | 状态 |
|---|---|
| 仓库、许可、AGENTS.md、spec | 完成 |
| 线协议 v1 + 两端解析测试 | 完成 |
| CI | 完成 |
| 准备清单（`docs/setup.md`） | 进行中：开发者账号、Bundle ID、iPhone 和手表的开发者模式、服务器、域名、安全组、部署用 SSH 已完成；韶音耳机配对未完成 |

### 13.2 M1 进度

| 项 | 状态 |
|---|---|
| XcodeGen 工程：iOS App 内嵌 watchOS App，HealthKit 能力 | 完成。模拟器构建通过；真机签名构建通过（2026-11-21，自动签名生成了两个 App 的开发描述文件，签名后的权限包含 HealthKit） |
| 手表：主 workout 会话、镜像、采集、发帧，暂停/继续/结束，可在手表或 iPhone 上开始 | 代码完成，未上真机 |
| iPhone：接镜像会话、实时指标、数据流统计、暂停/继续/结束 | 代码完成，未上真机 |
| GPS 坐标（`lat`/`lon`/`alt_m`） | M4 代码完成（6.2），真机待测 |
| 真机安装 | 完成（2026-11-21）：iPhone 16 Pro（iOS 27.2.1）和 Apple Watch Series 8（watchOS 26.6.1）都已装上，手表 App 能启动 |
| 真机验收：1 公里，iPhone 锁屏也持续收到 ≥1 Hz 心率和配速 | 待维护者实测 |

### 13.3 M2 进度

| 项 | 状态 |
|---|---|
| 教练 Agent：Qwen 适配和 provider 注册表（从 voicelab 迁移）、AgentServer / AgentSession、订阅 `coach.metrics`、每会话最新帧、`get_metrics`、禁止估计数字的提示词、会话时长上限 | 完成。本机端到端冒烟通过（14.1） |
| Qwen 插件工具调用缺陷的绕行（4.7） | 完成，有单元测试 |
| token API：邀请码、短期 token（限定房间、dispatch Agent）、每日分钟上限（内存、预占 + webhook 结算）、日志只记 `athlete_id` | 完成。本机实测：合法码 200、非法码 401、超额 429、webhook 结算、到上限被踢出 |
| 本地一条命令起全套：`./scripts/dev.sh` | 完成 |
| 部署：docker compose（Caddy、LiveKit、api、agent）、`.env.example`、`deploy/README.md`、端口核对 | 完成。已部署到阿里云香港 2 核 4G（2026-11-22）：证书、token API、webhook 不对外、公网端到端语音冒烟（UDP 与 7881/TCP 回退）通过（14.1）；镜像构建和 compose 校验也在 CI |
| 单元测试：协议解析、邀请码、分钟账本、token 内容、API、Agent 指标与工具、provider | 完成（67 个） |
| iOS 接入 LiveKit（语音模块、发 `coach.metrics`、拿 token，见 7.2.1） | 代码完成；真机签名构建、安装到 iPhone 和手表通过（2026-11-22）。手机连本机服务、开口对话尚未实测。QA 提出的输入裁剪、连接竞态、帧顺序、静音按钮问题已在 M3 修复（7.2.1） |
| 局域网开发模式 `./scripts/dev.sh --lan` | 完成：手机经局域网拿到 token（`server_url` 为 `ws://<局域网IP>:7880`） |
| 户外耳机对话（M2 完成标志） | 待维护者户外实测（iOS 已接入） |

### 13.4 M3 进度

| 项 | 状态 |
|---|---|
| `MetricsState`：多窗口、连续时长、分段（插值）、基线、过期检测（4.8） | 完成，有单元测试 |
| `EventEngine` 与通用规则（`Sustained`、`WindowVsBaseline`、`WindowVsTarget`、`SplitTrend`），传感器 / 目标缺失不触发 | 完成，有单元测试 |
| `Director`：阶段、每公里、半程、最后一公里、完成目标、结束、数据中断（COCH-28 删掉陪伴间隔） | 完成，有单元测试 |
| `CueQueue`：优先级、冷却、过期、不插话、静音、密度 | 完成，有单元测试 |
| 运动档案框架、注册表、跑步档案 P0、最小兜底档案（5.3） | 完成，有单元测试；内核无运动类型分支由测试检查 |
| 工具：`get_metrics`、`get_progress`、`set_quiet`、`end_workout_summary`、`adjust_target_pace`（4.7） | 完成，有单元测试 |
| Agent 接入：每会话 `CoachBrain`、每秒 `CoachLoop`、`generate_reply` 表达 cue、紧急 cue 打断、45 秒状态摘要、档案提示词与工具按运动类型加载 | 完成，有单元测试（假会话）。真实模型下的表现见 14.1 / 14.2 |
| 线协议 `coach.cue` v1：spec、fixtures、`coachw.protocol`、`CoachKit` 及双端测试（6.3） | 完成 |
| `coach.cue` 闭环：服务端下发 → iPhone 收 → 镜像会话转手表 → 震动 + 表盘提示 | 代码完成；模拟器构建通过；真机震动待实测 |
| M2 iOS QA 修复（输入裁剪与 scheme 校验、连接竞态、帧串行发送、静音按钮） | 完成；`ServerAddress` 有单元测试，其余为模拟器构建通过 |
| 真实 5 公里（M3 完成标志：分段播报、超心率提醒、问配速答得对） | 待维护者实测 |

### 13.5 M4 进度

| 项 | 状态 |
|---|---|
| 散步 / 徒步档案 | COCH-24 删除（只做跑步和骑行，5.4） |
| 骑行档案（教练模式、短句、时速读法、每 5 公里、踏频 / 功率规则缺传感器自动失效，5.4） | 做过，本机冒烟问速度答"每小时 25 公里"（14.1）；COCH-25 删除（只做跑步，5.4） |
| 通用兜底档案（心率 / 时长 / 能量、每 10 分钟时间节点，5.4） | 完成，有单元测试 |
| 内核无运动类型分支 | 测试检查通过 |
| 跑后一句话总结（结束节点带全程数据，4.8） | 完成，有单元测试 |
| 线协议 `coach.resume` v1：spec、fixtures、`coachw.protocol`、`CoachKit` 及双端测试（6.3） | 完成 |
| 服务端续接：`CoachBrain.resume`、`AthleteInbox` 暂存、续接开场白、开场白先于 cue | 完成，有单元测试；本机冒烟通过（14.1） |
| 手机端跟踪 / 本地兜底规则 / 重连策略（`WorkoutTracker`、`LocalCoach`、`ReconnectPolicy`） | 完成，`swift test` 覆盖 |
| iOS 断网播报（`LocalSpeaker`）、自动重连（退避 + 网络恢复立即重试）、发 `coach.resume`（7.4） | 代码完成，模拟器构建通过；真机断网待测 |
| iOS 本机运动记录（保存、列表、详情：指标、每公里、教练说过的话），首页"刚刚完成" | 代码完成，模拟器构建通过；真机待测 |
| 手表 GPS：定位权限、`HKWorkoutRouteBuilder`、帧里的 `lat` / `lon` / `alt_m`（6.2） | 代码完成，模拟器构建通过；真机待测 |
| 跑步户外实测一次（M4 完成标志；COCH-25 起不再测骑行） | 待维护者实测，见下 |

需要维护者真机户外实测的验收项（iPhone + Apple Watch + 韶音耳机，手机连生产服务）：

1. **跑步 + 断网（5 公里，中途开飞行模式 1–2 分钟再关）**：断网后耳机里听到"网络断了…"，之后整公里由手机本地播报、手表照常震动、心率过高（可用高强度冲刺触发）本地播报；关飞行模式后几秒内自动重连，教练说"我在线了…"并带上用时和距离，分段编号接着原来的继续，不重报开始和已过的公里；结束后 App"运动记录"里有这次的指标、每公里用时和教练 / 本机说过的话；Apple 健康里这次 workout 有路线地图。

## 14. 验证记录

### 14.1 已实测

| 项 | 结论 |
|---|---|
| 镜像数据通路首次真机运行（iPhone 16 Pro iOS 27.2.1 + Watch Series 8 watchOS 26.6.1） | 通过，样本很短（2026-11-21，室内静止，未锁屏）。iPhone 收到 5 帧，丢失 0、乱序 0，平均间隔 1.82 秒，手机与手表时间差 74 ms。静止状态下配速、步频、功率、跑姿都是空值，能量为 0。锁屏和户外 1 公里尚未测试 |
| 手表配对开发（watchOS 26.6.1 + iOS 27.2.1 + Xcode 27.2） | 通过（2026-11-21）。watchOS 26 不走 Device Hub 的 "Pair Nearby Device"（那是 watchOS 27 的流程），而是经由数据线连着的 iPhone 被 Mac 发现，需要在手表上点"信任"。信任后设置里仍没有开发者模式开关，直到 Mac 向手表安装一次开发签名 App（因开发者模式未开启而失败）后开关才出现。开启后首次安装报描述文件不含该设备，需用 `-allowProvisioningDeviceRegistration` 以手表为目标构建一次，注册手表 UDID |
| LiveKit + Qwen Realtime（voicelab，浏览器端） | 通过（2026-11-09）。`server_vad` 打断约 0.5 秒；`smart_turn` 约 5 秒 |
| M2 服务端本机端到端冒烟（`server/tests/e2e/smoke_voice.py`） | 通过（2026-11-21，macOS / Darwin 25.6，LiveKit 1.13.11 二进制，`livekit-agents` / `livekit-plugins-aliyun` 1.8.10，`qwen-audio-3.1-realtime-flash`，`server_vad`）。Python 客户端经 token API 拿 token 进房间，每秒发一帧合成指标（心率 137、配速 5'32"，无功率），用 macOS `say` 提问。连续 3 轮全部通过：问心率答"一百三十七"，问配速答"每公里五分三十二秒"，每次都先调用了 `get_metrics`；问功率答"现在拿不到功率数据" |
| Qwen function calling 经 `livekit-plugins-aliyun` 1.8.10 | 可用，但需绕开插件缺陷（4.7）。修复前跑了 5 轮，心率和配速共 10 次提问只答对 2 次：工具都调用了，回答多数是重复开场白或上一句话；抓 Qwen 事件确认插件在工具返回后删掉了刚说完、尚未转写的用户语音消息 |
| `generate_reply(instructions=...)` 在 Qwen 插件下的语义（读源码 + 事件日志） | 会话里还没有用户消息时，指令作为一条合成的**用户**文字消息插入（Qwen 要求先有用户消息才能 `response.create`）；之后作为 system 消息插入。它们只在插件的上下文里，Agent 下一次 `update_chat_ctx` 时会被当作多余项从服务端删除 |
| `generate_reply` 的排队与打断（`livekit-agents` / `livekit-plugins-aliyun` 1.8.10，读源码 + 本机实测 2026-11-22） | 排队：`generate_reply` 生成一个普通优先级的 `SpeechHandle` 进入 `AgentActivity` 的语音队列，不打断正在播的话；插件再把 `response.create` 挡到 Qwen 空闲（用户没在说话、没有进行中的轮次和回复）才发出。实测开场白还在播时放行的"开始"cue 排在开场白之后播出。打断：要先 `session.interrupt()`；`allow_interruptions=False` 在服务端 VAD 下会被忽略（框架告警）。实测教练讲故事时心率过高，cue 带 `interrupt=True` 放行，故事在句中被截断，约 1 秒后开始播报心率提醒 |
| 会话中途的 system 消息对 Qwen 的效果（本机实测 2026-11-22，`qwen-audio-3.1-realtime-flash`） | 基本无效。用 `generate_reply(instructions=...)` 放行 cue 的 2 次运行里：一次"开始"cue 说对了、紧急 cue 却重复了上一条；另一次"开始"和紧急 cue 都重复了开场白（Qwen 事件日志确认 system 消息已建在会话末尾）。改为 `generate_reply(user_input=...)` 后连续 4 次运行，4 次开始节点和 6 次心率过高提醒全部说对，说出的数字只来自 cue |
| M3 端到端冒烟（`server/tests/e2e/smoke_coach.py`，本机 `dev.sh`，LiveKit 1.13.11 二进制，2026-11-22） | 通过（最后两轮全部检查通过）。合成跑步帧从 0 秒开始：开场白后约 7 秒主动播报开始节点（"加油！今天心率别超过171，先慢慢热身"），收到 `coach.cue`（`start`）；心率升到 193 后约 16 秒放行紧急 cue，收到 `coach.cue`（`hr_emergency`、`failure`、有效期 15 秒），教练说"心率193，太高了！立刻放慢，必要时停下来走一走"；空闲 50 秒期间写入状态摘要，教练没有回复；问"跑了多长时间"调用 `get_progress` 并答对约 1 分 36 秒；"安静五分钟"调用 `set_quiet`；"可以说话了，讲个马拉松故事"时再次心率过高，cue 以 `interrupt=True` 放行，故事被截断，约 1 秒后播报心率提醒。日志无循环错误 |
| M2 冒烟在 M3 代码下复跑（`smoke_voice.py`，本机，2026-11-22） | 心率答 137、配速答每公里 5 分 32 秒、功率答没有数据，数字都对；但问配速那一轮没有重新调用 `get_metrics`（沿用上一轮工具结果，见 14.2），检查项 `pace_tool_called` 未过。会话中途加入（帧的 `elapsed_s` 从 600 开始）时没有播"开始"、也没有把加入前的分段当成本次分段 |
| token API 与分钟上限（本机，经 `dev.sh`） | 通过（2026-11-21）。合法码 200、非法码 401、预占用完 429；加入 10 秒后离开，webhook 把预占结算为约 11 秒，下一次签发的上限据此计算；会话上限 60 秒时 Agent 在 60 秒说告别并删房间，客户端 67 秒被断开 |
| Caddyfile 路由（本机 Caddy 2.11.9，域名 localhost） | 通过（2026-11-21）。`/v1/session` 到 API（200 / 401），其余到 LiveKit（`/` 返回 OK，`/rtc` 无效 token 返回 401），`/livekit/webhook` 不对外（404） |
| 服务端上云部署（阿里云香港 `ecs.e-c1m2.large` 2 核 4G，Ubuntu 24.04.5，内核 6.8，Docker 29.10.0，Compose v5.8.0） | 通过（2026-11-22）。`docker compose up -d --build` 一次起来四个容器；Caddy 启动后约 8 秒拿到 Let's Encrypt 证书（颁发者 YE2，90 天）。LiveKit 以 `NODE_IP` 对外宣告，Agent 注册为 `coach-w` 并预热 2 个进程。从本机 Mac 经公网：`/` 返回 OK；`POST /v1/session` 合法码 200，`server_url` 为 `wss://<域名>`，非法码 401；`/livekit/webhook` 和 `/healthz` 返回 404；`:8081` 公网不可达。发现 Agent 健康检查默认监听所有网卡（安全组没放通，但仍改为只绑 127.0.0.1），Docker 日志默认不轮转（已加上限） |
| 公网端到端语音冒烟（`smoke_voice.py --api https://<域名> --agent-log-cmd "ssh ... docker compose logs agent"`，客户端为本机 Mac，中国内地家庭宽带） | UDP 通过，TCP 回退链路通过但一项检查未过（2026-11-22）。UDP：连续 3 轮全部通过，ICE 选中 `udp` 到服务器 50000–60000 端口；每轮心率答 137、配速答每公里 5 分 32 秒、功率答没有数据，都先调用了 `get_metrics`。7881/TCP 回退（在服务器上用 iptables 临时丢弃本机来的 UDP）：ICE 选中 `tcp` 到 7881，开场白、心率、配速、功率回答都正确，但问配速那一轮模型没有再调用 `get_metrics`，直接复用了上一轮工具结果里的数字（`pace_tool_called` 未过；看起来与传输方式无关，见 14.2） |
| M4 端到端冒烟（`server/tests/e2e/smoke_m4.py`，本机 `dev.sh`，LiveKit 1.13.11 二进制，`qwen-audio-3.1-realtime-flash`，2026-11-22） | 通过（修复下述问题后连续两轮全部检查通过；M3 的 `smoke_coach.py` 在 M4 代码下复跑也全部通过，开场白在"开始"cue 之前）。续接：Agent 加入时发 `coach.resume`（21 分钟、3.88 公里、3 个公里时刻），Agent 日志"workout resumed with 3 splits"，开场白"我在线了，继续陪你跑。目前用时 21 分，跑了 3.88 公里"，没有"开始"cue，约 40 秒后越过 4 公里收到 `coach.cue`（`split:4`），教练说"第 4 公里用时 5 分 34 秒…"，没有重报第 1–3 公里。骑行：首次开场白在先（"嘿，我是你的教练。路上骑车安全第一…"），随后"出发啦，先轻松骑，注意路况"；问"我现在骑得有多快"调用 `get_metrics`，答"现在每小时 25 公里"，没有说配速。第一轮发现开场白等 `coach.resume` 的 2 秒里"开始"cue 先放行，开场白的 `instructions=` 被 Qwen 忽略、重复了 cue；改为开场白先发、`CoachLoop` 后启动后修复 |
| COCH-14 修复后复跑冒烟（公网 `coach.apemind.ai`，`smoke_coach.py` / `smoke_m4.py` 加 `--agent-log-cmd` 经 SSH 读 Agent 日志，2026-11-22） | 各 12 项通过 11 项，未通过的两项都由测试机造成，不是代码问题：跑冒烟的 Mac 负载极高（load average 约 300），测试客户端发帧远低于每秒一帧，例如骑行会话 75 秒以上只收到 28 帧，服务端因此正确判定"手表数据中断"并提示。受影响的是 `progress_tool_called`（模型直接回答数据中断，没有调 `get_progress`）和 `answer_in_km_per_hour`（已调 `get_metrics`，但回答被数据中断提示占了）。其余项都通过：开始 / 紧急 cue 与过期时间、`set_quiet`、紧急提醒打断讲故事、不回复状态摘要、`coach.resume` 续接（"我在线啦…21分钟，3.88公里"）、第 4 公里播报且不重报、骑行档案载入、不读配速。同机先用本机 `dev.sh` 跑，客户端连本机 LiveKit 也反复 ping 超时，结论相同。负载正常时应复跑一遍 |
| 2 核 4G 下的资源占用（`docker stats --no-stream`，`COACHW_AGENT_IDLE_PROCESSES=2`） | 通过（2026-11-22）。空闲时 agent 约 490 MB、api 约 50 MB、caddy 约 35 MB、livekit 约 40 MB；一路会话进行中 agent 约 490–510 MB、CPU 10–35%，整机已用约 1.2–1.4 GB / 3.6 GB，可用约 2.2 GB。日志里没有指标值、邀请码，也没有 DEBUG 行 |
| 真机首次完整联调（iPhone 16 Pro iOS 27.2.1 + Watch Series 8，线上服务，2026-11-22，COCH-12，经 Pinky 操作手机） | 部分通过。**镜像会断开再自动接回**：在手表上开跑后 iPhone 收到 `didDisconnectFromRemoteDevice`（无错误），约 14 秒后 HealthKit 交来同一场运动的新镜像会话，帧恢复；旧版把新会话当新运动、把旧会话当活着，表现为时长卡住、暂停 / 结束没反应。**镜像会话的状态回调不可靠**：手机点暂停后手表已暂停（帧里 `state=paused`），手机却没收到 `didChangeTo`，按钮仍显示"暂停运动"。现在手机按手表帧里的 `state` 跟随，结束 5 秒无响应时在手机上收尾。**从手机启动手表**：`startWatchApp(toHandle:)` 两次报 "Unable to open URLs while locked or passcode compliance is pending"（用户称手表已解锁，原因待查）；在手表上直接开跑正常。**手机麦克风全是数字静音**：Pinky 连着手机时，LiveKit 采到的样本峰值恰为 0（内置麦克风、`.playAndRecord`、权限已允许、引擎在跑、未静音），服务端探针测到上行全零，教练转写 0 轮；用户在 Pinky 里暂停这台手机后重连，教练立刻转写到 2 轮并回答 3 次。结论：Pinky 的投屏会话让 iPhone 麦克风输入为零，测试语音时要先暂停 Pinky。Agent 进程重启后手机留在没有教练的房间里显示"教练在线"，现在教练离开即重连 |
| 从手机开始的耗时（iPhone 16 Pro build 9 + Watch Series 8 上仍是 build 4，两端诊断日志，2026-11-23，COCH-17） | `startWatchApp(toHandle:)` 要等请求送到手表才返回，不是等手表的数据。手表可达、App 刚用过时约 0.2–0.3 秒返回（2026-11-22 五次）；这次手表闲置一夜，手机 12:59:27 点开始，调用 59 秒后才返回，手表 13:00:26 才收到请求。期间用户自己打开手表 App（13:00:07）、在手表上点开始（13:00:11），手表首帧报 "Remote device is unreachable"，手机 8 秒后（13:00:19）接到镜像会话。旧版手机在调用返回前只转圈，超时也从返回后才算，调用不返回就永远转圈。现在点开始 4 秒内手表没接，就提示抬腕或直接在手表上开始，可取消，120 秒超时从点击算起。手表上的 App 没有随 iPhone 更新，要单独装 |
| 实时数据进状态摘要（COCH-18，`qwen-audio-3.1-realtime-flash`，2026-11-23） | 通过（用户角色消息）。`smoke_voice.py` 改为第二问前把心率从 137 换成 152，并加问日志里的原话"你不是能看到我的心率吗？"。三种放法对比：**system 消息**本机 3 轮全对，公网生产 3 轮只有 1 轮全对，另两轮第二问沿用自己上一句的 137，还编出了配速"5 分 41 秒""5 分 54 秒"，而 Agent 日志显示每次开口都刷新了摘要、最新帧只有 0.4–0.6 秒旧；**会话 instructions 末尾**公网 3 轮配速都对，但第二问 2 轮答错（137、编出 141）；**用户角色消息**公网 3 轮全部答对（137、152、每公里 5 分 32 秒，功率答没有数据），心率配速都没调用工具。`smoke_coach.py` 公网首轮 12 项中 11 项通过，唯一未过的 `progress_tool_called` 是教练直接用摘要里的用时答对了"1 分 40 秒"，检查项已改为核对答出的分钟数（`progress_answer_uses_elapsed`）；改后公网两轮：一轮 11 项（紧急 cue 已带打断放行，但测试客户端在 6 秒后就挂断，没等到播出），一轮 12 项全过；空闲期写入摘要时教练没有回复（`no_reply_to_status_summary`）。真机待验证 |
| 追问不复读、运动后复盘（COCH-19，`qwen-audio-3.1-realtime-flash`，公网生产，2026-11-23） | 部分通过。`smoke_voice.py` 加问两次"你是什么模型"，并在运动结束后问"跟我聊聊这次跑步的感觉，还有下次怎么跑"。改后两轮 6 项检查全过：问模型两次的回答不再一字不差（但第二次只是换了语序）；结束节点总结后会问"这次感觉怎么样"。第一版提示词下复盘仍把用时、心率、配速念了一遍，还自己定了"配速六分左右、心率一百三十五以下"的下次目标、一口气一大段；加了"最多提一个数字、一次一两句、不自定配速心率"后答成"这次感觉怎么样？累不累，哪里酸，呼吸怎么样？"。**未解决**：状态摘要做成用户角色消息后，教练有时在没问的时候顺带把心率、配速、步频念一遍（这一轮 6 问里有 2 次），提示词和摘要前缀都写了"用户没问就不要念"仍会出现 |
| LiveKit 生产配置（`deploy/livekit.yaml`，v1.13.11） | `use_external_ip: true` 在本机（中国内地网络）启动失败：STUN 解析公网 IP 超时。改为 `NODE_IP` 显式配置后正常启动，`bind_addresses: 127.0.0.1` 只限制 7880，7881/TCP 仍监听所有地址 |
| 运动前的教练与语音开始（COCH-21，`server/tests/e2e/smoke_start.py`） | 通过（2026-11-23，生产，`qwen-audio-3.1-realtime-flash`）。不发指标帧进房间：开场白"嘿，我是你的教练，今天想怎么练？准备好了就在手表上点开始。"，没有数字；用 `say` 说"好，我们开始跑步吧"，教练调用 `start_workout`，假手机收到 `coach.start` 的 `running`；教练说"好，手表正在开始，抬一下手腕就亮屏了"，假手表 3 秒后从 0 秒发帧，教练接着播开始节点"开跑！先慢慢热身"。同日 `smoke_voice` 两轮：一轮 6 项全过，另一轮跑后复盘一次念了数据（`post_run_chat_not_a_metric_dump` 未过，模型波动，未改动相关提示词） |

| 2026-11-24 跑步的对话与日志复盘（COCH-22，生产，iPhone 16 Pro build 12，Watch Series 8） | 用户边跑边口述了 10 条改进点，都已处理（4.2.2、4.3、4.4、7.4、7.6）。从日志查到的另外几个问题：**没人说话时教练接话**："好，收到""收到，我会继续盯着心率"都紧跟在一条 0 字的用户转写后面（杂音被 Qwen 的服务端 VAD 当成说话）。现在 `agent/turns.py`（COCH-28 起为 `providers/qwen_turns.py`，只用于 `qwen`）在转写为空时打断 Qwen 自己开始的那条回复（教练系统自己放的 cue 和开场白不动；杂音打断了教练的话时允许它接着说完）。**"Item already exists"**：一次跑步 10 次，都发生在用户开口刷新状态摘要的同时（被打断的教练那句话正被 Qwen 删除、又被上下文同步重建）。条目本身还在，但插件 1.8.10 收到这个错误会让所有等待中的回复失败；`providers/qwen.py` 现在忽略这一种错误。**模型的占位符**："[ERROR: Failed to create agent for this item]""[工具调用]"被当成教练的话。现在对话记录里记为 `glitch`、不进续接和写稿的上下文，并请模型重新回答一次（20 秒内最多一次）。**37 分钟没有教练**：见 7.4。**延迟**：Agent 日志现在记"coach answered 1.2s after the athlete stopped"（只记秒数）。部署后的生产冒烟（2026-11-25，`qwen-audio-3.1-realtime-flash`）：`smoke_start.py` 加了三项，6 项全过：说"以后每半分钟给我报一次心率"，教练调用 `remember_request`（30 秒），之后两次没问就报了"心率 118"；说"帮我暂停一下"，假手机收到 `coach.control` 的 `pause`，教练说"好，已经暂停了"；"好了，继续跑"收到 `resume`。`smoke_voice.py` 第一轮两次问模型得到一字不差的同一句（提示词里写着那句原话，模型照抄），改成"用你自己的话、再问就换个角度"后 6 项全过。`smoke_coach.py` 12 项中 10 项通过，另两项（`set_quiet_called`、`profile_loaded`）是冒烟脚本经 SSH 取 Agent 日志失败，服务端日志里两条都有；同一会话里"Item already exists"被忽略了一次，会话照常。以上都没在真机上复测 |

### 14.2 仍待验证

- 跑步主页（11.3）：iOS Safari 与 WKWebView 里 `navigator.share({ files })` 调起系统分享、长按海报保存到相册；生产域名上 Caddy 新路由与 LiveKit 共存（CI 只在容器里验证了路由）；真实 112 条记录的观感。
- Apple Watch Series 8 在 workout 中实际上报哪些跑步指标（功率、步幅、触地时间、垂直振幅）。
- 镜像 workout 会话下，iPhone 锁屏后 App 是否持续运行并接收数据。
- 从手表开始运动、手机锁屏时，被镜像会话在后台拉起的 iPhone App 能否开麦克风接通教练（7.6）。
- 指标帧实际频率（心率、配速的更新间隔）。
- iPhone 经局域网连本机服务：拿 token、进房间、教练开场白、开口对话、`coach.metrics` 转发后问心率答得对。
- LiveKit 自动音频会话在锁屏和韶音耳机（HFP）下的表现。
- 工具调用带来的额外回答延迟（冒烟只验证了正确性，没测延迟）。
- 用户开口时刷新的实时数据摘要在真机（蜂窝网络、真实说话节奏）下是否总能赶在 Qwen 开始回答之前写进会话（本机冒烟三问全部赶上，4.2、14.1）。
- M3 规则阈值（5.3）在真实跑步里是否合适：心率默认按最大心率 190 推算，步频 / 触地时间的基线和变化比例、掉速 10 秒、配速容差 15 秒都是初值；Series 8 是否真的上报触地时间（规则缺数据时不触发）。
- 真实跑步中的说话密度：去掉陪伴闲聊（COCH-28）后只剩节点、纠正和用户交代的事，是否太少；状态摘要（system 消息）是否真的被 Qwen 用作背景（实测不会引起回复，但效果没法单独验证）。
- `coach.cue` 真机闭环：iPhone 经镜像会话转发到手表的延迟、手表震动和表盘提示（只做了模拟器构建）；手机和手表时钟偏差对过期判断的影响。
- 用户角色的【教练提示】留在对话历史里，长时间运动后对上下文长度和模型行为的影响。
- 多路并发会话时 2 核 4G 的 CPU / 内存余量（只测了单路），以及 LiveKit Agents 生产默认 `load_threshold` 0.7 是否会让 worker 过早拒单。
- 手机经公网连生产服务（iOS App 指向 `https://<域名>`）。
- 移动网络下是否需要 TURN/TLS（第 10 节）。
- token API 进程重启后当日用量清零的实际影响（只在几个人用时可以接受）。
- 韶音耳机 HFP 模式下的户外收音质量、风噪对 `server_vad` 的影响。
- LiveKit Swift SDK 与后台音频、蓝牙路由切换的兼容性。
- 4G/5G 移动网络下的端到端延迟。
- M4 真机：手表定位权限弹窗与 `HKWorkoutRouteBuilder` 是否把路线存进 Apple 健康；锁屏 / 后台时 iPhone 能否用 `AVSpeechSynthesizer` 播报（依赖镜像会话保持 App 运行和音频会话可激活），与 LiveKit 音频会话的切换是否有冲突；`NWPathMonitor` 在蜂窝网络切换时的触发；服务端删房间（会话时长到）在 Swift SDK 里是否报 `roomDeleted`（据此不重连）。
- `lk.transcription` 在 Qwen 插件下是否稳定给出教练的完整文字（运动记录里"教练说过的话"依赖它；本机冒烟的 Python 客户端能收到）。
- running_page 同步（11.1）真机：HealthKit 后台推送的延迟、锁屏后解锁补同步、后台历史导入续传，以及 running_page workflow 实际拉取导入。
- M4 兜底档案的阈值与密度（10 分钟节点）在真实运动中是否合适。
- 跑步记录库（11.2）：香港机上 112 条 running_page JSON 的导入与导出比对；`postgres` 容器与 LiveKit、Agent 同机时的内存占用。
- Route A（4.2.1，COCH-28）全部未在线实测，只有假服务端的单元测试：DashScope `qwen3-asr-flash-realtime` 的事件名与 `server_vad` 参数、`qwen-audio-4-tts` 双工协议与音色 `longanhuan_v4` 是否可用、Magpie `codex/gpt-6.2-sol` 的 OpenAI 兼容接口与 `reasoning_effort`、`qwen4-35b-a3b` 的 `enable_thinking`；首字延迟（目标第一段 TTS 在用户说完后 1 秒内开始）、深度 → 极速兜底在真实超时下的表现、打断后旧音频是否确实不播。
- v2 内核下 system 角色的【运动状态】是否被深度 / 极速大脑稳定使用（问心率时不再调工具也答得对），以及 400 字人设下"禁止估计""不复读"的实际遵守情况。
- 【跑者画像】在真实跑者数据上是否准确、有用，`remember_preference` 的去重 / 更新是否符合跑者预期。

## 15. 未决问题

- 用户手表与 iPhone 的系统版本（决定最低部署版本，当前暂定 iOS 18 / watchOS 11；本机 Xcode 27.2 的 SDK 为 iOS / watchOS 27.2）。
- 服务器地域（香港 / 北京）与域名。
- 音乐播放与教练说话的协调方式（压低 / 暂停 / 等间隙）。
- ~~运动后记录存哪里~~：M4 定为完整 workout 与路线在 Apple 健康，指标摘要和教练说过的话在本机（11）；开放注册后再考虑同步到服务端（3.1）。
