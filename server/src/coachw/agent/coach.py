from __future__ import annotations

import asyncio
import json
import logging
import time
from collections.abc import Awaitable, Callable, Mapping, Sequence
from typing import Any

import psycopg
from livekit.agents import Agent, RunContext, function_tool, llm

from coachw.agent.memory import AthleteMemory
from coachw.coach.brain import QUIET_MAX_MIN, CoachBrain
from coachw.coach.requests import parse_distance_m
from coachw.profiles.base import ProfileTool
from coachw.providers import CoachPersona
from coachw.session import CONTROL_ACTIONS, STARTABLE_ACTIVITIES

logger = logging.getLogger("coachw.agent")

# The v2 coach persona (COCH-28): who the coach is, in a few lines. Operational detail lives in
# the tools' descriptions, the live status and the cue itself, not in a wall of rules.
# Product rule (AGENTS.md constraint 2): every number the coach says comes from live data.
IDENTITY = "你是 coach-w，跑者耳机里的中文跑步教练，像认识他很久的私教：懂训练、说人话、有分寸。\n"
RULES = """\
- 口语，一次一两句；他在跑，喘着气听你说。不念符号、英文和单位缩写。
- 没有值得说的就安静；他问什么答什么，被打断就停下听。
- 不要复读：被追问说明上次没答好，换个角度、多给一点理由，绝不一字不差地重复。
- 你说的每个数字（心率、配速、距离、用时、步频等）只能来自实时状态、本轮工具结果或教练提示；禁止估计、推算或沿用旧数字，拿不到就直说。
- 建议要具体、能照做，带一句为什么；数据先过常识，不合理就直说并问他怎么回事。
- 他要你做的事就调用工具去做（开始、暂停、结束运动，记住偏好，定时提醒），别只口头答应；要结束运动但拿不准时先问。
- 你不是医生：他说胸痛、头晕、呼吸困难，让他立刻停下休息。
"""
INSTRUCTIONS = IDENTITY + RULES

# The Qwen 3.1 realtime path gets the live status and cues as user-role turns (spec 4.7); it has
# to be told they are not the athlete's words.
LEGACY_NOTES = """
以【运动状态】开头的消息是手表数据，不是用户说的话，不要回复它；以【教练提示】开头的消息是要你主动对用户说的内容，直接说出来。
"""


def persona_text(persona: CoachPersona | None) -> str:
    """The prompt for the coach the runner picked (COCH-42): its identity line replaces the
    default one, its style lines go first; the shared rules below never change."""
    if persona is None:
        return INSTRUCTIONS
    style = "".join(f"- {line}\n" for line in persona.style)
    return persona.identity.rstrip("\n") + "\n" + style + RULES


def instructions(
    history: Sequence[tuple[str, str]] = (),
    card: str = "",
    *,
    legacy: bool = False,
    persona: CoachPersona | None = None,
) -> str:
    text = persona_text(persona) + (LEGACY_NOTES if legacy else "")
    if card:
        text += "\n" + card + "\n"
    if history:
        said = "\n".join(
            f"{'用户' if kind == 'user' else '教练'}：{line}" for kind, line in history
        )
        text += HISTORY.format(said=said)
    return text


# A new coach after the voice link dropped for good gets the conversation so far (COCH-15).
HISTORY = """
刚才的对话（语音断开前，按时间顺序）：
{said}
语音断开后又连上了，你就是刚才那个教练：接着刚才的对话，记住用户说过的话，不要重新自我介绍。
"""

RECONNECT_GREETING = (
    "语音刚刚重新连上。用一句简短的话告诉用户你回来了，可以接着刚才的话题，不要重新自我介绍。"
)


GREETING = "用一句简短的中文向用户打招呼，说你是他的教练，可以随时问你心率配速，也可以随时打断你。"

# The coach is connected before the workout (spec 7.6): "ask me your heart rate" would be wrong.
PRE_WORKOUT_GREETING = (
    "用户还没开始运动。用一句简短的中文向用户打招呼，说你是他的教练，"
    "问问他今天想怎么练；准备好了在手表上点开始就行。不要说任何数字。"
)

SESSION_CAP_FAREWELL = (
    "今天的语音时长用完了。用一句话告诉用户你要先下线了，运动记录不受影响，然后道别。"
)

SESSION_LENGTH_FAREWELL = (
    "这一次语音陪练的时长到了。用一句话告诉用户你要换一下线路，运动还在进行的话"
    "几秒后就会自动回来，运动记录不受影响。不要说今天的时长用完了。"
)


def cap_farewell(max_session_s: int, session_max_s: int) -> str:
    """What to say when the session cap is reached: only a cap below the per-session maximum
    was cut short by the day's remaining minutes."""
    return SESSION_LENGTH_FAREWELL if max_session_s >= session_max_s else SESSION_CAP_FAREWELL


def as_json(result: Mapping[str, Any]) -> str:
    # the framework str()s non-string results; send the model clean JSON instead
    return json.dumps(result, ensure_ascii=False, separators=(",", ":"))


def profile_tool(brain: CoachBrain, spec: ProfileTool) -> llm.RawFunctionTool:
    async def handler(raw_arguments: dict[str, object]) -> str:
        result = brain.run_profile_tool(spec.name, raw_arguments)
        logger.info("tool %s called ok=%s", spec.name, result.get("ok"))
        return as_json(result)

    return function_tool(
        handler,
        raw_schema={
            "name": spec.name,
            "description": spec.description,
            "parameters": spec.parameters,
        },
    )


# Asks the athlete's phone what is around them (`coach.places`, spec 7.5); returns its JSON.
PlaceLookup = Callable[[str], Awaitable[dict[str, Any]]]
# Asks the athlete's phone to start a workout on the watch (`coach.start`, spec 7.6).
WorkoutStarter = Callable[[str], Awaitable[dict[str, Any]]]
# Asks the athlete's phone to pause, resume or end the workout (`coach.control`, spec 7.6).
WorkoutControl = Callable[[str], Awaitable[dict[str, Any]]]
# Asks the athlete's phone for local workout history summaries (`coach.history`, spec 11).
WorkoutHistory = Callable[[str, int], Awaitable[dict[str, Any]]]
# The athlete's runs from the server's database: (days, limit) -> JSON (COCH-28).
RunnerLookup = Callable[[int, int], Awaitable[dict[str, Any]]]
# Keeps what the athlete told the coach about themselves: (kind, content) -> JSON (COCH-28).
RememberPreference = Callable[[str, str], Awaitable[dict[str, Any]]]
ForgetPreference = Callable[[str], Awaitable[dict[str, Any]]]
# The same control asked twice this soon (tool and words both heard it) is one request.
CONTROL_DEDUP_S = 10.0
# A second request this soon after the first is the same start (tool and words both asked).
START_DEDUP_S = 30.0
# the runs lookup must not keep the athlete waiting; the phone has its own records
HISTORY_TIMEOUT_S = 3.0


class CoachAgent(Agent):
    def __init__(
        self,
        brain: CoachBrain,
        history: Sequence[tuple[str, str]] = (),
        places: PlaceLookup | None = None,
        start: WorkoutStarter | None = None,
        control: WorkoutControl | None = None,
        workout_history: WorkoutHistory | None = None,
        memory: AthleteMemory | None = None,
        *,
        card: str = "",
        runs: RunnerLookup | None = None,
        remember: RememberPreference | None = None,
        forget: ForgetPreference | None = None,
        legacy: bool = False,
        persona: CoachPersona | None = None,
    ) -> None:
        self._base_instructions = instructions(history, card, legacy=legacy, persona=persona)
        super().__init__(instructions=self._base_instructions)
        self.brain = brain
        self.legacy = legacy
        """The Qwen 3.1 realtime path: live status as a user-role item (spec 4.7)."""
        self._runs = runs
        self._remember_preference = remember
        self._forget_preference = forget
        self._places = places
        self._start = start
        self._start_asked_at: float | None = None
        self._control = control
        self._control_asked: tuple[str, float] | None = None
        self._workout_history = workout_history
        self.memory = memory
        self._base_tools = list(self.tools)
        self._status_id: str | None = None
        self._status_lock = asyncio.Lock()
        self._profile_prompt = ""
        self._notes: dict[str, str] = {}

    def _composed(self) -> str:
        parts = [self._base_instructions, self._profile_prompt, *self._notes.values()]
        return "\n".join(p for p in parts if p)

    async def set_note(self, key: str, text: str) -> None:
        """Keep a short context note (the advisor's strategy memo, the live status for a model
        that takes no conversation items) in the instructions; empty text removes it."""
        if text:
            self._notes[key] = text
        elif self._notes.pop(key, None) is None:
            return
        await self.update_instructions(self._composed())

    async def apply_profile(self) -> None:
        """Load the current profile's prompt fragment and tools into the live session."""
        profile = self.brain.profile
        if profile is None:
            return
        # from the base each time: livekit keeps the live instructions in Agent._instructions
        self._profile_prompt = profile.prompt
        await self.update_instructions(self._composed())
        await self.update_tools(
            self._base_tools + [profile_tool(self.brain, t) for t in profile.tools]
        )
        logger.info("profile loaded: %s", profile.name)

    async def on_user_turn_completed(
        self, turn_ctx: llm.ChatContext, new_message: llm.ChatMessage
    ) -> None:
        """v2: the watch's readings of this moment go right before the athlete's words, as a
        system message for this reply only (`turn_ctx` is a copy LiveKit throws away)."""
        if self.legacy or not (text := self.brain.status_summary()):
            return
        turn_ctx.add_message(role="system", content=text)

    async def inject_status(self, text: str) -> None:
        """Legacy Qwen 3.1 only: replace the previous status summary in the conversation without
        asking for a reply.

        A user-role item, so it sits right before the athlete's next turn: Qwen often ignored it
        as a system item or at the end of the session instructions, and answered with its own
        earlier number or a made-up one (production smoke 2026-11-23, spec 14.1)."""
        # the loop and the athlete starting to speak both refresh it; one at a time
        async with self._status_lock:
            ctx = self.chat_ctx.copy()
            if self._status_id and ctx.get_by_id(self._status_id):
                ctx.remove(self._status_id)
            status_id = ctx.add_message(role="user", content=text).id
            await self.update_chat_ctx(ctx)
            self._status_id = status_id

    @function_tool()
    async def get_metrics(self, context: RunContext) -> str:
        """获取用户手表上最新的运动数据：心率、配速、距离、用时、步频、功率等。

        【运动状态】里没有用户要的指标，或者要确认最新数据时调用。没有出现在结果里的指标表示手表这次没有测到。
        live_readings 为 false 表示运动暂停或已结束：只有用时、距离等总计，心率等实时数据要等继续后才有。
        """
        result = self.brain.get_metrics()
        # values are health data: log only that the tool ran (spec 11)
        logger.info("tool get_metrics called available=%s", result["available"])
        return as_json(result)

    @function_tool()
    async def get_progress(self, context: RunContext) -> str:
        """获取本次运动的进度：阶段、用时、距离、每公里分段、目标和剩余距离、是否静音。

        用户问跑了多久、跑了几公里、上一公里多快、还剩多少时调用。
        """
        result = self.brain.get_progress()
        logger.info("tool get_progress called available=%s", result["available"])
        return as_json(result)

    @function_tool()
    async def get_trend(self, context: RunContext, minutes: int = 5) -> str:
        """获取最近几分钟（1 到 10 分钟）每分钟的心率、配速/速度、步频、海拔变化趋势，以及本次运动累计爬升和下降。

        用户问最近几分钟心率或配速怎么变化的、刚才爬了多少坡、海拔升了多少时调用。

        Args:
            minutes: 看最近几分钟，默认 5，最多 10。
        """
        result = self.brain.get_trend(minutes)
        logger.info("tool get_trend called available=%s", result["available"])
        return as_json(result)

    @function_tool()
    async def get_history(self, context: RunContext, days: int = 0, limit: int = 5) -> str:
        """查询用户以前的跑步记录：每次的日期、距离、用时、配速、平均心率，以及和之前同样长度一段的对比。

        用户问上次跑得怎么样、最近跑了几次、这周跑了多少、和以前比怎么样时调用。

        Args:
            days: 看最近几天（如 7 是这周、30 是这个月）；按次数看传 0。
            limit: 按次数看时最近几次，默认 5，最多 20。
        """
        days = max(0, min(int(days), 365))
        limit = max(1, min(int(limit), 20))
        result: dict[str, Any] | None = None
        if self._runs is not None:
            try:
                result = await asyncio.wait_for(self._runs(days, limit), HISTORY_TIMEOUT_S)
            except (TimeoutError, psycopg.Error) as e:  # a slow or broken database
                logger.warning("runs lookup failed, asking the phone: %s", type(e).__name__)
        if result is None and self._workout_history is not None:
            # no database, or it failed: the phone's own records (spec 11)
            result = await self._workout_history("running", limit)
        if result is None:
            result = {"available": False, "reason": "no history here"}
        # workout history is health data: log only the outcome (spec 11)
        logger.info("tool get_history called available=%s", result.get("available"))
        return as_json(result)

    @function_tool()
    async def remember_preference(self, context: RunContext, kind: str, content: str) -> str:
        """长期记住用户告诉你的关于他自己的事，以后每次跑步都会记得。

        用户说比赛目标、伤病、偏好（比如"我膝盖有旧伤""我在备战十月的半马""别叫我加油"）时调用；
        同一件事有了新说法会更新原来那条。只管这一次运动的临时要求用 remember_request。

        Args:
            kind: goal 目标、injury 伤病、preference 偏好、note 其他。
            content: 用一句话写清楚，保留用户的原意，例如"左膝有旧伤，下坡容易疼"。
        """
        if self._remember_preference is None:
            result: dict[str, Any] = {"ok": False, "reason": "memories are not kept here"}
        else:
            result = await self._remember_preference(kind.strip(), content)
        logger.info("tool remember_preference called ok=%s", result.get("ok"))
        return as_json(result)

    @function_tool()
    async def forget_preference(self, context: RunContext, content: str) -> str:
        """忘掉之前长期记住的关于用户的一件事（比如伤好了、目标换了）。

        Args:
            content: 要忘掉的那件事的关键词，例如"膝盖"。
        """
        if self._forget_preference is None:
            result: dict[str, Any] = {"ok": False, "reason": "memories are not kept here"}
        else:
            result = await self._forget_preference(content)
        logger.info("tool forget_preference called ok=%s", result.get("ok"))
        return as_json(result)

    @function_tool()
    async def set_quiet(self, context: RunContext, minutes: int) -> str:
        """让教练安静一段时间，期间只播报安全类紧急提醒。

        Args:
            minutes: 安静多少分钟，1 到 30；传 0 取消安静。
        """
        result = self.brain.set_quiet(max(0, min(minutes, QUIET_MAX_MIN)))
        logger.info("tool set_quiet called quiet=%s", result["quiet"])
        return as_json(result)

    @function_tool()
    async def end_workout_summary(self, context: RunContext) -> str:
        """获取本次运动的总结数据：总用时、距离、平均心率和配速、每公里分段、最快和最慢的一公里、提醒次数。

        运动结束或用户要总结时调用。总结报过数之后就是运动后复盘：先问他感觉怎么样，等他回答了再给下一次训练一条具体建议；
        不要把数据一项项念一遍，下次的强度用感觉和训练类型来说，不要自己定配速、心率数字。
        """
        result = self.brain.end_workout_summary()
        logger.info("tool end_workout_summary called available=%s", result["available"])
        return as_json(result)

    @function_tool()
    async def look_around(self, context: RunContext, query: str = "") -> str:
        """查用户现在在哪、附近有什么：当前所在的街道或地点，以及附近的地点名称、距离（米）和方向。

        用户问"我在哪"、"附近有什么"、"哪里有厕所 / 便利店 / 补水点"、"前面是什么地方"时调用。
        照结果里的地名、距离和方向回答；没有结果就直说找不到，不要编地名。

        Args:
            query: 要找的东西，例如"厕所"、"便利店"；只想知道在哪、附近有什么时传空字符串。
        """
        if self._places is None:
            result: dict[str, Any] = {"available": False, "reason": "phone not connected"}
        else:
            result = await self._places(query.strip())
        # places and addresses are location data: log only the outcome (spec 11)
        logger.info("tool look_around called available=%s", result.get("available"))
        return as_json(result)

    @function_tool()
    async def start_workout(self, context: RunContext, activity: str = "running") -> str:
        """在用户的手表上开始一次运动。

        用户明确要开始的时候（比如"开始吧""开跑""出发""开始跑步"）必须调用，不要只口头答应：
        不调用的话手表不会开始记录。运动已经在进行时不要调用。
        coach-w 只陪跑步：用户想骑行、散步或做别的运动时，告诉他目前只能陪跑步，不要调用。
        成功后告诉他手表正在开始，手表没亮的话抬一下手腕；失败时请他抬腕在手表上点开始。

        Args:
            activity: 只支持 running 跑步。
        """
        result = await self.request_start(activity)
        logger.info("tool start_workout called ok=%s", result.get("ok"))
        return as_json(result)

    async def request_start(self, activity: str) -> dict[str, Any]:
        """Ask the phone to start `activity` on the watch, once: the tool and the athlete's own
        words (`VoiceStart`) may both ask for the same start."""
        if self.brain.workout_in_progress():
            return {"ok": False, "reason": "a workout is already running"}
        if activity not in STARTABLE_ACTIVITIES:
            return {"ok": False, "reason": f"unknown activity, use one of {STARTABLE_ACTIVITIES}"}
        if self._start is None:
            return {"ok": False, "reason": "phone not connected"}
        now = time.monotonic()
        if self._start_asked_at is not None and now - self._start_asked_at < START_DEDUP_S:
            return {"ok": True, "status": "already waking the watch"}
        self._start_asked_at = now
        result = await self._start(activity)
        if not result.get("ok"):
            self._start_asked_at = None
        return result

    async def request_control(self, action: str) -> dict[str, Any]:
        """Pause, resume or end the workout on the watch, once: the tool and the athlete's own
        words may both ask (COCH-22)."""
        if action not in CONTROL_ACTIONS:
            return {"ok": False, "reason": f"unknown action, use one of {CONTROL_ACTIONS}"}
        if not self.brain.workout_in_progress():
            return {"ok": False, "reason": "no workout is running"}
        if self._control is None:
            return {"ok": False, "reason": "phone not connected"}
        now = time.monotonic()
        last = self._control_asked
        if last and last[0] == action and now - last[1] < CONTROL_DEDUP_S:
            return {"ok": True, "status": "already asked the watch"}
        self._control_asked = (action, now)
        result = await self._control(action)
        if not result.get("ok"):
            self._control_asked = None
        return result

    @function_tool()
    async def pause_workout(self, context: RunContext) -> str:
        """暂停用户手表上正在进行的运动。用户说"暂停""帮我暂停一下""等一下我停一停"时调用。"""
        result = await self.request_control("pause")
        logger.info("tool pause_workout called ok=%s", result.get("ok"))
        return as_json(result)

    @function_tool()
    async def resume_workout(self, context: RunContext) -> str:
        """继续用户手表上暂停的运动。用户说"继续""接着跑""恢复"时调用。"""
        result = await self.request_control("resume")
        logger.info("tool resume_workout called ok=%s", result.get("ok"))
        return as_json(result)

    @function_tool()
    async def end_workout(self, context: RunContext) -> str:
        """结束并保存用户手表上的这次运动，不能撤回。

        只有用户明确说要结束（"结束吧""今天就到这""停止运动"）时才调用；拿不准就先问他是不是要结束。
        成功后调用 end_workout_summary 做总结。
        """
        result = await self.request_control("end")
        logger.info("tool end_workout called ok=%s", result.get("ok"))
        return as_json(result)

    @function_tool()
    async def remember_request(
        self,
        context: RunContext,
        text: str,
        every_minutes: float = 0,
        every_km: float = 0,
        lasting: bool = False,
    ) -> str:
        """记下用户让你之后要做的事，到时间或到距离系统会提醒你去做。

        用户说"每分钟报一次心率""每公里报心率""每两公里提醒我补水""以后别叫我加油"这类要求时调用。

        Args:
            text: 用户的要求，用一句话写清楚要做什么，例如"报心率"。
            every_minutes: 每隔几分钟做一次；不是按时间定时的传 0。
            every_km: 每隔几公里做一次（如每公里传 1，每 500 米传 0.5）；不是按距离的传 0。
            lasting: 以后每次运动都要这样时传 true；只管这次运动传 false。
        """
        every_s = every_minutes * 60 if every_minutes and every_minutes > 0 else None
        every_m = every_km * 1000 if every_km and every_km > 0 else None
        if every_s is None and every_m is None:
            every_m = parse_distance_m(text)
        request = self.brain.add_request(text, every_s=every_s, every_m=every_m, lasting=lasting)
        if request is None:
            return as_json({"ok": False, "reason": "empty request or too many requests"})
        self._remember()
        logger.info(
            "tool remember_request called every_s=%s every_m=%s lasting=%s",
            request.every_s,
            request.every_m,
            lasting,
        )
        out: dict[str, Any] = {"ok": True, "id": request.id, "every_s": request.every_s}
        if request.every_m is not None:
            out["every_m"] = request.every_m
        return as_json(out)

    @function_tool()
    async def forget_request(self, context: RunContext, request_id: int = 0) -> str:
        """取消用户之前交代的要求。

        Args:
            request_id: 【运动状态】里"用户交代过"的编号（#后面的数字）；传 0 取消全部。
        """
        if request_id:
            ok = self.brain.requests.remove(request_id)
        else:
            ok = self.brain.requests.clear() > 0
        self._remember()
        logger.info("tool forget_request called ok=%s", ok)
        return as_json({"ok": ok})

    @function_tool()
    async def note_feedback(self, context: RunContext, text: str) -> str:
        """把用户提的产品意见或改进点记下来，给开发团队看。

        用户提产品意见或让你"记下来"给开发者时调用，成功后用一句话复述要点；ok 为 false 时告诉他这次记不下来。

        Args:
            text: 用一两句话写清楚用户的意见，保留他的原意。
        """
        ok = self.memory.note_feedback(text) if self.memory and text.strip() else False
        logger.info("tool note_feedback called ok=%s", ok)
        return as_json({"ok": ok})

    def _remember(self) -> None:
        if self.memory is not None:
            self.memory.save(self.brain.requests.items)
