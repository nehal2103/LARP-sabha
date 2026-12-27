"""Optional standalone worker loop if you prefer running the scheduler outside FastAPI."""

from __future__ import annotations

import time

from backend import db, scheduler


def main() -> None:
    db.init_db()
    recovered = scheduler.recover_interrupted()
    if recovered:
        print(f"Recovered {recovered} interrupted task(s).")
    print("Standalone scheduler running. Ctrl+C to stop.")
    while True:
        worked = scheduler.step()
        time.sleep(0.5 if worked else 1.0)


if __name__ == "__main__":
    main()
