"""Mede o texto do modelo: quantos avisos redigidos passam no verificador.

Precisa de LLM_MODEL e da chave do provedor. Usa os cenários fixos e os sorteados que têm foco.
Cada aviso recusado cai no texto fixo, então a pessoa nunca recebe o texto errado; o que se mede
aqui é quanto o modelo ajuda (aprovados) e por que é recusado.
"""

from __future__ import annotations

import time
from collections import Counter

from .. import aviso, exemplo, fatos


def avaliar(llm, n_sorteados: int = 60, pausa_s: float = 5.0, progresso=None, semente: int = 2026) -> dict:
    casos = [c for c in exemplo.cenarios() + exemplo.cenarios_aleatorios(n_sorteados, semente)]
    total = aprovados = falhas = copias = 0
    motivos: Counter = Counter()
    exemplos_recusa: list[str] = []
    tamanhos = []
    for c in casos:
        f = fatos.calcular(c.comunidade, c.focos, agora=exemplo.AGORA)
        if f.nivel == "nenhum":
            continue
        total += 1
        a = aviso.montar(f, llm)
        if a.erro_modelo:
            falhas += 1
        elif a.copia:
            copias += 1
        elif a.fonte_nucleo == "modelo":
            aprovados += 1
            tamanhos.append(len(a.nucleo))
        else:
            for m in a.motivos_recusa:
                motivos[m.split(":")[0]] += 1
            if len(exemplos_recusa) < 8:
                exemplos_recusa.append(f"{c.id}: {'; '.join(a.motivos_recusa)}")
        if progresso:
            progresso(c.id, a.fonte_nucleo)
        if pausa_s:
            time.sleep(pausa_s)
    respondidos = total - falhas
    return {
        "avisos": total,
        "falhas_do_modelo": falhas,
        "aprovados": aprovados,
        "copias_do_texto_fixo": copias,
        "taxa_aprovacao": round(aprovados / respondidos, 3) if respondidos else None,
        "motivos_recusa": dict(motivos.most_common()),
        "exemplos_recusa": exemplos_recusa,
        "tamanho_medio": round(sum(tamanhos) / len(tamanhos)) if tamanhos else None,
    }
