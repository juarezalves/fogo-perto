"""Chamada ao LLM com novas tentativas quando o provedor está sobrecarregado.

No plano gratuito, o Gemini às vezes responde 503 ("high demand") ou 429 (limite por minuto).
Esses erros passam sozinhos em segundos, assim como uma queda de rede ou de DNS
("getaddrinfo failed"), então vale esperar e tentar de novo; erro de chave ou de pedido não.
"""

from __future__ import annotations

import logging
import os
import re
import time
from collections.abc import Callable, Sequence

log = logging.getLogger(__name__)

TRANSIENT = re.compile(
    r"\b(429|500|502|503|504)\b|UNAVAILABLE|RESOURCE_EXHAUSTED|high demand|overloaded|"
    r"rate limit|timed? ?out|temporarily|ConnectError|ConnectTimeout|ReadTimeout|"
    r"RemoteProtocolError|getaddrinfo|connection (?:reset|aborted|refused|error)|"
    r"ServiceUnavailable",
    re.IGNORECASE,
)
_SECRET_NAMES = re.compile(r"(API_KEY|TOKEN|SECRET)$")
_KEY_SHAPES = re.compile(r"\b(AIza[0-9A-Za-z_\-]{20,}|gsk_[0-9A-Za-z]{20,}|sk-[0-9A-Za-z_\-]{20,})")

PROVIDER_SETUP = {
    # prefixo do LLM_MODEL: (pacote, extra do pip, variáveis de chave aceitas)
    "google_genai": ("langchain_google_genai", "gemini", ("GOOGLE_API_KEY", "GEMINI_API_KEY")),
    "groq": ("langchain_groq", "groq", ("GROQ_API_KEY",)),
}


def redact(text: str) -> str:
    """Tira de uma mensagem de erro o valor das chaves do ambiente e o que parece uma chave."""
    for name, value in os.environ.items():
        value = value.strip()
        if _SECRET_NAMES.search(name) and len(value) >= 8:
            text = text.replace(value, "[chave]")
    return _KEY_SHAPES.sub("[chave]", text)


def is_transient(exc: Exception) -> bool:
    return bool(TRANSIENT.search(f"{type(exc).__name__} {exc}"))


class RetryingLLM:
    """Embrulha um chat model: `invoke` tenta de novo em erro passageiro, com espera."""

    def __init__(
        self,
        llm,
        waits: Sequence[float] = (5.0, 15.0, 30.0),
        sleep: Callable[[float], None] = time.sleep,
    ):
        self.llm = llm
        self.waits = tuple(waits)
        self.sleep = sleep

    def invoke(self, messages, **kwargs):
        for attempt in range(len(self.waits) + 1):
            try:
                return self.llm.invoke(messages, **kwargs)
            except Exception as exc:
                if attempt == len(self.waits) or not is_transient(exc):
                    raise
                log.warning(
                    "modelo indisponível (%s); nova tentativa em %ss",
                    redact(f"{type(exc).__name__}: {exc}"),
                    self.waits[attempt],
                )
                self.sleep(self.waits[attempt])
        raise AssertionError("inalcançável")


def build_llm(settings):
    """Cria o modelo configurado em LLM_MODEL, ou None se não houver modelo."""
    if not settings.llm_model:
        return None
    from langchain.chat_models import init_chat_model

    extra = {}
    if settings.llm_model.startswith("google_genai:"):
        # Modo JSON do Gemini: no sera-golpe, sem ele, 7 de 139 respostas vieram com escape inválido ou vírgula
        # faltando na primeira avaliação (24/12/2026).
        extra["response_mime_type"] = "application/json"
    llm = init_chat_model(
        settings.llm_model,
        temperature=settings.llm_temperature,
        timeout=settings.llm_timeout_s,
        max_retries=0,  # as novas tentativas ficam com o RetryingLLM, que espera mais
        **extra,
    )
    return RetryingLLM(llm, waits=settings.retry_waits)
