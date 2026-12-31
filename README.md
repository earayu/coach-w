# coach-w

[中文](README_CN.md)

A realtime voice workout coach that stays beside you. Apple Watch watches your body; a coach talks in your ear.

Wear an Apple Watch, carry an iPhone, put on your headphones (bone-conduction first) and go. The watch streams heart rate, pace, cadence, power and running form; the iPhone sends those metrics and your voice to a coach agent on the server, which speaks through a realtime speech-to-speech model (Qwen Realtime first). It cues, corrects, encourages, and chats, and you can interrupt it any time.

It coaches running only. Runs synced from the watch are stored in PostgreSQL and served through personal and opt-in public dashboard APIs.

> Status: M1 data path built, awaiting on-device verification. M2 server side (coach agent, invite-only token API, deployment files) is deployed to a Hong Kong host and passes a public end-to-end voice smoke test; the iPhone app has the LiveKit voice code but has not yet talked to the server on a real device. M3 coach brain (timeline, trend rules, cue scheduling, running profile, watch haptics) is code-complete and passes a local end-to-end smoke test; it awaits a real run. M4 (fallback profile; offline announcements and automatic reconnect with workout resume; post-workout summary and local workout records; watch GPS route) is code-complete and passes local unit and end-to-end smoke tests; it awaits an outdoor run. See [`docs/spec.md`](docs/spec.md).

## How it works

```
Apple Watch (watchOS app)    HKWorkoutSession, live metrics, haptics
        │ mirrored workout session
iPhone (iOS app)             audio session, LiveKit client, offline fallback cues
        │ WebRTC (audio + data channel)
Server                       LiveKit Server + coach agent (Python, LiveKit Agents)
        │
Qwen Realtime (DashScope)
```

- **The watch is the only source of workout data.** Server or network failures never lose a workout.
- **The model never guesses numbers.** Every figure the coach says comes from a tool call or injected state.
- **Code decides when to speak; the model decides how.** A director, an event engine and a cue queue (priority, cooldown, expiry, "don't talk over the user") pick the moments; the realtime model turns each cue into natural speech.
- **One core, many activity profiles.** No sport-specific branches outside `profiles/`.
- **Optional running_page sync.** The owner can publish every run in Apple Health to a [running_page](https://github.com/yihong0618/running_page) site: HealthKit wakes the app after each run, the server keeps the raw route and the site trims each route's start and end before publishing (spec 11.1, `deploy/README.md`).
- **Running pages.** A public page `/u/{handle}` and an in-app page with yearly totals, a glowing route map, a contribution heatmap, route cards and 1080×1920 share posters that are ready before you ask (one tap to share), drawn in the browser from privacy-trimmed routes (spec 11.3, `web/`).

## Repository

```
apple/CoachKit/     Swift package: wire protocol and platform-free logic
apple/iOS, Watch/   iPhone and watchOS apps (M1)
server/             Python: coach agent, token API, profiles
web/                running pages (Preact + Vite), static files served by Caddy
protocol/fixtures/  canonical wire-protocol samples shared by both sides
deploy/             docker compose: Caddy (+ web pages), LiveKit, token API, coach agent, PostgreSQL
docs/               spec and setup checklist
```

## Development

Requires macOS with Xcode (Swift 6), [uv](https://docs.astral.sh/uv/) and Node 22+ (for `web/`).

```sh
./scripts/check.sh      # every check, run before committing
cp .env.example .env    # add DASHSCOPE_API_KEY
./scripts/dev.sh        # LiveKit + token API + coach agent locally, no Docker needed
```

Deploying to a server: [`deploy/README.md`](deploy/README.md). See [`docs/setup.md`](docs/setup.md) for accounts, devices and servers to prepare, and [`AGENTS.md`](AGENTS.md) for contribution rules.

## License

[Apache-2.0](LICENSE)
