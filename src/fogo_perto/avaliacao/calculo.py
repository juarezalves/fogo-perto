"""Confere o cálculo: cenários com resposta conhecida e uma medida independente da distância."""

from __future__ import annotations

import math

from shapely.geometry import Point

from .. import exemplo, fatos, geo


def conferir_cenarios() -> dict:
    """Cada cenário fixo tem a resposta escrita à mão (nível, contagem, direção, distância)."""
    falhas = []
    total = 0
    for c in exemplo.cenarios():
        f = fatos.calcular(c.comunidade, c.focos, agora=exemplo.AGORA)
        e = c.esperado
        obtido = {
            "nivel": f.nivel,
            "n_total": f.n_total,
            "n_dentro": f.n_dentro,
            "n_focos": f.n_focos,
            "direcao": f.mais_perto.direcao if f.mais_perto else None,
            "km": f.mais_perto.km_min if f.mais_perto else None,
            "menos_de_1km": f.mais_perto.menos_de_1km if f.mais_perto else None,
            "direcao_dentro": f.direcoes_dentro[0] if f.direcoes_dentro else None,
            "grupos": len(f.grupos),
        }
        for chave, valor in e.items():
            total += 1
            if obtido[chave] != valor:
                falhas.append(f"{c.id} {chave}: esperado {valor}, obtido {obtido[chave]}")
    return {"cenarios": len(exemplo.cenarios()), "conferencias": total, "falhas": falhas}


def _distancia_bruta(geom, lat: float, lon: float) -> float:
    """Distância por força bruta: haversine até pontos a cada ~50 m da borda. Não usa a
    projeção do geo.py, então serve de conferência independente."""
    if geom.geom_type == "Point":
        return geo.distancia_pontos_km(lat, lon, geom.y, geom.x)
    if geom.covers(Point(lon, lat)):
        return 0.0
    melhor = math.inf
    for anel in [geom.exterior, *geom.interiors]:
        coords = list(anel.coords)
        for (x1, y1), (x2, y2) in zip(coords, coords[1:], strict=False):
            km_seg = geo.distancia_pontos_km(y1, x1, y2, x2)
            passos = max(1, int(km_seg / 0.05))
            for k in range(passos + 1):
                t = k / passos
                melhor = min(melhor, geo.distancia_pontos_km(lat, lon, y1 + t * (y2 - y1), x1 + t * (x2 - x1)))
    return melhor


def conferir_distancias(n: int = 40) -> dict:
    """Compara a distância do geo.py com a força bruta em focos sorteados até 22 km."""
    erros = []
    for c in exemplo.cenarios_aleatorios(n):
        for foco in c.focos:
            d, _ = geo.medir(c.comunidade.geometria, foco.lat, foco.lon)
            ref = _distancia_bruta(c.comunidade.geometria, foco.lat, foco.lon)
            if ref > 22:
                continue
            erros.append(abs(d - ref))
    erros.sort()
    return {
        "focos": len(erros),
        "erro_max_m": round(1000 * max(erros), 1) if erros else 0.0,
        "erro_mediano_m": round(1000 * erros[len(erros) // 2], 1) if erros else 0.0,
    }
