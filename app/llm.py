"""Gemini chat model wrapper. The model name and key come from settings (.env)."""

from functools import lru_cache

from langchain_google_genai import ChatGoogleGenerativeAI

from app.config import get_settings


@lru_cache
def _chat_model() -> ChatGoogleGenerativeAI:
    s = get_settings()
    return ChatGoogleGenerativeAI(model=s.gemini_chat_model, google_api_key=s.gemini_api_key, temperature=0)


def generate(prompt: str) -> str:
    content = _chat_model().invoke(prompt).content
    if isinstance(content, str):
        return content
    # Some model versions return a list of parts
    return "".join(part.get("text", "") if isinstance(part, dict) else str(part) for part in content)
