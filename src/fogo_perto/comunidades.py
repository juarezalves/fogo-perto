"""Comunidades: territórios (polígonos) e pontos cadastrados.

Fontes públicas, todas sem cadastro:

- Funai, GeoServer (WFS 1.0.0): terras indígenas (`Funai:tis_poligonais`, com filtro por UF em
  `uf_sigla`) e aldeias (`Funai:aldeias_pontos`). Atualização mensal. O conteúdo pode ser
  reproduzido citando a fonte (página de geoprocessamento da Funai).
- MMA, Cadastro Nacional de Unidades de Conservação (CNUC): shapefile, licença CC BY.
- IBGE: territórios quilombolas oficialmente delimitados (2022). Licença não indicada.
- Um CSV próprio com nome, latitude e longitude, para a associação cadastrar o seu ponto.

Os arquivos não ficam no repositório: cada um baixa da fonte oficial.
"""

from __future__ import annotations

import csv
import io
import json
import re
import unicodedata
import zipfile
from collections.abc import Iterable
from pathlib import Path

from shapely.geometry import Point, shape

from .modelos import Comunidade

FUNAI_WFS = (
    "https://geoserver.funai.gov.br/geoserver/Funai/ows?service=WFS&version=1.0.0"
    "&request=GetFeature&typeName={camada}&maxFeatures=10000&outputFormat={formato}"
)
FUNAI_TIS = "Funai:tis_poligonais"
FUNAI_ALDEIAS = "Funai:aldeias_pontos"
CNUC_ZIP = (
    "https://dados.mma.gov.br/dataset/44b6dc8a-dc82-4a84-8d95-1b0da7c85dac/resource/"
    "6ba9a557-87e8-4882-acb7-b3e0f0ea192d/download/shp_cnuc_2025_08.zip"
)

CAMPOS_NOME = ("terrai_nom", "nome_ti", "nome_uc", "nome_aldeia", "nome_aldei", "nm_comunid", "nome", "name", "nm_quilomb")
CAMPOS_UF = ("uf_sigla", "uf", "sigla_uf", "estado")


ESTADOS = {
    "AC": "Acre", "AL": "Alagoas", "AM": "Amazonas", "AP": "Amapá", "BA": "Bahia", "CE": "Ceará",
    "DF": "Distrito Federal", "ES": "Espírito Santo", "GO": "Goiás", "MA": "Maranhão", "MG": "Minas Gerais",
    "MS": "Mato Grosso do Sul", "MT": "Mato Grosso", "PA": "Pará", "PB": "Paraíba", "PE": "Pernambuco",
    "PI": "Piauí", "PR": "Paraná", "RJ": "Rio de Janeiro", "RN": "Rio Grande do Norte", "RO": "Rondônia",
    "RR": "Roraima", "RS": "Rio Grande do Sul", "SC": "Santa Catarina", "SE": "Sergipe", "SP": "São Paulo",
    "TO": "Tocantins",
}
FUSO_UF = {
    "AC": "America/Rio_Branco", "AM": "America/Manaus", "RO": "America/Porto_Velho", "RR": "America/Boa_Vista",
    "MT": "America/Cuiaba", "MS": "America/Campo_Grande",
}  # os outros estados seguem a hora de Belém e Brasília
FUSO_PADRAO = "America/Belem"


def _sem_acento(s: str) -> str:
    s = unicodedata.normalize("NFKD", s)
    return "".join(c for c in s if not unicodedata.combining(c)).strip().upper()


_SIGLAS = {_sem_acento(nome): sigla for sigla, nome in ESTADOS.items()}


def siglas(campo: str | None) -> list[str]:
    """Siglas dos estados de um campo de UF: "PA", "AM,RR" (Funai) ou "AMAZONAS, PARÁ" (CNUC)."""
    out = []
    for parte in re.split(r"[,;/|]", campo or ""):
        p = _sem_acento(parte)
        sigla = p if p in ESTADOS else _SIGLAS.get(p)
        if sigla:
            out.append(sigla)
    return out


def fuso_da_uf(campo: str | None, geom=None) -> str:
    """Fuso do estado. Em território de mais de um estado, vale o primeiro da lista. No Amazonas,
    a oeste da linha de Tabatinga a Porto Acre (Lei 12.876/2013), a hora é a do Acre."""
    ufs = siglas(campo)
    if not ufs:
        return FUSO_PADRAO
    if ufs[0] == "AM" and geom is not None and not geom.is_empty:
        c = geom.centroid
        # Longitude da linha na latitude do centro: Tabatinga (-4,25; -69,94), Porto Acre (-9,59; -67,53).
        if c.x < -69.94 + (c.y + 4.25) / (-9.59 + 4.25) * (-67.53 + 69.94):
            return "America/Eirunepe"
    return FUSO_UF.get(ufs[0], FUSO_PADRAO)


def url_funai_tis(uf: str | None = None, formato: str = "application/json") -> str:
    url = FUNAI_WFS.format(camada=FUNAI_TIS, formato=formato)
    if uf:
        url += f"&CQL_FILTER=uf_sigla%20LIKE%20%27%25{uf.upper()}%25%27"
    return url


def url_funai_aldeias(formato: str = "application/json") -> str:
    return FUNAI_WFS.format(camada=FUNAI_ALDEIAS, formato=formato)


def _campo_exato(props: dict, nomes: Iterable[str]) -> str | None:
    baixo = {k.lower(): v for k, v in props.items()}
    return next((str(baixo[n]).strip() for n in nomes if baixo.get(n) not in (None, "")), None)


def _campo(props: dict, nomes: Iterable[str]) -> str | None:
    achado = _campo_exato(props, nomes)
    if achado:
        return achado
    for k, v in ((k.lower(), v) for k, v in props.items()):
        if "nom" in k and isinstance(v, str) and v.strip():
            return v.strip()
    return None


def _titulo(nome: str) -> str:
    """Nomes da Funai vêm em maiúsculas; o aviso fica mais legível com iniciais maiúsculas."""
    if nome.isupper():
        minusculas = {"de", "da", "do", "das", "dos", "e"}
        palavras = nome.lower().split()
        return " ".join(p if (i and p in minusculas) else p.capitalize() for i, p in enumerate(palavras))
    return nome


def _prefixo(tipo: str, nome: str) -> str:
    """'Terra Indígena Alto Rio Guamá', sem repetir o tipo se ele já está no nome."""
    rotulos = {"terra indígena": "Terra Indígena", "aldeia": "Aldeia", "quilombo": "Quilombo"}
    rotulo = rotulos.get(tipo)
    if not rotulo or nome.lower().startswith(rotulo.lower().split()[0]):
        return nome
    return f"{rotulo} {nome}"


def de_geojson(dados: dict | str | Path, tipo: str, fonte: str | None = None, fuso: str | None = None) -> list[Comunidade]:
    if isinstance(dados, (str, Path)) and Path(dados).exists():
        dados = json.loads(Path(dados).read_text(encoding="utf-8"))
    elif isinstance(dados, str):
        dados = json.loads(dados)
    out = []
    for i, feat in enumerate(dados.get("features", [])):
        if not feat.get("geometry"):
            continue
        props = feat.get("properties") or {}
        nome = _campo(props, CAMPOS_NOME) or f"Comunidade {i + 1}"
        geom = shape(feat["geometry"])
        if not geom.is_valid:
            geom = geom.buffer(0)
        t = props.get("tipo") or tipo
        uf = _campo_exato(props, CAMPOS_UF)
        out.append(
            Comunidade(
                id=str(props.get("id") or feat.get("id") or i),
                nome=_prefixo(t, _titulo(nome)),
                tipo=t,
                geometria=geom,
                fuso=props.get("fuso") or fuso or fuso_da_uf(uf, geom),
                uf=uf,
                fonte=fonte or props.get("fonte"),
            )
        )
    return out


def de_shapefile_zip(conteudo: bytes, tipo: str, fonte: str | None = None, filtro_uf: str | None = None) -> list[Comunidade]:
    """Shapefile dentro de um .zip (como o do CNUC e o SHAPE-ZIP da Funai). Espera coordenadas
    geográficas (SIRGAS 2000 ou WGS 84, que diferem em menos de 1 m)."""
    import shapefile  # pyshp

    with zipfile.ZipFile(io.BytesIO(conteudo)) as z:
        nomes = z.namelist()
        base = next(n[:-4] for n in nomes if n.lower().endswith(".shp"))
        partes = {ext: io.BytesIO(z.read(base + ext)) for ext in (".shp", ".shx", ".dbf") if base + ext in nomes}
    leitor = shapefile.Reader(shp=partes[".shp"], shx=partes.get(".shx"), dbf=partes[".dbf"], encoding="utf-8", encodingErrors="replace")
    feats = []
    for sr in leitor.iterShapeRecords():
        props = sr.record.as_dict()
        if filtro_uf and filtro_uf.upper() not in siglas(_campo_exato(props, CAMPOS_UF)):
            continue
        feats.append({"type": "Feature", "geometry": sr.shape.__geo_interface__, "properties": props})
    return de_geojson({"features": feats}, tipo, fonte)


def de_csv_pontos(conteudo: str, tipo: str = "ponto") -> list[Comunidade]:
    """CSV com nome, lat e lon (e, se quiser, uf ou fuso; sem os dois, hora de Belém). Para pontos cadastrados pela comunidade."""
    out = []
    for i, r in enumerate(csv.DictReader(io.StringIO(conteudo.lstrip("\ufeff")))):
        r = {k.strip().lower(): (v or "").strip() for k, v in r.items() if k}
        lat = float(r.get("lat") or r["latitude"])
        lon = float(r.get("lon") or r["longitude"])
        ponto = Point(lon, lat)
        out.append(
            Comunidade(
                id=r.get("id") or str(i),
                nome=r.get("nome") or f"Ponto {i + 1}",
                tipo=r.get("tipo") or tipo,
                geometria=ponto,
                fuso=r.get("fuso") or fuso_da_uf(r.get("uf"), ponto),
                uf=r.get("uf"),
                fonte="cadastro próprio",
            )
        )
    return out


def baixar_funai_tis(uf: str | None = "PA") -> list[Comunidade]:
    from . import rede

    r = rede.get(url_funai_tis(uf), timeout=180)
    r.raise_for_status()
    return de_geojson(r.json(), "terra indígena", "Funai")


def baixar_cnuc(uf: str | None = "PA") -> list[Comunidade]:
    from . import rede

    r = rede.get(CNUC_ZIP, timeout=300)
    r.raise_for_status()
    return de_shapefile_zip(r.content, "unidade de conservação", "MMA/CNUC", filtro_uf=uf)


def salvar_geojson(comunidades: Iterable[Comunidade], caminho: str | Path) -> int:
    from shapely.geometry import mapping

    feats = [
        {
            "type": "Feature",
            "geometry": mapping(c.geometria),
            "properties": {"id": c.id, "nome": c.nome, "tipo": c.tipo, "fuso": c.fuso, "uf": c.uf, "fonte": c.fonte},
        }
        for c in comunidades
    ]
    Path(caminho).write_text(json.dumps({"type": "FeatureCollection", "features": feats}, ensure_ascii=False), encoding="utf-8")
    return len(feats)


def carregar(caminho: str | Path, tipo: str = "ponto") -> list[Comunidade]:
    """GeoJSON, shapefile em .zip ou CSV de pontos, pelo nome do arquivo."""
    p = Path(caminho)
    if p.suffix.lower() in {".geojson", ".json"}:
        return de_geojson(p, tipo)
    if p.suffix.lower() == ".zip":
        return de_shapefile_zip(p.read_bytes(), tipo)
    if p.suffix.lower() == ".csv":
        return de_csv_pontos(p.read_text(encoding="utf-8"), tipo)
    raise ValueError(f"formato não suportado: {p.name}")


def buscar(comunidades: Iterable[Comunidade], termo: str) -> list[Comunidade]:
    t = re.sub(r"\s+", " ", termo.strip().lower())
    return [c for c in comunidades if t in c.nome.lower()]
