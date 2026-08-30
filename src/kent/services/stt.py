"""OpenAI speech-to-text adapter for inbound Telegram voice messages."""

from pathlib import Path
from typing import Protocol

from openai import AsyncOpenAI


class STTProvider(Protocol):
    async def transcribe(self, path: Path) -> str: ...


class OpenAISTTProvider:
    """Transcribe OGG/OPUS without converting or forcing a language."""

    def __init__(self, api_key: str, model: str) -> None:
        self._client = AsyncOpenAI(api_key=api_key)
        self._model = model

    async def transcribe(self, path: Path) -> str:
        with path.open("rb") as audio:
            result = await self._client.audio.transcriptions.create(
                model=self._model,
                file=(path.name, audio, "audio/ogg"),
            )
        return result.text

    async def close(self) -> None:
        await self._client.close()


__all__ = ["OpenAISTTProvider", "STTProvider"]
