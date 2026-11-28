"""Chat model for the classifier (port: kb.ports.ChatModel).

OpenAIChat calls the chat completions REST endpoint with httpx (no SDK dependency, like OpenAIEmbedder):
strict JSON-schema response format, temperature 0, one call per request. Refusals, truncated output
(finish_reason=length), non-200 responses and connection failures (after retries) raise LLMError; the router turns it into 502 HTTP_ERROR.
make_chat() reads CLASSIFY_MODEL (required, no default: the model is a confirmed choice) and OPENAI_API_KEY.
"""
import os
import time

import httpx

from kb.errors import UpstreamError
from kb.ports import ChatResult


class LLMError(UpstreamError):
    pass


class OpenAIChat:
    URL = "https://api.openai.com/v1/chat/completions"

    def __init__(self, model: str, api_key: str, client: httpx.Client | None = None, *,
                 max_tokens: int = 2000, retries: int = 3):
        self.model, self.max_tokens, self.retries = model, max_tokens, retries
        self._headers = {"Authorization": f"Bearer {api_key}"}
        self._client = client or httpx.Client(timeout=90)

    def request_body(self, messages: list[dict[str, str]], schema_name: str, schema: dict) -> dict:
        """The exact request body (also the eval cache key input)."""
        return {
            "model": self.model,
            "messages": messages,
            "temperature": 0,
            "max_completion_tokens": self.max_tokens,
            "response_format": {"type": "json_schema",
                                "json_schema": {"name": schema_name, "strict": True, "schema": schema}},
        }

    def complete(self, messages: list[dict[str, str]], schema_name: str, schema: dict) -> ChatResult:
        body = self.request_body(messages, schema_name, schema)
        for attempt in range(self.retries + 1):
            try:
                resp = self._client.post(self.URL, json=body, headers=self._headers)
            except httpx.TransportError as e:
                # 연결이 응답 없이 끊기거나 시간이 초과되면 상태 코드 오류와 같이 잠시 뒤 다시 보낸다
                if attempt < self.retries:
                    time.sleep(2 ** attempt)
                    continue
                raise LLMError(f"chat API connection failed: {type(e).__name__}: {e}") from e
            if resp.status_code in (429, 500, 502, 503) and attempt < self.retries:
                time.sleep(2 ** attempt)
                continue
            if resp.status_code != 200:
                raise LLMError(f"chat API {resp.status_code}: {resp.text[:200]}")
            data = resp.json()
            choice = data["choices"][0]
            msg = choice.get("message") or {}
            if msg.get("refusal"):
                raise LLMError(f"model refused: {msg['refusal'][:200]}")
            if choice.get("finish_reason") != "stop" or not msg.get("content"):
                raise LLMError(f"incomplete output (finish_reason={choice.get('finish_reason')})")
            usage = data.get("usage") or {}
            return ChatResult(content=msg["content"], model=data.get("model", self.model),
                              usage={k: int(usage.get(k, 0)) for k in ("prompt_tokens", "completion_tokens")})
        raise LLMError("unreachable")


def classify_model() -> str:
    model = os.environ.get("CLASSIFY_MODEL", "").strip()
    if not model:
        raise RuntimeError("CLASSIFIER_MODE=llm needs CLASSIFY_MODEL")
    return model


def make_chat() -> OpenAIChat:
    model = classify_model()
    key = os.environ.get("OPENAI_API_KEY")
    if not key:
        raise RuntimeError("CLASSIFIER_MODE=llm needs OPENAI_API_KEY")
    return OpenAIChat(model, key)
