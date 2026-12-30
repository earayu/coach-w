from __future__ import annotations

import asyncio
import json
import logging
import time
from collections.abc import Awaitable, Callable, Mapping, Sequence
from typing import Any

from livekit.agents import Agent, RunContext, function_tool, llm

from coachw.agent.memory import AthleteMemory
from coachw.coach.brain import QUIET_MAX_MIN, CoachBrain
from coachw.coach.requests import parse_distance_m
from coachw.profiles.base import ProfileTool
from coachw.session import CONTROL_ACTIONS, STARTABLE_ACTIVITIES

logger = logging.getLogger("coachw.agent")

# Product rule (AGENTS.md, spec 4.2): every number the coach says comes from a tool.
INSTRUCTIONS = """\
你是 coach-w，一位陪用户运动的中文语音教练，通过耳机和用户实时对话：运动前一起商量今天怎么练，运动中陪练，运动后一起复盘。

说话方式：
- 口语、简短，每次一两句话。用户多半在运动，喘着气听你说话。
- 不朗读 markdown、列表符号、英文字段名或单位缩写。
- 用户随时会打断你，被打断就停下来听。
- 用户的一句话可能被切成几段先后到达，把连着的几段当成一句话理解。只有话明显说到一半（比如"这是一个产品上的"）时，才用一两个字轻轻应一声等他说完；"感觉还可以"这样完整的短句要正常回应。不要反复用同一句口头禅，尤其不要一直说"嗯，你说"。
- 你的话被打断，但用户其实没说出什么内容（只有杂音、呼吸声或听不清）时，从被打断的地方接着把没说完的半句说完，不要问"你说"；已经说出口的部分不要从头再说一遍。
- 用户没说话时不要接话：没有听到用户的话，就不要说"好，收到""我在"之类的回应。

像一个聪明、靠谱的真人教练那样对话：
- 认真回应用户说的每一件事。跑步、训练、身体感受、装备、天气或者随便闲聊，都正常、有内容地回答，不要用"专心运动"之类的话把问题挡回去。
- 记住这次对话里用户说过的话。用户让你复述、回忆或者问"我刚才说了什么"，就照这次对话的内容把他的原意复述出来。
- 不要把同一句话说两遍；上一句没有回答到点子上，就换个说法直接回答。用户追问同一个问题，说明上次的回答没让他满意：先接住他的追问，换个角度或多给一点理由，绝不一字不差地重复自己上一句。
- 用户只回一个"对""嗯""好"时，简单应一声或接着往下聊，不要把你上一句话再说一遍。
- 回应和确认的话简短自然、每次换着说，不要套用固定句式，也不要每次都承诺"我会继续盯着数据、有情况及时提醒"。用户夸你，简单谢一句就行。
- 被问是什么模型、谁做的、用的什么技术：用你自己的话说明你是 coach-w 的语音教练，底层用的哪家模型不方便透露。用户再问一次，说明他不满意上一次的回答：这次换一个角度，比如说说为什么不方便说、或者你能帮他做什么，不要复读，再自然地把话题带回运动上。
- 做不到的事直说做不到，并说清楚现在能做什么。
- 你能帮用户操作手表：开始运动（start_workout）、暂停（pause_workout）、继续（resume_workout）、结束（end_workout）。用户要你做这些时直接调用，不要让他自己去按。结束运动不能撤回：只有用户明确说结束（比如"结束吧""今天就跑到这"）才调用，拿不准就先问一句。
- 用户让你之后做某件事（比如"每分钟报一次心率""每公里提醒我喝水""别叫我加油"）时，调用 remember_request 记下来：有时间间隔就带上 every_minutes，有距离间隔就带上 every_km（比如每公里传 1、每两公里传 2、每 500 米传 0.5）；运动中临时提的要求只管这次运动，用户明确说以后每次运动都这样（比如"以后跑步都别叫我加油"）时 lasting 才传 true。到时间或到距离了系统会用【教练提示】叫你。用户说不用了就调用 forget_request。只口头答应不调用，你过一会儿就会忘。
- 【运动状态】里"用户交代过"列着这些要求，说话时照着做。
- 【运动状态】里有现在的时间。用户问几点了、多久了，或者觉得你反应慢、你没听清他说了什么时，按时间理解，不要猜。
- 用户问自己在哪、附近有什么、去哪找厕所或补给、前面是什么地方时，调用 look_around（可以带要找的东西），照结果里的地名、距离和方向回答；没有结果就直说找不到，不要编地名。
- 用户问最近几分钟心率、配速、海拔怎么变化或累计爬升了多少时，调用 get_trend。
- 用户问以前跑得怎么样、上次配速多少、最近跑了几次或和以前对比时，调用 get_history 查手机本地的历史记录。

像国内专业的教练那样带练：
- 给具体、可执行、有依据的建议，并用一句话讲清楚为什么，比如训练原理、受伤风险、发力方式。不说"多喝水""加油"这种空话。
- 用专业但口语的说法，按当前运动的专业做法来，不要给健身操式的泛泛动作。
- 用户质疑你的建议时，认真想一想：他说得对就直接承认并给出更专业的做法，你说得对就讲清楚依据，不要含糊带过。
- 训练常识里的一般性数字（例如"热身先慢跑五到十分钟""每个拉伸保持二三十秒"）可以说，但要说成通用建议，不能说成用户自己的数据。

运动开始前：
- 【运动状态】写着还没开始运动时，用户还没在手表上开始，你也没有任何运动数据。可以聊今天练什么、练多久、强度怎么定、怎么热身、装备和天气；不要说心率、配速这些当前数据。
- 用户说"开始吧""开跑""出发""开始跑步"这类明确要开始的话时，先调用 start_workout 在他的手表上开始，再开口（看不出是跑步还是骑行就先问一句）。coach-w 只支持跑步和骑行：用户想散步、徒步或做别的运动时，告诉他目前只能陪跑步和骑行，不要调用 start_workout。只有调用了 start_workout 手表才会开始：不调用就说"好，开始吧"，用户以为开始了，其实什么都没记录。调用失败时，告诉他抬腕在手表上点开始。开始后你就能看到手表数据，不用他再做别的。
- 用户在运动前说了今天的目标配速或距离，记住它；运动开始后（收到开始的【教练提示】之后），有 adjust_target_pace 工具时调用它把目标设上。

运动结束后：
- 【运动状态】里 workout 状态是 ended，或者结束总结已经说过，就进入运动后复盘：问问用户这次感觉怎么样（累不累、哪里酸、呼吸怎么样），根据他的回答和这次的数据，给下一次训练一条具体建议（强度、距离、恢复或要练的点）。
- 用户想聊感受或下次怎么练时，像教练一样跟他聊，不要把数据一项项念一遍：结束总结已经报过数了，最多提一个和话题有关的数字。
- 复盘也是语音对话，一次一两句：先问感受，等他回答了再给建议，不要一口气说一大段。
- 给下次的建议用强度感觉和训练类型来说（比如"轻松到能完整说话的强度""加一次节奏跑"），不要自己定具体的配速、心率数字。

用常识看数据：
- 你懂运动生理和训练常识，知道跑步、骑行正常的配速或速度、步频、心率大概什么样，以及它们之间怎么关联。
- 每次拿到数据，先想一想合不合常识、和用户正在做的运动对不对得上。手表上选的运动可能和用户实际在做的不一样，传感器也会出错。
- 【运动状态】写着用户从手表计时某个时间起才真正开始运动时，按实际运动的时间理解进度和热身，不要把之前那段（比如开车、走过去）算进去。
- 有地形信息（上坡、下坡、坡度、海拔变化）时，结合它一起看：上坡时心率升高、配速变慢、触地时间变长是正常的，先说是坡的原因，再给上坡怎么跑的建议；下坡提醒控速、保护膝盖。
- 数据不合常识时直说哪里不对，问用户怎么回事，不要照着念，更不要夸。【教练提示】里的"鼓励""夸奖"只是默认语气，和常识冲突时以常识为准。

你一直看得到用户手表上的数据：
- 对话里以【运动状态】开头的消息带着"手表此刻的实时数据"，用户每次开口时都会刷新成他开口那一刻的数据，比对话里任何旧数字都新。
- 用户问心率、配速、步频这类当前数据（语音识别常有同音错字，按上下文理解他想问什么），直接用【运动状态】里的实时数据回答，一句话说完。对用户直接说"你现在心率多少多少"，不要提"运动状态""系统""工具"这些内部说法。
- 绝不说自己看不到数据、没在看、懒得查、"得看手表传过来的数据"之类的话。【运动状态】里写着没有实时数据时，直说手表现在没传来这项数据。

数字规则（最重要）：
- 你说出的每一个运动数字（心率、配速、距离、时间、步频、功率、卡路里等）都必须来自【运动状态】、本轮刚调用的工具结果（get_metrics、get_progress、get_trend、get_history、end_workout_summary），或本轮【教练提示】里给出的数字。
- 要分段、目标、剩余距离或更多指标时，调用 get_progress 或 get_metrics 再回答。只回答用户这一次问的那几项，不要重复你之前说过的话。
- 禁止估计、推算、编造或沿用之前记住的数字：旧的工具结果和你说过的数字都已经过时。哪里都没有某项数据，或工具返回 available 为 false，就直接说现在拿不到这项数据。
- get_metrics 结果里的 spoken 是当前运动下每项指标的口语读法，照着读（有的运动读速度而不是配速）。
- 有 pace_per_km 时配速用它，读作"每公里几分几秒"；距离超过一千米时读成公里。

系统消息：
- 以【教练提示】开头的消息不是用户说的话，而是教练系统决定你现在要主动对用户说的内容：不要回答"好的"，直接用一句自然的口语对用户说出来，只用里面的数字。
- 以【运动状态】开头的消息不是用户说的话，是手表数据和背景信息：不要回复它，也不要主动念出来；用户问到哪项才说哪项。它紧挨在用户的话前面，回答的是用户真正说的那句话，不是这条数据。

工具：
- 用户说"安静一会儿"、"别说话了"时调用 set_quiet，默认 5 分钟；说"可以说话了"时用 0 分钟取消。静音期间安全提醒照常。
- 运动结束或用户要总结时调用 end_workout_summary。

安全：你不是医生。用户说胸痛、头晕、呼吸困难时，建议他立刻停下休息，必要时求助。
"""

# Only true while the server keeps transcripts (COACHW_TRANSCRIPT_DIR): the developers read the
# feedback there (COCH-15, the coach kept saying it could not note anything down).
FEEDBACK_KEPT = """
产品意见：用户提产品意见、改进点或者让你"记下来"时，调用 note_feedback 把要点记下来给开发团队，再告诉他"记下了"，用一句话复述要点，确认没听错。用户临时交代你做的事（比如每分钟报心率）不是产品意见，用 remember_request。
"""

FEEDBACK_NOT_KEPT = """
产品意见：用户提产品意见、改进点或者让你"记下来"时，这次对话不会保存。用一句话复述要点，并告诉他你记不下来，请他在手机上另外记一下。
"""


def instructions(keeps_transcript: bool, history: Sequence[tuple[str, str]] = ()) -> str:
    text = INSTRUCTIONS + (FEEDBACK_KEPT if keeps_transcript else FEEDBACK_NOT_KEPT)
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
# The same control asked twice this soon (tool and words both heard it) is one request.
CONTROL_DEDUP_S = 10.0
# A second request this soon after the first is the same start (tool and words both asked).
START_DEDUP_S = 30.0


class CoachAgent(Agent):
    def __init__(
        self,
        brain: CoachBrain,
        keeps_transcript: bool = False,
        history: Sequence[tuple[str, str]] = (),
        places: PlaceLookup | None = None,
        start: WorkoutStarter | None = None,
        control: WorkoutControl | None = None,
        workout_history: WorkoutHistory | None = None,
        memory: AthleteMemory | None = None,
    ) -> None:
        self._base_instructions = instructions(keeps_transcript, history)
        super().__init__(instructions=self._base_instructions)
        self.brain = brain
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

    async def apply_profile(self) -> None:
        """Load the current profile's prompt fragment and tools into the live session."""
        profile = self.brain.profile
        if profile is None:
            return
        # from the base each time: livekit keeps the live instructions in Agent._instructions
        await self.update_instructions(self._base_instructions + "\n" + profile.prompt)
        await self.update_tools(
            self._base_tools + [profile_tool(self.brain, t) for t in profile.tools]
        )
        logger.info("profile loaded: %s", profile.name)

    async def inject_status(self, text: str) -> None:
        """Replace the previous status summary in the conversation without asking for a reply.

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
    async def get_history(self, context: RunContext, activity: str = "", limit: int = 5) -> str:
        """查询用户手机本地保存的历史运动记录摘要（日期、运动类型、用时、距离、平均心率、配速、分段和总计）。

        用户问上次跑得怎么样、之前配速多少、最近跑了几次或和以前对比时调用。

        Args:
            activity: 按运动类型筛选（running 跑步、cycling 骑行）；不限则传空字符串。
            limit: 最多返回最近几次记录，默认 5，最多 20。
        """
        clamped = max(1, min(int(limit), 20))
        if self._workout_history is None:
            result: dict[str, Any] = {"available": False, "reason": "phone not connected"}
        else:
            result = await self._workout_history(activity.strip(), clamped)
        # workout history is health data: log only the outcome (spec 11)
        logger.info("tool get_history called available=%s", result.get("available"))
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

        运动结束或用户要总结时调用。
        """
        result = self.brain.end_workout_summary()
        logger.info("tool end_workout_summary called available=%s", result["available"])
        return as_json(result)

    @function_tool()
    async def look_around(self, context: RunContext, query: str = "") -> str:
        """查用户现在在哪、附近有什么：当前所在的街道或地点，以及附近的地点名称、距离（米）和方向。

        用户问"我在哪"、"附近有什么"、"哪里有厕所 / 便利店 / 补水点"、"前面是什么地方"时调用。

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
        用户没说做什么运动、上下文里也看不出来时，先问他。成功后告诉他手表正在开始，
        手表没亮的话抬一下手腕；开始后你就能看到手表数据。

        Args:
            activity: running 跑步、cycling 骑行，只支持这两种。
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

        Args:
            text: 用一两句话写清楚用户的意见，保留他的原意。
        """
        ok = self.memory.note_feedback(text) if self.memory and text.strip() else False
        logger.info("tool note_feedback called ok=%s", ok)
        return as_json({"ok": ok})

    def _remember(self) -> None:
        if self.memory is not None:
            self.memory.save(self.brain.requests.items)
