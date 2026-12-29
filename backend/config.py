import os
import re
from pathlib import Path


ROOT = Path(__file__).resolve().parent.parent
AUTH_URL = "https://api.inbenta.io/v1/auth"
REPORTING_BASE_URL = "https://api-reporting-us.inbenta.io/prod"
REPORTING_URL = f"{REPORTING_BASE_URL}/v1/events/sessions"
ENVIRONMENTS = ("production", "development")
PROPERTIES = (
    "session_id",
    "log_id",
    "date",
    "key",
    "value",
    "source",
    "env",
    "user_question",
)
PAGE_LENGTH = 1000


def load_env_file(path):
    if not path.exists():
        return

    for line_number, raw_line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("export "):
            line = line[len("export "):].lstrip()

        name, separator, value = line.partition("=")
        name = name.strip()
        value = value.strip()
        if not separator or not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", name):
            raise ValueError(f"Invalid .env entry on line {line_number}.")
        if value[:1] in {"'", '"'}:
            if value.endswith(";"):
                value = value[:-1].rstrip()
            if len(value) < 2 or value[-1] != value[0]:
                raise ValueError(f"Unclosed quote in .env entry on line {line_number}.")
            value = value[1:-1]
        os.environ.setdefault(name, value)


load_env_file(ROOT / ".env")
