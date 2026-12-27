"""Tipos de dados do fogo-perto: focos de calor, comunidades e os fatos de um alerta."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from datetime import datetime
from typing import Literal

Familia = Literal["viirs", "modis", "goes", "outro"]
# "sem_dados": nenhum foco lido, mas as fontes não responderam por inteiro; não é "nenhum".
Nivel = Literal["dentro", "perto", "atencao", "nenhum", "sem_dados"]

# Tamanho aproximado do pixel de cada família de sensor, em km. Serve para juntar o mesmo ponto
# visto por satélites diferentes: dois focos mais perto que o pixel do sensor mais grosseiro são
# tratados como o mesmo lugar.
RESOLUCAO_KM: dict[str, float] = {"viirs": 0.375, "modis": 1.0, "goes": 2.0, "outro": 1.1}
ORDEM_FAMILIA: dict[str, int] = {"viirs": 0, "modis": 1, "goes": 2, "outro": 3}


@dataclass(frozen=True)
class Foco:
    """Um foco de calor: o centro de um pixel em que o satélite viu temperatura alta."""

    lat: float
    lon: float
    quando: datetime  # sempre com fuso (UTC na origem)
    satelite: str  # nome como a fonte escreve, por exemplo "N20" ou "GOES-19"
    familia: Familia
    fonte: str  # "nasa" ou "inpe"
    confianca: str | None = None  # VIIRS: baixa, nominal ou alta; MODIS: 0 a 100


@dataclass
class Comunidade:
    """Um território (polígono) ou um ponto cadastrado, como uma aldeia."""

    id: str
    nome: str
    tipo: str  # "terra indígena", "unidade de conservação", "quilombo", "aldeia", "ponto"
    geometria: object  # geometria do shapely, em graus (lon, lat)
    fuso: str = "America/Belem"
    uf: str | None = None
    fonte: str | None = None

    @property
    def e_ponto(self) -> bool:
        return getattr(self.geometria, "geom_type", "") == "Point"


@dataclass
class Grupo:
    """Pontos de fogo fora do território que estão na mesma direção."""

    direcao: str  # "norte", "nordeste", ...
    n: int
    km_min: int
    km_max: int
    menos_de_1km: bool = False
    n_focos: int = 0  # focos de calor (pixels) somados nos pontos de fogo do grupo


@dataclass
class Fatos:
    """Tudo o que o aviso pode dizer. Calculado pelo código; o modelo só redige."""

    comunidade: str
    tipo: str
    e_ponto: bool
    nivel: Nivel
    raio_km: int
    janela_h: int
    n_total: int  # pontos de fogo a até o raio
    n_dentro: int  # pontos de fogo dentro do território
    n_focos: int = 0  # focos de calor (pixels) a até o raio
    n_focos_dentro: int = 0
    direcoes_dentro: list[str] = field(default_factory=list)
    grupos: list[Grupo] = field(default_factory=list)
    hora: str | None = None  # "14h20", no fuso da comunidade
    data: str | None = None  # "23/12"
    satelites: list[str] = field(default_factory=list)
    fontes: list[str] = field(default_factory=list)
    gerado_em: str | None = None
    dados_completos: bool = True  # falso se as fontes não cobriram a janela inteira

    @property
    def mais_perto(self) -> Grupo | None:
        return self.grupos[0] if self.grupos else None

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, d: dict) -> Fatos:
        d = dict(d)
        d["grupos"] = [g if isinstance(g, Grupo) else Grupo(**g) for g in d.get("grupos", [])]
        return cls(**d)
