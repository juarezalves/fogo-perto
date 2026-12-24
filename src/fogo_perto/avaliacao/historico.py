"""Avaliação com dados reais: os alertas que o fogo-perto teria mandado numa temporada
passada, comparados com as áreas queimadas mapeadas depois.

Entradas:
- comunidades (GeoJSON, shapefile .zip ou CSV de pontos);
- focos da temporada no CSV do fogo-perto (comando `baixar-focos-historico` ou `converter-inpe`);
- cicatrizes de queimada em GeoJSON, com a propriedade `dia` (AAAA-MM-DD) ou `mes` (AAAA-MM).
  O script gee/cicatrizes_mcd64a1.js exporta as do MODIS MCD64A1 (NASA, 500 m, mensal, com o
  dia da queima) no Google Earth Engine.

Para cada comunidade e cada dia, roda o mesmo cálculo do alerta (janela de 24 horas até a
meia-noite de Belém). Um alerta conta como confirmado se ao menos um dos focos que o dispararam
caiu numa cicatriz (a até tolerância + meio pixel do sensor), com data de 2 dias antes a 10 dias
depois do alerta (ou, sem o dia, no mesmo mês ou no seguinte).

Medidas, por fonte de focos e por raio:
- precisão: alertas confirmados / alertas;
- cobertura: dias de queima perto da comunidade (cicatriz com dia, dentro do raio) que tiveram
  alerta nos 3 dias anteriores até o próprio dia;
- alertas por comunidade na temporada.
"""

from __future__ import annotations

import json
import math
from collections import defaultdict
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

from shapely.geometry import box, shape
from shapely.strtree import STRtree

from .. import fatos, geo
from ..modelos import RESOLUCAO_KM, Comunidade, Foco

FAMILIAS = {
    "viirs": ("viirs",),
    "goes": ("goes",),
    "modis": ("modis",),
    "todos": ("viirs", "modis", "goes"),
}


@dataclass
class Cicatriz:
    geom: object  # graus
    dia: date | None
    mes: str  # AAAA-MM


def ler_cicatrizes(caminho: str | Path) -> list[Cicatriz]:
    dados = json.loads(Path(caminho).read_text(encoding="utf-8"))
    out = []
    for feat in dados.get("features", []):
        if not feat.get("geometry"):
            continue
        p = feat.get("properties") or {}
        dia = date.fromisoformat(p["dia"][:10]) if p.get("dia") else None
        mes = p.get("mes") or (dia.strftime("%Y-%m") if dia else None)
        if not mes:
            raise ValueError("cada cicatriz precisa de 'dia' (AAAA-MM-DD) ou 'mes' (AAAA-MM)")
        g = shape(feat["geometry"])
        out.append(Cicatriz(g if g.is_valid else g.buffer(0), dia, mes))
    return out


def _mes_seguinte(mes: str) -> str:
    a, m = (int(x) for x in mes.split("-"))
    return f"{a + (m == 12)}-{(m % 12) + 1:02d}"


def _perto(com: Comunidade, cic: Cicatriz, km: float) -> bool:
    """A cicatriz chega a até km da comunidade? Mede no plano centrado na comunidade."""
    c = com.geometria.centroid
    a = geo._projetar(com.geometria, c.y, c.x)
    b = geo._projetar(cic.geom, c.y, c.x)
    return a.distance(b) <= km


def _data_bate(c: Cicatriz, d: date) -> bool:
    if c.dia:
        return -2 <= (c.dia - d).days <= 10
    mes = d.strftime("%Y-%m")
    return c.mes in (mes, _mes_seguinte(mes))


def _confirma(c: Cicatriz, d: date, foco: Foco, tolerancia_km: float) -> bool:
    """O foco do alerta caiu numa área que queimou de verdade (a até tolerância + meio pixel)."""
    if not _data_bate(c, d):
        return False
    b = geo._projetar(c.geom, foco.lat, foco.lon)
    from shapely.geometry import Point as _P

    return b.distance(_P(0.0, 0.0)) <= tolerancia_km + RESOLUCAO_KM[foco.familia] / 2


def avaliar(
    comunidades: list[Comunidade],
    focos: list[Foco],
    cicatrizes: list[Cicatriz],
    inicio: date,
    fim: date,
    raios: tuple[int, ...] = (5, 10, 20),
    fontes: tuple[str, ...] = ("viirs", "goes", "todos"),
    tolerancia_km: float = 1.0,
    progresso=None,
) -> dict:
    arvore = STRtree([c.geom for c in cicatrizes]) if cicatrizes else None
    por_dia: dict[date, list[Foco]] = defaultdict(list)
    for f in focos:
        por_dia[(f.quando - timedelta(hours=3)).date()].append(f)  # dia em Belém

    # Cicatrizes perto de cada comunidade, por raio
    perto: dict[tuple[str, int], list[Cicatriz]] = {}
    for com in comunidades:
        caixa = geo.caixa_com_folga(com.geometria, max(raios) + tolerancia_km + 1)
        idx = arvore.query(box(*caixa)) if arvore else []
        candidatas = [cicatrizes[i] for i in idx]
        for r in raios:
            perto[(com.id, r)] = [c for c in candidatas if _perto(com, c, r + tolerancia_km)]

    dias = [inicio + timedelta(days=i) for i in range((fim - inicio).days + 1)]
    resultado = {}
    for fonte in fontes:
        for r in raios:
            alertas = confirmados = 0
            dias_queima = dias_queima_cobertos = 0
            alertas_por_com: dict[str, int] = defaultdict(int)
            for com in comunidades:
                cics = perto[(com.id, r)]
                dias_alerta = set()
                for d in dias:
                    lista = por_dia.get(d, []) + por_dia.get(d - timedelta(days=1), [])
                    if not lista:
                        continue
                    agora = datetime(d.year, d.month, d.day, 3, 0, tzinfo=UTC) + timedelta(days=1)
                    fx = fatos.calcular(com, lista, agora=agora, raio_km=r, janela_h=24, familias=FAMILIAS[fonte])
                    if fx.nivel == "nenhum":
                        continue
                    alertas += 1
                    alertas_por_com[com.id] += 1
                    dias_alerta.add(d)
                    inicio_janela = agora - timedelta(hours=24)
                    usados = [
                        f for f in lista
                        if f.familia in FAMILIAS[fonte] and inicio_janela <= f.quando <= agora
                        and not (f.familia == "viirs" and f.confianca == "baixa")
                    ]
                    no_raio = fatos.focos_no_raio(com, usados, r)
                    confirmados += any(_confirma(c, d, f, tolerancia_km) for c in cics for f, _d, _r in no_raio)
                dias_com_cic = {c.dia for c in cics if c.dia and inicio <= c.dia <= fim}
                for dq in dias_com_cic:
                    dias_queima += 1
                    if any((dq - timedelta(days=k)) in dias_alerta for k in range(0, 4)):
                        dias_queima_cobertos += 1
            resultado[f"{fonte}|{r}"] = {
                "fonte": fonte,
                "raio_km": r,
                "alertas": alertas,
                "confirmados": confirmados,
                "precisao": round(confirmados / alertas, 3) if alertas else None,
                "dias_de_queima": dias_queima,
                "dias_de_queima_com_alerta": dias_queima_cobertos,
                "cobertura": round(dias_queima_cobertos / dias_queima, 3) if dias_queima else None,
                "alertas_por_comunidade": round(alertas / len(comunidades), 1) if comunidades else math.nan,
            }
            if progresso:
                progresso(fonte, r)
    return {"comunidades": len(comunidades), "dias": len(dias), "focos": len(focos), "cicatrizes": len(cicatrizes), "resultados": resultado}
