"""Live speech for one call: microphone -> Pipecat -> Sarvam -> Call -> Sarvam -> speaker.

Only this file knows about audio. The words go through the same Call rules as typing.
"""
import asyncio
import json
import os
from typing import Callable

import aiohttp
from fastapi import WebSocket
from pipecat.audio.vad.silero import SileroVADAnalyzer
from pipecat.audio.vad.vad_analyzer import VADParams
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

from .conversation import Call

MIC_RATE, SPEAKER_RATE = 16000, 24000
DEFAULT_VOICE = "kavya_hi_conversational"
PAUSE_SECS = 0.9        # how long a pause ends a sentence; elderly callers speak slowly
NOISE_SECS = 2.5        # interrupted, but no words came: carry on speaking
SILENCE_SECS = 9.0      # no words for this long after the agent stops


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
        return [TranscriptionFrame(text[:500], "", time_now_iso8601())] if isinstance(text, str) else []


class CallProcessor(FrameProcessor):
    """Feeds recognised words to the Call and speaks its replies, one turn at a time."""

    def __init__(self, call: Call, snapshot: Callable[[Call, str], dict], silence_secs=SILENCE_SECS):
        super().__init__()
        self.call, self.snapshot, self.silence_secs = call, snapshot, silence_secs
        self.turns: asyncio.Queue = asyncio.Queue()
        self.worker = self.timer = None
        self.replying = self.audible = self.caller_speaking = self.cut_off = False

    async def process_frame(self, frame: Frame, direction: FrameDirection):
        await super().process_frame(frame, direction)
        if isinstance(frame, TranscriptionFrame):
            self.turns.put_nowait(("heard", frame.text))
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
        elif isinstance(frame, VADUserStartedSpeakingFrame):
            self.caller_speaking = True
            await self._stop_timer()
            if self.replying:       # stop and listen at once
                self.turns.put_nowait(("stop", ""))
        elif isinstance(frame, VADUserStoppedSpeakingFrame):
            self.caller_speaking = False
            await self._start_timer()

    def speech_failed(self):
        self.turns.put_nowait(("failed", ""))

    async def _take_turns(self):
        while not self.call.ended:
            kind, text = await self.turns.get()
            await self._stop_timer()
            if kind == "stop":
                if self.replying:
                    await self._stop_speaking()
                    self.cut_off = True
                continue
            if kind == "resume":    # a cough or noise: say the last reply again
                await self._speak(self.call.last_reply)
                continue
            if kind == "start":
                reply = self.call.start()
            elif kind == "heard":
                if not text.strip():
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

    async def _speak(self, reply):
        self.replying, self.audible, self.cut_off = True, False, False
        await self.push_frame(TTSSpeakFrame(reply))

    async def _stop_speaking(self):
        self.replying = self.audible = False
        await self.broadcast_interruption()

    async def _send(self, message):
        await self.push_frame(OutputTransportMessageUrgentFrame(message=message))

    async def _start_timer(self):
        await self._stop_timer()
        if not (self.replying or self.caller_speaking or self.call.ended):
            self.timer = self.create_task(self._wait_for_words())

    async def _stop_timer(self):
        timer, self.timer = self.timer, None
        if timer:
            await self.cancel_task(timer)

    async def _wait_for_words(self):
        cut_off = self.cut_off
        await asyncio.sleep(NOISE_SECS if cut_off else self.silence_secs)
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
    processor = CallProcessor(call, snapshot, silence_secs)
    vad = VADProcessor(vad_analyzer=SileroVADAnalyzer(params=VADParams(stop_secs=PAUSE_SECS)))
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
