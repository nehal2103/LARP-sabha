"""Start the gateway. It restarts itself when its files change, unless given --no-reload."""
import os
import subprocess
import sys

import uvicorn
from dotenv import load_dotenv
from watchfiles import watch

WATCHED = (".py", ".yaml", ".json")


def serve() -> None:
    uvicorn.run("gateway.main:create_app", factory=True, host="127.0.0.1",
                port=int(os.environ.get("TRUSTTRACE_PORT", "8000")))


def serve_and_watch() -> None:
    # Uvicorn's own reload can hang on Windows, so stop and start the server directly.
    command = [sys.executable, "-m", "gateway", "--no-reload"]
    server = subprocess.Popen(command)
    try:
        for _ in watch("gateway", "mock_company", watch_filter=lambda _, path: path.endswith(WATCHED)):
            print("Files changed. Restarting the gateway...", flush=True)
            server.terminate()
            server.wait()
            server = subprocess.Popen(command)
    except KeyboardInterrupt:
        pass
    finally:
        server.terminate()
        server.wait()


if __name__ == "__main__":
    load_dotenv()
    serve() if "--no-reload" in sys.argv else serve_and_watch()
