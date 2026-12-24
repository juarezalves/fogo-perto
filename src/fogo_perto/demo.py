"""Limites da demo pública: perguntas ao modelo por dia, por visita e por minuto.

A demo roda no plano gratuito do provedor do modelo. Quando um limite acaba, ou o provedor
falha, a demo continua útil: o aviso sai com o texto fixo, que não usa modelo.
Mesmo código do sera-golpe e do rag-reforma.
"""

from __future__ import annotations

import json
import threading
import time
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

_lock = threading.Lock()


@dataclass
class DailyQuota:
    """Contador de perguntas ao modelo por dia, num arquivo JSON.

    No Streamlit Community Cloud o disco some quando o app reinicia; aí o contador recomeça.
    Isso só faz a demo ser um pouco mais generosa, nunca deixa passar do limite do provedor,
    que tem a própria trava (o pedido falha e a demo usa o texto fixo).
    """

    path: Path
    limit: int
    timezone: str = "America/Belem"

    def _today(self) -> str:
        return datetime.now(ZoneInfo(self.timezone)).date().isoformat()

    def _read(self) -> dict:
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
        except (FileNotFoundError, json.JSONDecodeError):
            return {"data": self._today(), "usadas": 0}
        if data.get("data") != self._today():
            return {"data": self._today(), "usadas": 0}
        return data

    def used(self) -> int:
        with _lock:
            return int(self._read().get("usadas", 0))

    def remaining(self) -> int:
        return max(0, self.limit - self.used())

    def try_consume(self) -> bool:
        """Reserva uma pergunta. Devolve False se a cota do dia acabou."""
        with _lock:
            data = self._read()
            if data["usadas"] >= self.limit:
                return False
            data["usadas"] += 1
            self.path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.path.with_suffix(".tmp")
            tmp.write_text(json.dumps(data), encoding="utf-8")
            tmp.replace(self.path)
            return True


@dataclass
class MinuteLimiter:
    """Limite de perguntas ao modelo por minuto, somando todos os visitantes.

    O limite por visita fica na sessão do Streamlit, que recomeça a cada recarga da página;
    sozinho, ele não impede um script de gastar a cota do dia em poucos minutos. Este limite
    vale para o processo inteiro e não depende de nada que o visitante controle. Ele também
    respeita o limite por minuto do plano gratuito do provedor.
    """

    limit: int
    window_s: float = 60.0
    clock: Callable[[], float] = time.monotonic
    _calls: deque = field(default_factory=deque)

    def try_acquire(self) -> bool:
        if self.limit <= 0:
            return True
        with _lock:
            now = self.clock()
            while self._calls and now - self._calls[0] >= self.window_s:
                self._calls.popleft()
            if len(self._calls) >= self.limit:
                return False
            self._calls.append(now)
            return True


def decide_mode(
    has_llm: bool,
    session_used: int,
    session_limit: int,
    quota: DailyQuota,
    per_minute: MinuteLimiter | None = None,
) -> tuple[bool, str | None]:
    """Usa o modelo nesta vez? Devolve a decisão e, quando não usa, o motivo."""
    if not has_llm:
        return False, None
    aviso = "O aviso saiu com o texto fixo, sem o modelo"
    if session_used >= session_limit:
        return False, f"{aviso}: esta visita já usou {session_limit} avisos com o modelo."
    if per_minute is not None and not per_minute.try_acquire():
        return False, f"{aviso}, porque muita gente está usando neste minuto."
    if not quota.try_consume():
        return False, f"{aviso}: a cota gratuita de hoje acabou e volta amanhã."
    return True, None
