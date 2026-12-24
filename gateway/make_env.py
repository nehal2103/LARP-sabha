"""Create a local .env with random keys. Never overwrites an existing one."""
import secrets
from pathlib import Path

path = Path(".env")
if path.exists():
    print(".env already exists, so nothing was changed.")
else:
    path.write_text(f"TRUSTTRACE_APP_KEY={secrets.token_urlsafe(32)}\n"
                    f"TRUSTTRACE_DASHBOARD_KEY={secrets.token_urlsafe(32)}\n\n"
                    "# Paste your Gemini key right after the = sign, with no spaces or quotes, then save.\n"
                    "GEMINI_API_KEY=\nGEMINI_MODEL=gemini-3.8-flash\n", encoding="utf-8")
    print("Created .env. Don't commit or share it.")
