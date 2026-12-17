"""Stand-ins for Sarvam: scripted words in, a tone out. Everything else is the real path."""
import math
import struct

from pipecat.frames.frames import ErrorFrame, TranscriptionFrame, TTSAudioRawFrame
from pipecat.services.settings import STTSettings, TTSSettings
from pipecat.services.stt_service import SegmentedSTTService
from pipecat.services.tts_service import TTSService
from pipecat.utils.time import time_now_iso8601


class FakeSTT(SegmentedSTTService):
    def __init__(self, lines):
        super().__init__(settings=STTSettings(model="fake", language=None))
        self.lines = list(lines)

    async def run_stt(self, audio):
        line = self.lines.pop(0) if self.lines else ""
        if line == "ERROR":
            yield ErrorFrame(error="fake failure")
        elif line:
            yield TranscriptionFrame(line, "", time_now_iso8601())


class FakeTTS(TTSService):
    def __init__(self, seconds):
        super().__init__(sample_rate=24000, push_start_frame=True, push_stop_frames=True,
                         settings=TTSSettings(model="fake", voice="fake", language="hi-IN"))
        self.seconds, self.spoken = seconds, []

    async def run_tts(self, text, context_id):
        self.spoken.append(text)
        n = int(24000 * self.seconds)
        tone = [int(3000 * math.sin(i * 2 * math.pi * 330 / 24000)) for i in range(n)]
        yield TTSAudioRawFrame(struct.pack(f"<{n}h", *tone), 24000, 1, context_id=context_id)


def fake(lines, seconds=0.3):
    def speech(_session):
        speech.stt, speech.tts = FakeSTT(lines), FakeTTS(seconds)
        return speech.stt, speech.tts
    return speech
