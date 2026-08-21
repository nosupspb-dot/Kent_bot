"""Replaceable speech synthesis boundary for outbound voice."""

from dataclasses import dataclass
from typing import Literal, Protocol, cast

from openai import AsyncOpenAI


@dataclass(frozen=True, slots=True)
class SpeechAudio:
    data: bytes
    input_tokens: int | None = None
    output_tokens: int | None = None


class TTSProvider(Protocol):
    async def synthesize(self, transcript: str) -> SpeechAudio: ...


class OpenAITTSProvider:
    """Official OpenAI Speech API adapter; it never logs the transcript."""

    def __init__(
        self, api_key: str, model: str, voice: str, audio_format: str, instructions: str
    ) -> None:
        self._client = AsyncOpenAI(api_key=api_key)
        self.model, self.voice, self.audio_format = model, voice, audio_format
        self._instructions = instructions

    async def synthesize(self, transcript: str) -> SpeechAudio:
        response = await self._client.audio.speech.create(
            model=self.model,
            voice=self.voice,
            input=transcript,
            response_format=cast(
                Literal["mp3", "opus", "aac", "flac", "wav", "pcm"],
                self.audio_format,
            ),
            instructions=self._instructions,
        )
        return SpeechAudio(await response.aread())

    async def close(self) -> None:
        await self._client.close()


__all__ = ["OpenAITTSProvider", "SpeechAudio", "TTSProvider"]
