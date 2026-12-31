# App Store 提审资料包

给 App Store Connect 填表用的清单（COCH-49）。文案按字段排好，中文（简体）和英文各一份，复制粘贴即可。和代码对应的事实来源：

- 订阅与付费墙：`apple/CoachW.storekit`、`apple/iOS/Billing/ProPaywallView.swift`、服务端 COCH-45
- 隐私政策 / 服务条款 / 技术支持 / 落地页：`web/src/components/{PrivacyPage,TermsPage,SupportPage,DownloadPage}.tsx`
- 公共常量（站点、客服邮箱、TestFlight 链接）：`web/src/lib/site.ts`

> 字段长度限制按 App Store Connect 当前要求：名称 / 副标题各 ≤ 30 字符，宣传文本 ≤ 170，关键词 ≤ 100 字节（按 UTF-8 计，一个汉字 3 字节；逗号分隔，逗号后不加空格），订阅描述 ≤ 45 字符，描述 ≤ 4000。下面的文案都已按这些限制数过（中文关键词 88 字节、英文关键词 98 字节、英文订阅描述 41 / 40 字符）；改动时再数一遍，例如 `python3 -c 'print(len("…".encode()))'`。

## 1. 提审前必须完成

- [ ] 客服邮箱 `support@apemind.ai` 已开通并有人收信（技术支持页、服务条款、Review Notes 都写了它）。如果换邮箱，改 `web/src/lib/site.ts` 的 `SUPPORT_EMAIL` 后重新部署。
- [ ] `https://coach.apemind.ai/privacy`、`/terms`、`/support`、`/download` 在公网打开正常：2027-01-01 用 `./deploy/ops-check.sh --public-only --domain coach.apemind.ai` 核对当时线上版本全部 200、`/healthz` 未暴露；COCH-53 合入并部署后，在服务器上跑一次完整的 `./deploy/ops-check.sh`（容器、数据库、备份、公网页面一起查）全绿再勾选。改 Caddyfile 时跑 `./deploy/check-caddy.sh`。
- [x] App 内法律链接（COCH-50 已上线）：付费墙底部「隐私政策」「服务条款」与「恢复购买」并排，设置页「关于与帮助」分组有隐私政策、服务条款、帮助与支持，分别打开 `/privacy`、`/terms`、`/support`（`apple/CoachKit/Sources/CoachKit/Entitlement.swift` 的 `LegalLinks`，有单测）。App Store Connect 的「许可协议」保持 Apple 标准 EULA 即可，`/terms` 已写明同时适用。
- [ ] 两个订阅商品在 App Store Connect 建好、填好本地化名称和审核截图，并和 App 版本**一起**提交审核（第一次提交订阅必须随版本一起审）。
- [ ] 准备审核测试账号与合成数据，凭据只填 App Store Connect 专用栏（见第 6 节）。
- [ ] 第三方 AI 处理（Guideline 5.1.2(i)，见第 4 节）：隐私政策披露已写好（COCH-53），随 COCH-53 合入并部署后，在公网 `/privacy?lang=zh` 与 `?lang=en` 核对「AI 语音陪跑与第三方 AI 服务」一节正文，并在服务器上跑 `./deploy/ops-check.sh` 全绿后才算上线；App 内首次语音陪跑前的同意弹窗与设置页撤回由 P3.2b（COCH-54）交付，**提审的构建必须包含它**，提审前在真机上确认：全新安装后第一次开语音陪跑会先弹窗，不同意不连语音；设置里能撤回。
- [ ] 如实填写年龄分级问卷（含健康 / 健身相关题目），由 App Store Connect 计算分级。
- [ ] TestFlight 外部测试通过 Beta 审核后，把公开链接写进 `web/src/lib/site.ts` 的 `TESTFLIGHT_URL`；上架后把 App Store 链接写进 `APP_STORE_URL`，`/download` 的按钮会自动切换。

## 2. App 信息

| 字段 | 中文（简体） | English |
|---|---|---|
| 名称 | Coach W - AI 跑步语音教练 | Coach W: AI Running Coach |
| 副标题 | 跑步轨迹海报 · 实时语音陪跑 | Run maps, posters, voice coach |
| 主要类别 | 健康健美 | Health & Fitness |
| 次要类别 | 体育 | Sports |
| 年龄分级 | 如实填写 Apple 的年龄分级问卷，由 App Store Connect 计算结果（不要预设 4+） | Answer Apple's age rating questionnaire honestly and let App Store Connect compute the rating |
| 版权 | © 2027 Coach W | © 2027 Coach W |

### 宣传文本（可随时改，不用重新提审）

中文：

```text
跑过的每一步，都值得被好好看见。连接 Apple 健康，10 秒生成荧光轨迹与年度热力图，跑完海报自动画好；4 位性格各异的 AI 教练，在耳机里实时陪你跑。
```

English:

```text
Every step you run deserves to be seen. Connect Apple Health for glowing route maps and a yearly heatmap, posters drawn for you, and four AI coaches live in your ear.
```

### 关键词

中文：

```text
跑步,语音教练,AI教练,配速,马拉松,轨迹,热力图,海报,Apple Watch,陪跑
```

English:

```text
running,run coach,voice coach,AI coach,pace,marathon,route map,heatmap,poster,Apple Watch,training
```

### 描述

中文：

```text
跑过的每一步，都值得被好好看见。

Coach W 把你在 Apple 健康里的每一次跑步，变成发光的轨迹、年度热力图和可以直接分享的海报；跑步时，还有一位懂你的 AI 教练在耳机里实时陪着你。

【10 秒同步，点亮你的轨迹】
· 连接 Apple 健康，自动同步跑步，包括 Apple Watch「体能训练」记录的跑步
· 荧光轨迹地图、年度打卡热力图、月度跑量，一眼看清这一年跑过的路
· 每条轨迹的起点和终点自动隐藏 200 米，家和公司的位置不会出现在地图上

【零点击，海报自己画好】
· 每次跑完、每个年度，高清分享海报都已经准备好
· 一键保存到相册或发给朋友

【4 位 AI 教练，实时语音陪跑】
· 林教练（温和私教）、雷教练（硬核备赛）、小满（轻松跑友）、阿风（极速配速员）
· 开跑后教练自动接通，按你的实时配速和心率提醒、鼓励、聊天
· 教练说出的每个数字都来自你的真实数据，不瞎猜

【公开跑步主页】
· 主页默认不公开；想分享时起一个短名，打开开关，就能把链接发给朋友

【会员说明】
跑步数据统计、轨迹地图、年度热力图、分享海报和公开主页永久免费。AI 语音陪跑每天可免费体验；Coach W Pro 解锁每天更长的语音陪跑时长。
· Coach W Pro 提供包月和包年两种自动续期订阅，价格以购买页显示为准
· 确认购买时从你的 Apple ID 账户扣款
· 除非在当前订阅期结束前至少 24 小时关闭自动续订，否则订阅将自动续期，并在当前期结束前 24 小时内扣费
· 可在 iPhone「设置」→ Apple ID →「订阅」中管理或取消
· 退款由 Apple 处理

隐私政策：https://coach.apemind.ai/privacy
服务条款：https://coach.apemind.ai/terms
技术支持：https://coach.apemind.ai/support

AI 教练的建议仅供日常训练参考，不构成医疗建议。
```

English:

```text
Every step you run deserves to be seen.

Coach W turns every run in Apple Health into a glowing route, a yearly heatmap and a poster ready to share. And while you run, an AI coach who gets you talks with you live in your earphones.

SYNCED IN 10 SECONDS
• Connect Apple Health and your runs sync automatically, including those recorded by the Workout app on Apple Watch
• Glowing route maps, a yearly heatmap and monthly distance at a glance
• 200 m around the start and finish of every route is hidden, so your home and office never appear on the map

POSTERS, ZERO TAPS
• An HD share poster is ready after every run and every year
• Save it or send it to friends with one tap

FOUR AI COACHES, LIVE IN YOUR EAR
• A gentle coach, a race-prep drill sergeant, an easy-going running buddy and a pacer
• Your coach joins when you start running and talks about your live pace and heart rate
• Every number the coach says comes from your real data; it never guesses

YOUR PUBLIC RUNNING PAGE
• Private by default. Pick a short name and switch it on to share the link

MEMBERSHIP
Running stats, route maps, the yearly heatmap, share posters and your public page are free forever. AI voice coaching comes with free minutes every day; Coach W Pro unlocks longer voice coaching every day.
• Coach W Pro is a monthly or yearly auto-renewing subscription; prices are shown in the app
• Payment is charged to your Apple ID account at confirmation of purchase
• The subscription renews automatically unless auto-renew is turned off at least 24 hours before the end of the current period; your account is charged for renewal within 24 hours before the end of the current period
• Manage or cancel in iPhone Settings → Apple ID → Subscriptions
• Refunds are handled by Apple

Privacy Policy: https://coach.apemind.ai/privacy
Terms of Service: https://coach.apemind.ai/terms
Support: https://coach.apemind.ai/support

The AI coach's advice is for everyday training only and is not medical advice.
```

## 3. URL 清单

| 字段（App Store Connect） | URL |
|---|---|
| 隐私政策网址 Privacy Policy URL | `https://coach.apemind.ai/privacy` |
| 技术支持网址 Support URL | `https://coach.apemind.ai/support` |
| 营销网址 Marketing URL（可选） | `https://coach.apemind.ai/download` |
| 服务条款（写进描述，订阅页「许可协议」保持 Apple 标准 EULA） | `https://coach.apemind.ai/terms` |

三个页面都支持 `?lang=en` / `?lang=zh`，默认按浏览器语言显示。

## 4. App 隐私（营养标签）逐项建议

总原则：**所有数据都不出售、不用于追踪（Tracking：否），不用于第三方广告或开发者广告**；App 没有广告 SDK、没有第三方统计 SDK。下表的「关联到用户」按 Apple 定义：能和账号对应上的都算关联。

**第三方 AI 处理（Guideline 5.1.2(i)，不能写成「从不与第三方共享」）：** 跑者使用 AI 语音陪跑时，说话的语音、对话文字，以及教练需要的训练摘要（心率、配速、距离等）会发送给我们的云端语音识别 / 大模型服务商，仅用于实时生成教练回答，不用于广告、追踪或出售。核对状态：

- [ ] ① 隐私政策写明（COCH-53 已写好，合入部署后在公网中英文正文复核、并跑 `./deploy/ops-check.sh` 后勾选；`/privacy` 中英「AI 语音陪跑与第三方 AI 服务」一节）：只有用户主动开启并明确同意后才发送；发什么（语音、对话文字、配速 / 心率 / 距离 / 时长等训练摘要）、发给哪类服务商（第三方云端语音识别、语音合成和大语言模型服务商，不写具体模型或厂商名）、第三方服务商仅将这些数据用于实时生成教练回答、不出售、不用于广告或跨应用追踪、不用于第三方训练模型；首次使用前弹窗征得同意，可随时在设置里撤回，撤回后跑步记录、轨迹地图、分享海报照常免费。`web/test/app.test.tsx` 锁住这些要点，并检查页面不出现底层模型 / 厂商名。
- [ ] ② App 首次语音陪跑前的明确同意弹窗与设置页撤回：P3.2b（COCH-54）交付，见第 1 节，提审构建必须包含。
- [ ] ③ 服务商条款：隐私政策承诺了「不允许服务商用这些数据训练模型」，提审前对照当前所用语音 / 大模型服务的数据使用条款确认属实（如有「默认可用于改进服务」的开关，关掉并留存截图）。

| 数据类型（Apple 分类） | 收集？ | 用途 | 关联到用户 | 追踪 | 说明 |
|---|---|---|---|---|---|
| 健康与健身 → 健康（Health） | 是 | App 功能 | 是 | 否 | HealthKit 心率等，用于跑步主页统计和教练了解训练。不出售、不用于广告和追踪（Guideline 5.1.3）。使用语音陪跑时，训练摘要（含心率、配速）会发给我们的云端语音 / AI 服务商，仅用于实时生成教练回答，见下方「第三方 AI 处理」 |
| 健康与健身 → 健身（Fitness） | 是 | App 功能 | 是 | 否 | 跑步距离、时长、配速 |
| 位置 → 精确位置 | 是 | App 功能 | 是 | 否 | 跑步路线；展示时起终点裁剪 200 米，原始路线不对外 |
| 用户内容 → 音频数据（Audio Data） | 是（保守申报） | App 功能 | 否 | 否 | 麦克风只用于实时语音教练，实时转写后不保存录音；断网录音只在手机本地，转写后删除。按 Apple 定义「只实时处理、不保存」可以不申报，保守起见申报为仅 App 功能 |
| 用户内容 → 其他用户内容 | 是 | App 功能、产品个性化 | 是 | 否 | 教练对话的文字记录和教练记忆（让教练接上话题、记住偏好）。隐私政策写了「帮助我们改进教练」，如审核方认为属于分析，可再勾「分析」 |
| 联系信息 → 姓名（Name） | 是 | App 功能 | 是 | 否 | 「通过 Apple 登录」请求了 `.fullName`，首次登录时 Apple 返回的姓名存为账号的显示名（`display_name`） |
| 联系信息 → 电子邮件地址 | 待核实 | App 功能 | 是 | 否 | 登录按钮目前只请求 `.fullName`，没有请求 `.email`。只有当 Apple 在 identity token 里返回邮箱且服务端保存（`users.email`）时才需申报；提审前对照登录 scope 和生产库实际数据确认，返回并保存了就申报为「是」 |
| 标识符 → 用户 ID | 是 | App 功能 | 是 | 否 | 账号 ID / 运动者 ID |
| 购买项目 → 购买历史 | 是 | App 功能 | 是 | 否 | 服务端校验 StoreKit 交易以确认 Pro 权益 |
| 诊断 | 否 | — | — | — | 诊断日志只在手机本地，用户主动分享才会发出，不自动收集 |
| 其余类型（财务信息、通讯录、浏览历史、搜索历史、敏感信息、其他数据） | 否 | — | — | — | — |

账号删除（Guideline 5.1.1(v)）：已闭环。App 内「设置」→「账号」→「注销账号」一键永久删除账号和全部服务器数据（`DELETE /v1/me`，COCH-39），公开主页立即下线；隐私政策、服务条款、技术支持页都写了入口。

## 5. App 内购买：StoreKit 2 订阅

订阅组：`Coach W Pro`（一个组，两档互斥，用户在组内升降级）。

| 字段 | 包月 | 包年 |
|---|---|---|
| 产品 ID | `com.earayu.coachw.pro.monthly` | `com.earayu.coachw.pro.yearly` |
| 参考名称 | Pro Monthly | Pro Yearly |
| 时长 | 1 个月 | 1 年 |
| 价格（本地 `.storekit` 测试值，正式定价以 App Store Connect 为准） | ¥18 | ¥128 |
| 显示名称（中文） | Coach W Pro 包月 | Coach W Pro 包年 |
| 描述（中文，≤ 45 字） | 每天更长的 AI 语音陪跑，按月自动续期 | 每天更长的 AI 语音陪跑，按年自动续期 |
| 显示名称（English） | Coach W Pro Monthly | Coach W Pro Yearly |
| 描述（English，≤ 45 字符） | More daily voice coaching, billed monthly | More daily voice coaching, billed yearly |
| 家庭共享 | 关 | 关 |

- 审核截图：用付费墙页面（「设置」→「会员与语音额度」），截图里要能看到价格、周期、自动续订说明、「恢复购买」、隐私政策和使用条款链接。
- 服务端需配置同样的两个产品 ID（COCH-45 的 billing 设置）。目前权益靠客户端提交交易确认（`apple/iOS/Billing/Billing.swift`）：购买成功后，App 把已验证交易提交到 `POST /v1/me/subscription/apple`，直接使用它返回的权益（交易绑定当前 Coach W 账号，账号不符返回 403 / 409），服务端确认 Pro 后才 `finish()`；App 持续监听 `Transaction.updates`（续费、家长批准购买、在别处购买、退款）；启动或登录时通过 `GET /v1/me/entitlement` 查询服务端权益，并补送 `Transaction.unfinished` 里的未完成交易；「恢复购买」时提交 `currentEntitlements` 中的有效订阅；退款 / 撤销上报后再调用 `GET /v1/me/entitlement` 复核，确认服务端已降级才 `finish()`。提审前用沙盒账号走一遍：购买 → 权益生效 → 删除重装后先登录原账号再「恢复购买」→ 权益恢复。服务端还没有 App Store Server Notifications 回调，以上流程不依赖它，无需在 App Store Connect 配置 App Store Server Notifications。

## 6. 给审核员的 Review Notes 模板

App Store Connect →「App 审核信息」→「备注」。

**审核账号（Guideline 2.1(a)）：** 不要只让审核员用自己的 Apple ID 或看公开主页——那样测不到登录后的教练陪跑和订阅。提审前准备一个已验证可用的审核测试账号（带合成跑步数据、能接通语音教练、能走沙盒订阅），或与 Apple 确认可接受的完整审核流程。账号凭据只填在 App Store Connect「App 审核信息」的专用登录信息栏里，**绝不写进 git、本文件或任何 issue / 评论**。

> 下面带【待确认】的地方，提审前请在真机上走一遍再填；能录一段 1–2 分钟的真机演示视频（含 Apple Watch 开跑和教练说话）并在备注里给出链接最好。

```text
Thank you for reviewing Coach W.

WHAT THE APP DOES
Coach W syncs runs from Apple Health into a running page (route maps, a yearly heatmap and share posters) and offers a live AI voice coach during runs.

SIGN IN
The app uses Sign in with Apple. We have prepared a review test account with synthetic runs, live voice coaching and sandbox subscriptions; its sign-in details are in the App Review Information sign-in fields. 【待确认：账号登录方式，按实际准备的审核账号写清步骤】

IF THE REVIEW DEVICE HAS NO RUNNING DATA
1. Running page: the review test account already has synthetic runs, so the Data tab shows the route map, heatmap and posters right after sign-in.
2. Sync: Data tab → gear icon (Settings) → turn on 「自动同步跑步」 (Auto-sync runs) and allow Health access. Any running workout in the Health app (for example one added manually in Health → Browse → Activity → Workouts → Add Data) appears in the Data tab within minutes.
3. Voice coach: 【待确认：在没有 Apple Watch 的审核设备上如何体验教练，例如「AI 教练」页直接对话，或附演示视频链接】. The coach needs microphone access and an internet connection.

HEALTHKIT
HealthKit data (running workouts, distance, heart rate and routes) is used to show the user's own running page and to let the coach talk about the user's training. It is never sold and never used for advertising or tracking. When the user uses live voice coaching, a training summary (such as heart rate and pace) and the conversation are sent to our cloud speech and AI service providers solely to produce the coach's live replies; before the first voice-coached run the app asks for the user's explicit consent, nothing is sent without it, and consent can be withdrawn at any time in Settings (the rest of the app stays free to use). Our providers may not use this data to train their models. The start and finish of every route are trimmed by 200 m before display; the running page is private by default.

MICROPHONE
The microphone is used only for the live voice coach. Speech is processed in real time and recordings are not stored on our server.

SUBSCRIPTIONS
Running stats, maps, heatmaps, posters and the public page are free. Coach W Pro (com.earayu.coachw.pro.monthly / com.earayu.coachw.pro.yearly) is an auto-renewing subscription that adds longer daily voice coaching. The paywall is at Settings → 「会员与语音额度」 (Membership & voice minutes) and shows price, period, auto-renewal terms, Restore Purchases (「恢复购买」), and links to the Privacy Policy and Terms of Use.

ACCOUNT DELETION
Settings → 「账号」 (Account) → 「注销账号」 (Delete Account) permanently deletes the account and all server data.

LINKS
Privacy Policy: https://coach.apemind.ai/privacy
Terms of Service: https://coach.apemind.ai/terms
Support: https://coach.apemind.ai/support
Contact: support@apemind.ai
```

中文对照（自查用，不必粘贴）：说明 App 用途；「通过 Apple 登录」，审核测试账号的凭据在 App Store Connect 专用栏；测试账号自带合成跑步数据，另可手动在「健康」里添加一条跑步来验证同步、说明教练体验方式；HealthKit 用于本人主页和教练，不出售、不广告不追踪，使用语音陪跑时训练摘要和对话发给云端语音 / AI 服务商仅用于实时回答，首次使用前弹窗取得明确同意、可在设置撤回，服务商不得用于训练；路线起终点裁剪 200 米、主页默认不公开；麦克风只用于实时教练、不存录音；订阅说明与付费墙位置；账号注销入口；三个网址和联系邮箱。

## 7. 截图与预览

- 尺寸：6.9 英寸（1320 × 2868 或 1290 × 2796）必交；Apple Watch 截图（如上架手表 App）按 Watch 尺寸另交。
- 建议 5 张：① 跑步主页首屏（荧光轨迹 + 故事标题）② 年度热力图 ③ 分享海报 ④ AI 教练选择（4 位教练）⑤ 跑步中仪表盘 + 教练说话。
- 截图里只能用合成数据（`web/scripts/fixture.mjs` 的样例或演示账号），不要出现真实路线和住址。
