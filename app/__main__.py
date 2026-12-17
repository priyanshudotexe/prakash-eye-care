import os
import sys

import uvicorn
from dotenv import load_dotenv
from loguru import logger

load_dotenv()
# Pipecat's detailed logs include what callers say, so keep only problems.
logger.remove()
logger.add(sys.stderr, level="WARNING")

from .server import create_app  # noqa: E402  (settings must be loaded first)

uvicorn.run(create_app(), host="127.0.0.1", port=int(os.environ.get("PORT", "8000")))
