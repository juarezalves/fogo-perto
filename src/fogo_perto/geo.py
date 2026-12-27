"""Distância e direção entre um foco e uma comunidade.

As geometrias ficam em graus (lon, lat). Para medir, o polígono é projetado num plano centrado
no próprio foco (projeção equiretangular): perto do centro ela quase não distorce, e o erro fica
abaixo de 0,5% até 50 km, bem menor que o pixel de qualquer satélite. Medir a partir do foco evita
o erro de usar um centro único para terras indígenas que passam de 300 km de largura.
"""

from __future__ import annotations

import math

import numpy as np
import shapely
from shapely.geometry import Point
from shapely.ops import nearest_points

RAIO_TERRA_KM = 6371.0088
DIRECOES = ["norte", "nordeste", "leste", "sudeste", "sul", "sudoeste", "oeste", "noroeste"]
# Como cada direção entra na frase: "a 8 km do território, a leste".
DIRECAO_FRASE = {
    "norte": "ao norte",
    "nordeste": "a nordeste",
    "leste": "a leste",
    "sudeste": "a sudeste",
    "sul": "ao sul",
    "sudoeste": "a sudoeste",
    "oeste": "a oeste",
    "noroeste": "a noroeste",
}


def _projetar(geom, lat0: float, lon0: float):
    """Projeta uma geometria em km, num plano com origem em (lat0, lon0)."""
    kx = math.radians(1) * RAIO_TERRA_KM * math.cos(math.radians(lat0))
    ky = math.radians(1) * RAIO_TERRA_KM

    def f(coords: np.ndarray) -> np.ndarray:
        out = np.empty_like(coords)
        out[:, 0] = (coords[:, 0] - lon0) * kx
        out[:, 1] = (coords[:, 1] - lat0) * ky
        return out

    return shapely.transform(geom, f)


def graus_para_km_lat() -> float:
    return math.radians(1) * RAIO_TERRA_KM


def direcao(dx: float, dy: float) -> str:
    """Rumo de um deslocamento (leste, norte) em uma das 8 direções."""
    angulo = (math.degrees(math.atan2(dx, dy)) + 360) % 360  # 0 = norte, 90 = leste
    return DIRECOES[int((angulo + 22.5) // 45) % 8]


def medir(geom, lat: float, lon: float) -> tuple[float, str]:
    """Distância em km do foco até a comunidade e a direção em que o foco está.

    Para um polígono, mede até a borda; a direção é a do ponto da borda mais perto até o foco
    ("o fogo está a leste do território"). Se o foco está dentro, a distância é 0 e a direção é
    a do foco em relação ao centro do território ("na parte leste").
    """
    plano = _projetar(geom, lat, lon)
    foco = Point(0.0, 0.0)
    if plano.geom_type != "Point" and plano.covers(foco):
        centro = plano.representative_point() if plano.centroid.is_empty else plano.centroid
        dx, dy = -centro.x, -centro.y
        return 0.0, direcao(dx, dy) if (dx or dy) else "centro"
    _, perto = nearest_points(foco, plano)
    dx, dy = -perto.x, -perto.y  # do ponto da comunidade até o foco
    return math.hypot(dx, dy), direcao(dx, dy)


class Medidor:
    """Mesma conta de `medir`, para muitos focos e uma comunidade só.

    Dentro ou fora se decide em graus, com a geometria preparada: a projeção só muda a escala dos
    eixos, então o resultado é o mesmo. Projetar o contorno inteiro, que é a parte cara num
    território de milhares de vértices, fica só para os focos de fora que podem estar no raio.
    """

    def __init__(self, geom):
        self.geom = geom
        self.ponto = geom.geom_type == "Point"
        self.centro = geom.representative_point() if geom.centroid.is_empty else geom.centroid
        shapely.prepare(geom)

    def parte(self, lat: float, lon: float) -> str:
        """Direção em relação ao centro do território ("na parte norte")."""
        dx, dy = (lon - self.centro.x) * math.cos(math.radians(lat)), lat - self.centro.y
        return direcao(dx, dy) if (dx or dy) else "centro"

    def ate(self, lat: float, lon: float, raio_km: float) -> tuple[float, str] | None:
        """Distância e direção, ou None se o foco está a mais de raio_km."""
        if not self.ponto and self.geom.covers(Point(lon, lat)):
            return 0.0, self.parte(lat, lon)
        oeste, sul, leste, norte = caixa_com_folga(Point(lon, lat), raio_km * 1.02 + 0.1)
        if not self.geom.intersects(shapely.box(oeste, sul, leste, norte)):
            return None
        d, rumo = medir(self.geom, lat, lon)
        return (d, rumo) if d <= raio_km else None


def caixa_com_folga(geom, folga_km: float) -> tuple[float, float, float, float]:
    """Retângulo (oeste, sul, leste, norte) em graus que cobre a geometria e mais folga_km."""
    oeste, sul, leste, norte = geom.bounds
    dlat = folga_km / graus_para_km_lat()
    lat_ref = max(abs(sul), abs(norte))
    dlon = folga_km / (graus_para_km_lat() * max(math.cos(math.radians(lat_ref)), 0.01))
    return oeste - dlon, sul - dlat, leste + dlon, norte + dlat


def distancia_pontos_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """Distância de grande círculo (haversine), usada para juntar focos repetidos."""
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = p2 - p1, math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * RAIO_TERRA_KM * math.asin(math.sqrt(a))


class Grade:
    """Índice por quadrícula: devolve só os itens que podem estar a até `alcance_km` de um ponto.

    Evita comparar cada foco com todos os outros. `perto` devolve um superconjunto dos vizinhos,
    em ordem de inclusão; quem chama ainda mede a distância.
    """

    def __init__(self, alcance_km: float, lat_max: float):
        folga = 1.01 * alcance_km / graus_para_km_lat()
        self._dlat = folga
        self._dlon = folga / max(math.cos(math.radians(min(abs(lat_max) + folga, 89.0))), 0.01)
        self._celulas: dict[tuple[int, int], list[int]] = {}

    def _celula(self, lat: float, lon: float) -> tuple[int, int]:
        return math.floor(lat / self._dlat), math.floor(lon / self._dlon)

    def incluir(self, i: int, lat: float, lon: float) -> None:
        self._celulas.setdefault(self._celula(lat, lon), []).append(i)

    def perto(self, lat: float, lon: float) -> list[int]:
        a, b = self._celula(lat, lon)
        achados: list[int] = []
        for x in (a - 1, a, a + 1):
            for y in (b - 1, b, b + 1):
                achados += self._celulas.get((x, y), [])
        return sorted(achados)


def deslocar(lat: float, lon: float, km: float, rumo_graus: float) -> tuple[float, float]:
    """Ponto a `km` de (lat, lon) no rumo dado (0 = norte, 90 = leste). Usado nos exemplos."""
    d = km / RAIO_TERRA_KM
    t = math.radians(rumo_graus)
    p1, l1 = math.radians(lat), math.radians(lon)
    p2 = math.asin(math.sin(p1) * math.cos(d) + math.cos(p1) * math.sin(d) * math.cos(t))
    l2 = l1 + math.atan2(math.sin(t) * math.sin(d) * math.cos(p1), math.cos(d) - math.sin(p1) * math.sin(p2))
    return math.degrees(p2), math.degrees(l2)
