"""Small, mockable boundary around the OpenAI Responses API."""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Protocol, cast

from openai import AsyncOpenAI

from kent.ai.response import RESPONSE_FORMAT

if TYPE_CHECKING:
    from kent.services.context_builder import DialogueContext


class EmptyAIResponseError(RuntimeError):
    """Raised when a successful API response contains no output."""


@dataclass(frozen=True, slots=True)
class AIResponse:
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
    """Generate strict Kent replies without server-side response storage."""

    def __init__(
        self,
        api_key: str,
        model: str,
        *,
        timeout_seconds: float = 30.0,
        client: _Client | None = None,
    ) -> None:
        self._model = model
        self._client: _Client = (
            cast(_Client, AsyncOpenAI(api_key=api_key, timeout=timeout_seconds))
            if client is None
            else client
        )

    async def generate(self, context: DialogueContext) -> AIResponse:
        return await self._request(
            context.instructions,
            [
                {"role": message.role, "content": message.content}
                for message in context.messages
            ],
        )

    async def repair(
        self, context: DialogueContext, invalid_response: str
    ) -> AIResponse:
        """Make one caller-controlled repair request without echoing diagnostics."""
        repair_instruction = (
            context.instructions
            + "\n\nReturn a corrected response matching the schema. "
            "Do not discuss the repair."
        )
        messages = [
            {"role": message.role, "content": message.content}
            for message in context.messages
        ]
        # Untrusted model output is request content, never a system instruction.
        messages.append({"role": "assistant", "content": invalid_response[:4000]})
        messages.append(
            {"role": "user", "content": "Исправь формат предыдущего ответа."}
        )
        return await self._request(repair_instruction, messages)

    async def _request(
        self, instructions: str, input_messages: list[dict[str, str]]
    ) -> AIResponse:
        response = await self._client.responses.create(
            model=self._model,
            instructions=instructions,
            input=input_messages,
            text={"format": RESPONSE_FORMAT},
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
        await self._client.close()


__all__ = ["AIResponse", "EmptyAIResponseError", "OpenAIClient"]
