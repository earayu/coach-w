# App Store 提审资料包

给 App Store Connect 填表用的清单（COCH-49）。文案按字段排好，中文（简体）和英文各一份，复制粘贴即可。和代码对应的事实来源：

- 订阅与付费墙：`apple/CoachW.storekit`、`apple/iOS/Billing/ProPaywallView.swift`、服务端 COCH-45
- 隐私政策 / 服务条款 / 技术支持 / 落地页：`web/src/components/{PrivacyPage,TermsPage,SupportPage,DownloadPage}.tsx`
- 公共常量（站点、客服邮箱、TestFlight 链接）：`web/src/lib/site.ts`

> 字段长度限制按 App Store Connect 当前要求：名称 / 副标题各 ≤ 30 字符，宣传文本 ≤ 170，关键词 ≤ 100 字符（逗号分隔，逗号后不加空格），描述 ≤ 4000。下面的文案都已在限制内；改动时再数一遍。

## 1. 提审前必须完成

- [ ] 客服邮箱 `support@apemind.ai` 已开通并有人收信（技术支持页、服务条款、Review Notes 都写了它）。如果换邮箱，改 `web/src/lib/site.ts` 的 `SUPPORT_EMAIL` 后重新部署。
- [ ] `https://coach.apemind.ai/privacy`、`/terms`、`/support` 三个页面在公网打开正常（部署后跑 `./deploy/check-caddy.sh`）。
- [ ] App 内付费墙和设置页的「使用条款」链接：现在指向 Apple 标准 EULA（`apple/CoachKit/Sources/CoachKit/Entitlement.swift` 的 `LegalLinks.termsOfUse`）。这样可以过审；如果希望指向自己的 `/terms`，另开 iOS 任务修改（本任务不碰 `apple/`）。App Store Connect 的「许可协议」保持 Apple 标准 EULA 即可，`/terms` 已写明同时适用。
- [ ] 两个订阅商品在 App Store Connect 建好、填好本地化名称和审核截图，并和 App 版本**一起**提交审核（第一次提交订阅必须随版本一起审）。
- [ ] 准备审核用的演示数据（见第 6 节）。
- [ ] TestFlight 外部测试通过 Beta 审核后，把公开链接写进 `web/src/lib/site.ts` 的 `TESTFLIGHT_URL`；上架后把 App Store 链接写进 `APP_STORE_URL`，`/download` 的按钮会自动切换。

## 2. App 信息

| 字段 | 中文（简体） | English |
|---|---|---|
| 名称 | Coach W - AI 跑步语音教练 | Coach W: AI Running Coach |
| 副标题 | 跑步轨迹海报 · 实时语音陪跑 | Run maps, posters, voice coach |
| 主要类别 | 健康健美 | Health & Fitness |
| 次要类别 | 体育 | Sports |
| 年龄分级 | 4+（问卷全部选「无」） | 4+ |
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
跑步,跑步教练,语音教练,AI教练,配速,马拉松,轨迹,热力图,跑步海报,Apple Watch,健康,陪跑,训练,心率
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

总原则：**所有数据都不用于追踪（Tracking：否），不用于第三方广告或开发者广告**；App 没有广告 SDK、没有第三方统计 SDK。下表的「关联到用户」按 Apple 定义：能和账号对应上的都算关联。

| 数据类型（Apple 分类） | 收集？ | 用途 | 关联到用户 | 追踪 | 说明 |
|---|---|---|---|---|---|
| 健康与健身 → 健康（Health） | 是 | App 功能 | 是 | 否 | HealthKit 心率等，仅用于跑步主页统计和教练了解训练；HealthKit 数据不用于广告、不卖、不给第三方（Guideline 5.1.3） |
| 健康与健身 → 健身（Fitness） | 是 | App 功能 | 是 | 否 | 跑步距离、时长、配速 |
| 位置 → 精确位置 | 是 | App 功能 | 是 | 否 | 跑步路线；展示时起终点裁剪 200 米，原始路线不对外 |
| 用户内容 → 音频数据（Audio Data） | 是（保守申报） | App 功能 | 否 | 否 | 麦克风只用于实时语音教练，实时转写后不保存录音；断网录音只在手机本地，转写后删除。按 Apple 定义「只实时处理、不保存」可以不申报，保守起见申报为仅 App 功能 |
| 用户内容 → 其他用户内容 | 是 | App 功能、产品个性化 | 是 | 否 | 教练对话的文字记录和教练记忆（让教练接上话题、记住偏好）。隐私政策写了「帮助我们改进教练」，如审核方认为属于分析，可再勾「分析」 |
| 联系信息 → 电子邮件地址 | 是 | App 功能 | 是 | 否 | 通过 Apple 登录时 Apple 提供的邮箱（常为隐私中继地址），只用于账号 |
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
| 描述（English） | Longer AI voice coaching every day, renews monthly | Longer AI voice coaching every day, renews yearly |
| 家庭共享 | 关 | 关 |

- 审核截图：用付费墙页面（「设置」→「会员与语音额度」），截图里要能看到价格、周期、自动续订说明、「恢复购买」、隐私政策和使用条款链接。
- 服务端需配置同样的两个产品 ID（COCH-45 的 billing 设置），并确认 App Store Server Notifications 指向生产 API。

## 6. 给审核员的 Review Notes 模板

App Store Connect →「App 审核信息」→「备注」。登录方式选「不需要登录信息」以外的选项时，Apple 会要求演示账号；本 App 只有「通过 Apple 登录」，审核员可以用自己的 Apple ID 登录，在备注里说明即可。

> 下面带【待确认】的地方，提审前请在真机上走一遍再填；能录一段 1–2 分钟的真机演示视频（含 Apple Watch 开跑和教练说话）并在备注里给出链接最好。

```text
Thank you for reviewing Coach W.

WHAT THE APP DOES
Coach W syncs runs from Apple Health into a running page (route maps, a yearly heatmap and share posters) and offers a live AI voice coach during runs.

SIGN IN
The app uses Sign in with Apple only. Please sign in with any Apple ID; no demo account is needed.

IF THE REVIEW DEVICE HAS NO RUNNING DATA
1. Running page: a public demo page with synthetic data is available at https://coach.apemind.ai/u/【待确认：演示短名】 . It shows the same route map, heatmap and posters the app's Data tab shows once runs are synced.
2. Sync: Data tab → gear icon (Settings) → turn on 「自动同步跑步」 (Auto-sync runs) and allow Health access. Any running workout in the Health app (for example one added manually in Health → Browse → Activity → Workouts → Add Data) appears in the Data tab within minutes.
3. Voice coach: 【待确认：在没有 Apple Watch 的审核设备上如何体验教练，例如「AI 教练」页直接对话，或附演示视频链接】. The coach needs microphone access and an internet connection.

HEALTHKIT
HealthKit data (running workouts, distance, heart rate and routes) is used only to show the user's own running page and to let the coach talk about the user's training. It is never used for advertising, never sold and never shared with third parties. The start and finish of every route are trimmed by 200 m before display; the running page is private by default.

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

中文对照（自查用，不必粘贴）：说明 App 用途；只有「通过 Apple 登录」，审核员用自己的 Apple ID 即可；没有跑步数据时给演示主页、手动在「健康」里添加一条跑步来验证同步、说明教练体验方式；HealthKit 只用于本人主页和教练、不广告不出售不共享，路线起终点裁剪 200 米、主页默认不公开；麦克风只用于实时教练、不存录音；订阅说明与付费墙位置；账号注销入口；三个网址和联系邮箱。

## 7. 截图与预览

- 尺寸：6.9 英寸（1320 × 2868 或 1290 × 2796）必交；Apple Watch 截图（如上架手表 App）按 Watch 尺寸另交。
- 建议 5 张：① 跑步主页首屏（荧光轨迹 + 故事标题）② 年度热力图 ③ 分享海报 ④ AI 教练选择（4 位教练）⑤ 跑步中仪表盘 + 教练说话。
- 截图里只能用合成数据（`web/scripts/fixture.mjs` 的样例或演示账号），不要出现真实路线和住址。
