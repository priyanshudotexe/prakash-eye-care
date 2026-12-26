"""Tries the microphone page without a Sarvam key: python -m tests.demo_fake_voice

Whatever you say is "heard" as the next scripted line, and replies are a tone.
"""
from pathlib import Path

import uvicorn
from fastapi.responses import FileResponse

from app.server import create_app
from tests.fake_speech import fake

LINES = ["appointment chahiye", "नहीं", "ग्यारह बजे", "राम कुमार", "हाँ सही है", "बस धन्यवाद"]
app = create_app(":memory:", speech=fake(LINES, seconds=0.6), login=False)
# Lets a browser test use the recorded clip as its microphone.
app.add_api_route("/speech.wav", lambda: FileResponse(Path(__file__).parent / "speech.wav"))
uvicorn.run(app, host="127.0.0.1", port=8010)
