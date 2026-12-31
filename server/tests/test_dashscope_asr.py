"""DashScope realtime ASR: server events -> LiveKit speech events, and the stream (COCH-28)."""

import asyncio
import base64
import json
import logging
import struct

import aiohttp
import pytest
from livekit import rtc
from livekit.agents import APIConnectionError, APIConnectOptions, APIStatusError, stt

from coachw.providers.dashscope_asr import (
    SAMPLE_RATE,
    SILENCE_WARN_CHUNKS,
    STT,
    ASROptions,
    TranscriptEvents,
    audio_append,
    pcm16_peak,
    session_update,
)

E = stt.SpeechEventType


def ev(kind: str, **fields) -> str:
    return json.dumps({"type": kind, **fields}, ensure_ascii=False)


def kinds(events):
    return [e.type for e in events]


def test_session_update_asks_for_chinese_with_server_vad():
    msg = json.loads(session_update(ASROptions(api_key="k", silence_ms=500)))
    assert msg["type"] == "session.update"
    assert msg["session"]["sample_rate"] == SAMPLE_RATE == 16000
    assert msg["session"]["turn_detection"] == {"type": "server_vad", "silence_duration_ms": 500}
    assert msg["session"]["input_audio_transcription"] == {"language": "zh"}
    # every client event carries its own id
    appended = json.loads(audio_append(b"\x00\x00"))
    ids = {msg["event_id"], appended["event_id"], json.loads(audio_append(b""))["event_id"]}
    assert len(ids) == 3 and all(len(i) == 32 for i in ids)


def test_a_sentence_starts_grows_and_ends():
    t = TranscriptEvents("zh")
    assert kinds(t.on_message(ev("input_audio_buffer.speech_started"))) == [E.START_OF_SPEECH]
    interim = t.on_message(
        ev("conversation.item.input_audio_transcription.text", text="我现在", stash="心率")
    )
    assert kinds(interim) == [E.INTERIM_TRANSCRIPT]
    assert interim[0].alternatives[0].text == "我现在心率"
    final = t.on_message(
        ev("conversation.item.input_audio_transcription.completed", transcript=" 我现在心率多少 ")
    )
    assert kinds(final) == [E.FINAL_TRANSCRIPT, E.END_OF_SPEECH]
    assert final[0].alternatives[0].text == "我现在心率多少"
    assert final[0].alternatives[0].language == "zh"


def test_a_transcript_without_speech_started_still_starts_once():
    t = TranscriptEvents("zh")
    first = t.on_message(ev("conversation.item.input_audio_transcription.text", text="好"))
    assert kinds(first) == [E.START_OF_SPEECH, E.INTERIM_TRANSCRIPT]
    again = t.on_message(ev("conversation.item.input_audio_transcription.text", text="好的"))
    assert kinds(again) == [E.INTERIM_TRANSCRIPT]


def test_noise_is_not_a_sentence():
    t = TranscriptEvents("zh")
    assert t.on_message(ev("conversation.item.input_audio_transcription.text", text="")) == []
    t.on_message(ev("input_audio_buffer.speech_started"))
    done = t.on_message(ev("conversation.item.input_audio_transcription.completed", transcript=""))
    assert kinds(done) == [E.END_OF_SPEECH]
    assert t.on_message(ev("session.updated")) == []


def test_a_server_error_raises():
    with pytest.raises(APIStatusError, match="InvalidApiKey"):
        TranscriptEvents("zh").on_message(
            ev("error", error={"code": "InvalidApiKey", "message": "bad key"})
        )


class FakeWS:
    def __init__(self) -> None:
        self.sent: list[dict] = []
        self.closed = False
        self.inbox: asyncio.Queue[aiohttp.WSMessage] = asyncio.Queue()

    async def send_str(self, raw: str) -> None:
        msg = json.loads(raw)
        self.sent.append(msg)
        appended = sum(1 for m in self.sent if m["type"] == "input_audio_buffer.append")
        if appended == 3:  # a sentence's worth of audio heard
            for data in (
                ev("input_audio_buffer.speech_started"),
                ev("conversation.item.input_audio_transcription.completed", transcript="开始吧"),
            ):
                self.inbox.put_nowait(aiohttp.WSMessage(aiohttp.WSMsgType.TEXT, data, None))

    async def receive(self) -> aiohttp.WSMessage:
        return await self.inbox.get()

    async def close(self) -> None:
        self.closed = True


def test_the_stream_sends_100ms_chunks_and_emits_the_transcript():
    async def main():
        ws = FakeWS()

        async def connect(timeout):
            return ws

        recognizer = STT(ASROptions(api_key="k"), connect=connect)
        stream = recognizer.stream(conn_options=APIConnectOptions(max_retry=0))
        silence = b"\x00\x00" * (SAMPLE_RATE // 20)  # 50 ms
        for _ in range(6):
            stream.push_frame(rtc.AudioFrame(silence, SAMPLE_RATE, 1, SAMPLE_RATE // 20))
        events = []
        async for e in stream:
            events.append(e)
            if e.type is E.END_OF_SPEECH:
                break
        await stream.aclose()
        assert ws.sent[0]["type"] == "session.update"
        chunks = [base64.b64decode(m["audio"]) for m in ws.sent[1:]]
        assert len(chunks) == 3 and all(len(c) == SAMPLE_RATE // 10 * 2 for c in chunks)
        final = [e for e in events if e.type is E.FINAL_TRANSCRIPT]
        assert final[0].alternatives[0].text == "开始吧"
        assert ws.closed

    asyncio.run(main())


def speak(stream, ms: int = 300) -> None:
    silence = b"\x00\x00" * (SAMPLE_RATE // 20)  # 50 ms
    for _ in range(ms // 50):
        stream.push_frame(rtc.AudioFrame(silence, SAMPLE_RATE, 1, SAMPLE_RATE // 20))


async def final_text(stream) -> str:
    async for e in stream:
        if e.type is E.FINAL_TRANSCRIPT:
            return e.alternatives[0].text
    raise AssertionError("no transcript")


@pytest.mark.parametrize(
    "error",
    [TimeoutError(), aiohttp.ClientConnectionError("refused")],
    ids=["handshake-timeout", "transport"],
)
def test_a_failed_connect_is_retried_by_livekit(error):
    async def main():
        ws, attempts = FakeWS(), []

        async def connect(timeout):
            attempts.append(timeout)
            if len(attempts) == 1:
                raise error
            return ws

        recognizer = STT(ASROptions(api_key="k"), connect=connect)
        stream = recognizer.stream(conn_options=APIConnectOptions(max_retry=1, retry_interval=0))
        speak(stream)
        assert await final_text(stream) == "开始吧"
        await stream.aclose()
        assert len(attempts) == 2

    asyncio.run(main())


def test_a_socket_breaking_mid_stream_is_a_connection_error():
    async def main():
        class Broken(FakeWS):
            async def send_str(self, raw: str) -> None:
                if json.loads(raw)["type"] == "input_audio_buffer.append":
                    raise aiohttp.ClientConnectionResetError("reset")
                await super().send_str(raw)

        async def connect(timeout):
            return Broken()

        recognizer = STT(ASROptions(api_key="k"), connect=connect)
        stream = recognizer.stream(conn_options=APIConnectOptions(max_retry=0))
        speak(stream)
        with pytest.raises(APIConnectionError, match="ClientConnectionResetError"):
            await final_text(stream)
        await stream.aclose()

    asyncio.run(main())


def test_pcm16_peak_measures_silence_and_speech():
    assert pcm16_peak(b"") == 0
    assert pcm16_peak(b"\x00\x00" * 160) == 0
    assert pcm16_peak(struct.pack("<3h", -500, 1200, -32768)) == 32768


def test_48khz_audio_frames_are_resampled_to_16khz_100ms_chunks():
    async def main():
        ws = FakeWS()

        async def connect(timeout):
            return ws

        recognizer = STT(ASROptions(api_key="k"), connect=connect)
        stream = recognizer.stream(conn_options=APIConnectOptions(max_retry=0))
        # iOS LiveKit sends 48 kHz mono 20 ms frames (960 samples each)
        samples_20ms = 48000 // 50
        tone = struct.pack(f"<{samples_20ms}h", *([2000] * samples_20ms))
        for _ in range(18):  # 360 ms -> >= 3 chunks of 100 ms at 16 kHz
            stream.push_frame(rtc.AudioFrame(tone, 48000, 1, samples_20ms))
        assert await final_text(stream) == "开始吧"
        await stream.aclose()
        chunks = [base64.b64decode(m["audio"]) for m in ws.sent[1:]]
        assert len(chunks) >= 3
        assert all(len(c) == SAMPLE_RATE // 10 * 2 for c in chunks)
        assert any(pcm16_peak(c) > 0 for c in chunks)

    asyncio.run(main())


def test_pure_digital_silence_logs_a_warning_once(caplog):
    async def main():
        class SilentWS(FakeWS):
            async def send_str(self, raw: str) -> None:
                msg = json.loads(raw)
                self.sent.append(msg)
                appended = sum(1 for m in self.sent if m["type"] == "input_audio_buffer.append")
                if appended == SILENCE_WARN_CHUNKS + 2:
                    self.inbox.put_nowait(
                        aiohttp.WSMessage(
                            aiohttp.WSMsgType.TEXT,
                            ev(
                                "conversation.item.input_audio_transcription.completed",
                                transcript="测试语音",
                            ),
                            None,
                        )
                    )

        ws = SilentWS()

        async def connect(timeout):
            return ws

        recognizer = STT(ASROptions(api_key="k"), connect=connect)
        stream = recognizer.stream(conn_options=APIConnectOptions(max_retry=0))
        silence = b"\x00\x00" * (SAMPLE_RATE // 10)  # 100 ms
        for _ in range(SILENCE_WARN_CHUNKS + 2):
            stream.push_frame(rtc.AudioFrame(silence, SAMPLE_RATE, 1, SAMPLE_RATE // 10))
        assert await final_text(stream) == "测试语音"
        await stream.aclose()

    with caplog.at_level(logging.INFO, logger="coachw.agent"):
        asyncio.run(main())
    warnings = [r.message for r in caplog.records if "pure digital silence" in r.message]
    assert len(warnings) == 1
    assert "asr final transcript chars=4" in caplog.text
    # spec 11: never log spoken words
    assert "测试语音" not in caplog.text
