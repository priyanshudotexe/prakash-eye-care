"""Live speech for one call: microphone -> Pipecat -> Sarvam -> Call -> Sarvam -> speaker.

Only this file knows about audio. The words go through the same Call rules as typing.
"""
import asyncio
import json
import logging
import os
from collections import deque
from typing import Callable

import aiohttp
import numpy as np
from fastapi import WebSocket
from pipecat.audio.vad.silero import SileroVADAnalyzer
from pipecat.audio.vad.vad_analyzer import VADParams, VADState
from pipecat.frames.frames import (BotStartedSpeakingFrame, BotStoppedSpeakingFrame, EndWorkerFrame,
                                   ErrorFrame, Frame, InputAudioRawFrame, InterruptionFrame, OutputAudioRawFrame,
                                   OutputTransportMessageUrgentFrame, StartFrame, TranscriptionFrame,
                                   TTSAudioRawFrame, TTSSpeakFrame, VADUserStartedSpeakingFrame,
                                   VADUserStoppedSpeakingFrame)
from pipecat.pipeline.pipeline import Pipeline
from pipecat.pipeline.worker import PipelineParams, PipelineWorker
from pipecat.processors.audio.vad_processor import VADProcessor
from pipecat.processors.frame_processor import FrameDirection, FrameProcessor
from pipecat.serializers.base_serializer import FrameSerializer
from pipecat.services.sarvam.stt import SarvamHttpSTTService
from pipecat.services.settings import TTSSettings
from pipecat.services.tts_service import TTSService
from pipecat.transcriptions.language import Language
from pipecat.transports.websocket.fastapi import FastAPIWebsocketParams, FastAPIWebsocketTransport
from pipecat.utils.time import time_now_iso8601
from pipecat.workers.runner import WorkerRunner

from . import safety
from .conversation import Call
from .words import yes_no

log = logging.getLogger("uvicorn.error")

MIC_RATE, SPEAKER_RATE = 16000, 24000
DEFAULT_VOICE = "kavya_hi_conversational"
PAUSE_SECS = 0.9        # how long a pause ends a sentence; elderly callers speak slowly
NOISE_SECS = 1.5        # interrupted, but no words came: carry on speaking
LONG_SECS = 12.0        # unbroken voice with no words yet, such as a television: stop waiting
HEAR_LEVEL = 300        # loudness (RMS of 16-bit audio) below which a voice is treated as far away
STOP_LEVEL = 600        # the agent stops only for a voice at least this loud ...
STOP_SECS = 0.45        # ... that has gone on this long, almost without a break
SILENCE_SECS = 9.0      # no words for this long after the agent stops


class CallerVAD(SileroVADAnalyzer):
    """Voice detection that ignores far-away voices and knows real speech from a blip."""

    def __init__(self):
        super().__init__(params=VADParams(stop_secs=PAUSE_SECS, min_volume=0))
        self.levels, self.voiced = deque(maxlen=4), deque(maxlen=20)   # 32 ms each
        self.sustained, self.loudest = False, 0

    def voice_confidence(self, buffer) -> float:
        confidence = float(np.ravel(super().voice_confidence(buffer))[0])
        samples = np.frombuffer(buffer, np.int16).astype(float)
        self.levels.append(float(np.sqrt(np.mean(samples ** 2))))
        level = max(self.levels)
        if level < HEAR_LEVEL:
            confidence = 0.0
        voiced = confidence >= self.params.confidence
        self.voiced.append(voiced and level >= STOP_LEVEL)
        if voiced:
            self.loudest = max(self.loudest, int(level))
        if sum(self.voiced) * 0.032 >= STOP_SECS - 0.01:
            self.sustained = True
        return confidence

    def _run_analyzer(self, buffer: bytes) -> VADState:
        state = super()._run_analyzer(buffer)
        if state == VADState.QUIET:
            self.sustained, self.loudest = False, 0
            self.voiced.clear()
        return state


class SarvamStreamTTS(TTSService):
    """Speaks through Sarvam's HTTP streaming API, one request per reply.

    Pipecat's own WebSocket service reconnects on every interruption, which kept the agent
    talking for 2 seconds or more after the caller began. Here, stopping just drops the request.
    """

    def __init__(self, api_key: str, voice: str):
        self.model = "bulbul:v4-flash" if "_" in voice else "bulbul:v3"
        super().__init__(sample_rate=SPEAKER_RATE, push_start_frame=True, push_stop_frames=True,
                         settings=TTSSettings(model=self.model, voice=voice, language="hi-IN"))
        self.api_key, self.voice, self.session = api_key, voice, None

    async def run_tts(self, text: str, context_id: str):
        self.session = self.session or aiohttp.ClientSession(
            timeout=aiohttp.ClientTimeout(total=60, sock_read=10))
        body = {"text": text, "target_language_code": "hi-IN", "speaker": self.voice,
                "model": self.model, "pace": 0.9, "temperature": 0.3,
                "speech_sample_rate": SPEAKER_RATE, "output_audio_codec": "linear16"}
        try:
            async with self.session.post("https://api.sarvam.ai/text-to-speech/stream", json=body,
                                         headers={"api-subscription-key": self.api_key}) as response:
                if response.status != 200:
                    yield ErrorFrame(error=f"Sarvam speech error {response.status}")
                    return
                held = b""
                async for chunk in response.content.iter_chunked(4800):
                    held += chunk
                    whole = len(held) // 2 * 2      # never split a 16-bit sample
                    if whole:
                        yield TTSAudioRawFrame(held[:whole], SPEAKER_RATE, 1, context_id=context_id)
                    held = held[whole:]
        except (aiohttp.ClientError, asyncio.TimeoutError) as error:
            yield ErrorFrame(error=f"Sarvam speech error: {type(error).__name__}")

    async def cleanup(self):
        await super().cleanup()
        if self.session:
            await self.session.close()


def sarvam(hints: list[str]):
    """Speech-to-text and text-to-speech services. Replace this to try another provider.

    hints are words to listen for, such as local village names.
    """
    key = os.environ["SARVAM_API_KEY"].strip()
    # With Hindi set, mixed English still works and place names were heard better than with
    # language detection. Sarvam takes at most 50 hints.
    stt = SarvamHttpSTTService(api_key=key, keyterms=hints[:50] or None,
                               settings=SarvamHttpSTTService.Settings(language=Language.HI_IN))
    return stt, SarvamStreamTTS(key, os.environ.get("SARVAM_VOICE", "").strip() or DEFAULT_VOICE)


def available() -> bool:
    return bool(os.environ.get("SARVAM_API_KEY", "").strip())


TYPED = "typed"


class BrowserSerializer(FrameSerializer):
    """Binary messages are 16-bit mono audio; text messages are JSON."""

    async def serialize(self, frame: Frame) -> list[str | bytes]:
        if isinstance(frame, OutputAudioRawFrame):
            return [frame.audio]
        if isinstance(frame, InterruptionFrame):
            return ['{"type":"clear"}']
        if isinstance(frame, OutputTransportMessageUrgentFrame):
            return [json.dumps(frame.message, ensure_ascii=False)]
        return []

    async def deserialize(self, data: str | bytes) -> list[Frame]:
        if isinstance(data, bytes):
            audio = data[:len(data) // 2 * 2]
            return [InputAudioRawFrame(audio=audio, sample_rate=MIC_RATE, num_channels=1)] if audio else []
        try:
            text = json.loads(data)["say"]      # typing still works during a voice call
        except (ValueError, KeyError, TypeError):
            return []
        return [TranscriptionFrame(text[:500], TYPED, time_now_iso8601())] if isinstance(text, str) else []


class CallProcessor(FrameProcessor):
    """Feeds recognised words to the Call and speaks its replies, one turn at a time."""

    def __init__(self, call: Call, snapshot: Callable[[Call, str], dict], vad: CallerVAD,
                 silence_secs=SILENCE_SECS):
        super().__init__()
        self.vad = vad
        self.call, self.snapshot, self.silence_secs = call, snapshot, silence_secs
        self.turns: asyncio.Queue = asyncio.Queue()
        self.worker = self.timer = None
        self.replying = self.audible = self.caller_speaking = self.cut_off = False
        self.sustained = self.stop_asked = False    # about the caller's latest sound
        self.resumed = False                        # this reply was already repeated after noise

    async def process_frame(self, frame: Frame, direction: FrameDirection):
        await super().process_frame(frame, direction)
        if isinstance(frame, TranscriptionFrame):
            self.turns.put_nowait(("typed" if frame.user_id == TYPED else "heard", frame.text))
            return
        await self.push_frame(frame, direction)
        if isinstance(frame, StartFrame):
            self.worker = self.create_task(self._take_turns())
            self.turns.put_nowait(("start", ""))
        elif isinstance(frame, BotStartedSpeakingFrame):
            self.audible = True
            await self._stop_timer()
        elif isinstance(frame, BotStoppedSpeakingFrame):
            if self.audible:        # otherwise it is a late notice about an earlier reply
                self.replying = self.audible = False
                await self._start_timer()
        elif isinstance(frame, InputAudioRawFrame):
            if self.caller_speaking and self.vad.sustained:
                self.sustained = True
                # After one false stop, only recognised words may stop this reply again.
                if self.replying and not self.resumed and not self.stop_asked:
                    self.stop_asked = True
                    self.turns.put_nowait(("stop", ""))
        elif isinstance(frame, VADUserStartedSpeakingFrame):
            self.caller_speaking, self.sustained = True, False
            await self._start_timer()
        elif isinstance(frame, VADUserStoppedSpeakingFrame):
            self.caller_speaking = False
            log.info("voice: sound ended, %s, agent %s", "speech" if self.sustained else "short or quiet",
                     "speaking" if self.replying else "listening")
            await self._start_timer()

    def speech_failed(self):
        self.turns.put_nowait(("failed", ""))

    async def _take_turns(self):
        while not self.call.ended:
            kind, text = await self.turns.get()
            await self._stop_timer()
            if kind == "stop":
                self.stop_asked = False
                if self.replying:
                    log.info("voice: agent stopped to listen, loudness %d", self.vad.loudest)
                    await self._stop_speaking()
                    self.cut_off = True
                await self._start_timer()
                continue
            if kind == "resume":    # a cough or noise: say the last reply again
                await self._speak(self.call.last_reply)
                self.resumed = True
                continue
            if kind == "start":
                reply = self.call.start()
            elif kind in ("heard", "typed"):
                if not text.strip() or (kind == "heard" and self._ignorable(text)):
                    await self._start_timer()
                    continue
                if self.replying:
                    await self._stop_speaking()
                await self._send({"type": "heard", "text": text})
                reply = await self.call.hear(text)
            elif kind == "silence":
                reply = self.call.silence()
            else:
                reply = self.call.speech_failed()
            await self._send({"type": "update", **self.snapshot(self.call, reply)})
            await self._speak(reply)
        await self.push_frame(EndWorkerFrame())     # after the last words are spoken

    def _ignorable(self, text) -> bool:
        """A blip while the agent talks. Speech recognition turns coughs and hums into "yes"."""
        return (self.replying and not self.sustained and not safety.screen(text)
                and yes_no(text) != "no")

    async def _speak(self, reply):
        self.replying, self.audible, self.cut_off, self.resumed = True, False, False, False
        await self.push_frame(TTSSpeakFrame(reply))

    async def _stop_speaking(self):
        self.replying = self.audible = False
        await self.broadcast_interruption()

    async def _send(self, message):
        await self.push_frame(OutputTransportMessageUrgentFrame(message=message))

    async def _start_timer(self):
        await self._stop_timer()
        if not (self.replying or self.call.ended):
            self.timer = self.create_task(self._wait_for_words())

    async def _stop_timer(self):
        timer, self.timer = self.timer, None
        if timer:
            await self.cancel_task(timer)

    async def _wait_for_words(self):
        cut_off = self.cut_off
        await asyncio.sleep(LONG_SECS if self.caller_speaking else
                            NOISE_SECS if cut_off else self.silence_secs)
        self.timer = None
        self.turns.put_nowait(("resume" if cut_off else "silence", ""))

    async def cleanup(self):
        await self._stop_timer()
        if self.worker:
            await self.cancel_task(self.worker)
            self.worker = None
        await super().cleanup()


async def run(websocket: WebSocket, call: Call, snapshot, speech=sarvam,
              silence_secs=SILENCE_SECS, hints=()):
    """Runs until either side ends the call. The WebSocket is already accepted."""
    transport = FastAPIWebsocketTransport(websocket=websocket, params=FastAPIWebsocketParams(
        audio_in_enabled=True, audio_out_enabled=True, serializer=BrowserSerializer()))
    stt, tts = speech(list(hints))
    analyzer = CallerVAD()
    processor = CallProcessor(call, snapshot, analyzer, silence_secs)
    vad = VADProcessor(vad_analyzer=analyzer)
    worker = PipelineWorker(
        Pipeline([transport.input(), vad, stt, processor, tts, transport.output()]),
        params=PipelineParams(audio_in_sample_rate=MIC_RATE, audio_out_sample_rate=SPEAKER_RATE),
        enable_rtvi=False)

    @transport.event_handler("on_client_disconnected")
    async def gone(_transport, _client):
        await worker.cancel()

    @worker.event_handler("on_pipeline_error")
    async def failed(_worker, _frame):
        processor.speech_failed()

    runner = WorkerRunner(handle_sigint=False)
    try:
        await runner.add_workers(worker)
        await runner.run()
    finally:
        call.hang_up()
