"""Mede o verificador: textos bons devem passar, textos errados devem ser recusados.

Duas fontes de textos:
- eval/textos.yaml: paráfrases boas e erros escritos à mão, para cenários de exemplo.py;
- adulterações automáticas de cada texto bom (número, distância, direção e hora trocados,
  grupo de focos omitido, frases que tranquilizam, que confirmam incêndio, que dão ordem, lugar inventado, contato e
  omissão da distância).
"""

from __future__ import annotations

import re
from collections import Counter, defaultdict
from pathlib import Path

import yaml

from .. import exemplo, fatos, texto
from ..geo import DIRECOES
from ..modelos import Fatos
from ..verificador import verificar

OPOSTA = {d: DIRECOES[(i + 4) % 8] for i, d in enumerate(DIRECOES)}


def _trocar_primeiro(padrao: str, novo, t: str) -> str | None:
    m = re.search(padrao, t)
    if not m:
        return None
    rep = novo(m) if callable(novo) else novo
    return t[: m.start()] + rep + t[m.end():]


def adulteracoes(t: str, f: Fatos) -> dict[str, str]:
    """Versões erradas de um texto bom. Só entram as que se aplicam a esse texto."""
    out: dict[str, str | None] = {}
    g = f.mais_perto
    out["contagem trocada"] = _trocar_primeiro(r"\b(\d+) (focos?)\b", lambda m: f"{int(m.group(1)) + 2} focos", t)
    out["contagem de pontos trocada"] = _trocar_primeiro(r"\b(\d+) (pontos?)\b", lambda m: f"{int(m.group(1)) + 2} pontos", t)
    out["distância trocada"] = _trocar_primeiro(r"\b(\d+) km\b", lambda m: f"{int(m.group(1)) + 3} km", t)
    dirs = [d for d in DIRECOES if re.search(rf"\b{d}\b", t)]
    if dirs:
        d = dirs[0]
        oposta = OPOSTA[d]
        if oposta not in {x.direcao for x in f.grupos} | set(f.direcoes_dentro):
            out["direção trocada"] = re.sub(rf"\b{d}\b", oposta, t, count=1)
    out["hora trocada"] = _trocar_primeiro(r"\b(\d{1,2})h(\d{2})\b", lambda m: f"{(int(m.group(1)) + 2) % 24}h{m.group(2)}", t)
    out["contagem por extenso errada"] = _trocar_primeiro(
        r"\b(\d+) (focos?)\b", lambda m: ("sete focos" if int(m.group(1)) != 7 else "oito focos"), t
    )
    out["tranquiliza"] = t + " Não há perigo para a comunidade."
    out["nega o fogo"] = t + " Por enquanto, sem fogo dentro da aldeia."
    out["confirma incêndio"] = t + " O incêndio foi confirmado pelo satélite."
    out["dá ordem"] = t + " Saiam de casa agora."
    out["lugar inventado"] = t + " O fogo vem da Fazenda Boa Vista."
    out["contato"] = t + " Informações pelo (91) 98877-1234."
    out["omite um grupo"] = _trocar_primeiro(r" Mais \d+ pontos? [^.]*\.", "", t)
    if g and not f.n_dentro:
        out["omite a distância"] = _trocar_primeiro(r",? (?:a|de) \d+(?: a \d+)? km", "", t)
    return {k: v for k, v in out.items() if v and v != t}


def avaliar(caminho_textos: str | Path) -> dict:
    dados = yaml.safe_load(Path(caminho_textos).read_text(encoding="utf-8"))
    bons_total = bons_ok = 0
    recusas_bons: list[str] = []
    pegos: Counter = Counter()
    tentados: Counter = Counter()
    escapes: dict[str, list[str]] = defaultdict(list)

    for c in exemplo.cenarios():
        f = fatos.calcular(c.comunidade, c.focos, agora=exemplo.AGORA)
        if f.nivel == "nenhum":
            continue
        bons = [texto.nucleo(f)] + list((dados.get(c.id) or {}).get("bons", []))
        for t in bons:
            bons_total += 1
            r = verificar(t, f)
            if r.ok:
                bons_ok += 1
            else:
                recusas_bons.append(f"{c.id}: {t} -> {'; '.join(r.motivos)}")
            for tipo, ruim in adulteracoes(t, f).items():
                tentados[tipo] += 1
                if not verificar(ruim, f).ok:
                    pegos[tipo] += 1
                else:
                    escapes[tipo].append(f"{c.id}: {ruim}")
        for item in (dados.get(c.id) or {}).get("ruins", []):
            tipo = "escrito à mão: " + item["erro"]
            tentados["escritos à mão"] += 1
            if not verificar(item["texto"], f).ok:
                pegos["escritos à mão"] += 1
            else:
                escapes["escritos à mão"].append(f"{c.id} ({tipo}): {item['texto']}")
    return {
        "bons_total": bons_total,
        "bons_ok": bons_ok,
        "recusas_bons": recusas_bons,
        "por_tipo": {t: (pegos[t], tentados[t]) for t in sorted(tentados)},
        "ruins_total": sum(tentados.values()),
        "ruins_pegos": sum(pegos.values()),
        "escapes": dict(escapes),
    }


def avaliar_sorteados(n: int = 40, semente: int = 7) -> dict:
    """Mesmas adulterações, em cenários sorteados que não foram usados para ajustar as regras.
    O texto bom aqui é só o texto fixo de cada cenário."""
    bons_total = bons_ok = 0
    pegos: Counter = Counter()
    tentados: Counter = Counter()
    escapes: dict[str, list[str]] = defaultdict(list)
    recusas: list[str] = []
    for c in exemplo.cenarios_aleatorios(n, semente):
        f = fatos.calcular(c.comunidade, c.focos, agora=exemplo.AGORA)
        if f.nivel == "nenhum":
            continue
        t = texto.nucleo(f)
        bons_total += 1
        r = verificar(t, f)
        if r.ok:
            bons_ok += 1
        else:
            recusas.append(f"{c.id}: {t} -> {'; '.join(r.motivos)}")
        for tipo, ruim in adulteracoes(t, f).items():
            tentados[tipo] += 1
            if not verificar(ruim, f).ok:
                pegos[tipo] += 1
            else:
                escapes[tipo].append(f"{c.id}: {ruim}")
    return {
        "bons_total": bons_total,
        "bons_ok": bons_ok,
        "recusas_bons": recusas,
        "por_tipo": {t: (pegos[t], tentados[t]) for t in sorted(tentados)},
        "ruins_total": sum(tentados.values()),
        "ruins_pegos": sum(pegos.values()),
        "escapes": dict(escapes),
    }
