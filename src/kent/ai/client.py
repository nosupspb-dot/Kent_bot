"""Small, mockable boundary around the OpenAI Responses API."""

from dataclasses import dataclass
from typing import Protocol, cast

from openai import AsyncOpenAI

from kent.ai.prompt import KENT_MVP_PROMPT_V1


class EmptyAIResponseError(RuntimeError):
    """Raised when a successful API response contains no usable text."""


@dataclass(frozen=True, slots=True)
class AIResponse:
    """Safe response data retained by the application."""

    text: str
    response_id: str | None
    input_tokens: int | None
    output_tokens: int | None


class _Responses(Protocol):
    async def create(self, **kwargs: object) -> object: ...


class _Client(Protocol):
    responses: _Responses

    async def close(self) -> None: ...


class OpenAIClient:
    """Generate Kent replies without retaining requests on OpenAI's servers."""

    def __init__(
        self,
        api_key: str,
        model: str,
        *,
        timeout_seconds: float = 30.0,
        client: _Client | None = None,
    ) -> None:
        self._model = model
        self._client = (
            AsyncOpenAI(api_key=api_key, timeout=timeout_seconds)
            if client is None
            else client
        )

    async def generate(self, messages: list[str]) -> AIResponse:
        """Send ordered buffered messages as one Responses API request."""
        response = await self._client.responses.create(
            model=self._model,
            instructions=KENT_MVP_PROMPT_V1,
            input="\n".join(messages),
            store=False,
        )
        text = str(getattr(response, "output_text", "")).strip()
        if not text:
            raise EmptyAIResponseError("OpenAI response output_text was empty")
        usage = getattr(response, "usage", None)
        return AIResponse(
            text=text,
            response_id=cast(str | None, getattr(response, "id", None)),
            input_tokens=cast(int | None, getattr(usage, "input_tokens", None)),
            output_tokens=cast(int | None, getattr(usage, "output_tokens", None)),
        )

    async def close(self) -> None:
        """Close the official SDK's async HTTP client."""
        await self._client.close()


__all__ = ["AIResponse", "EmptyAIResponseError", "OpenAIClient"]
