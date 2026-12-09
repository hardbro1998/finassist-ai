"""Load prompt templates from app/prompts/<name>_<version>.txt.

Placeholders look like {{context}}. Values are inserted with plain string replacement,
so braces inside policy text or invoice text are safe.
"""

from pathlib import Path

from app.config import get_settings

PROMPT_DIR = Path(__file__).with_name("prompts")


def render(name: str, version: str | None = None, **values: str) -> str:
    version = version or get_settings().prompt_version
    template = (PROMPT_DIR / f"{name}_{version}.txt").read_text(encoding="utf-8")
    for key, value in values.items():
        template = template.replace("{{" + key + "}}", str(value))
    return template
