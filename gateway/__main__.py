import os

import uvicorn
from dotenv import load_dotenv

load_dotenv()
uvicorn.run("gateway.main:create_app", factory=True, host="127.0.0.1", port=int(os.environ.get("TRUSTTRACE_PORT", "8000")))
