"""Focos de calor da NASA (FIRMS) e do INPE: download e leitura num formato só.

NASA FIRMS (https://firms.modaps.eosdis.nasa.gov/api/area/csv): API com chave gratuita
(MAP_KEY), limite de 5.000 transações a cada 10 minutos, de 1 a 5 dias por chamada. Fontes
VIIRS (S-NPP, NOAA-20, NOAA-21, 375 m) e MODIS (1 km), em quase tempo real (_NRT) ou no arquivo
histórico (_SP). Dados da NASA são de uso livre (CC0, salvo indicação), citando a fonte.

INPE (https://dataserver-coids.inpe.br/queimadas/queimadas/focos/csv/): arquivos CSV sem chave,
a cada 10 minutos (janela móvel de cerca de dois dias), por dia, por mês e por ano. Incluem o
GOES-19, que olha a mesma região a cada 10 minutos, mas com pixel de cerca de 2 km. Arquivos em
latin-1. A licença dos dados não está escrita no site; o serviço é gratuito.
"""

from __future__ import annotations

import csv
import io
import logging
from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta

import requests

from .modelos import Foco

log = logging.getLogger(__name__)

FIRMS_API = "https://firms.modaps.eosdis.nasa.gov/api/area/csv/{key}/{fonte}/{area}/{dias}"
INPE_BASE = "https://dataserver-coids.inpe.br/queimadas/queimadas/focos/csv"
INPE_DIARIO = INPE_BASE + "/diario/Brasil/focos_diario_br_{ymd}.csv"
INPE_MENSAL = INPE_BASE + "/mensal/Brasil/focos_mensal_br_{ym}.csv"
INPE_10MIN = INPE_BASE + "/10min/focos_10min_{ymd}_{hm}.csv"

FONTES_FIRMS_NRT = ("VIIRS_NOAA20_NRT", "VIIRS_NOAA21_NRT", "VIIRS_SNPP_NRT")
FIRMS_MAX_DIAS = 5  # limite da API por chamada (página da API lida em 26/12/2026)
INPE_ATRASO_H = 6  # sem nenhum foco no Brasil há mais tempo que isto, o arquivo parou de atualizar
INPE_VIRADA_H = 3  # tolerância para o arquivo do dia aparecer depois da meia-noite UTC
NRT_GUARDA_DIAS = 60  # antes disso, os focos saem do tempo quase real para o arquivo histórico
USER_AGENT = "fogo-perto/0.1 (+https://github.com/juarezalves/fogo-perto)"

CONFIANCA_VIIRS = {"l": "baixa", "low": "baixa", "n": "nominal", "nominal": "nominal", "h": "alta", "high": "alta"}


def familia_do_satelite(sat: str, instrumento: str | None = None) -> str:
    s = (sat or "").strip().upper()
    inst = (instrumento or "").strip().upper()
    if inst == "VIIRS" or s in {"N", "N20", "N21", "NPP", "NOAA-20", "NOAA-21"} or s.startswith("NPP-375") or s.startswith("NOAA-2"):
        return "viirs"
    if inst == "MODIS" or s in {"A", "T", "AQUA", "TERRA"} or s.startswith(("AQUA", "TERRA")):
        return "modis"
    if s.startswith("GOES"):
        return "goes"
    return "outro"


# --------------------------------------------------------------------------- leitura


def _hora_firms(data: str, hhmm: str) -> datetime:
    hhmm = hhmm.strip().zfill(4)
    return datetime.strptime(f"{data.strip()} {hhmm}", "%Y-%m-%d %H%M").replace(tzinfo=UTC)


def ler_firms(conteudo: str) -> list[Foco]:
    """CSV da API do FIRMS (VIIRS ou MODIS)."""
    focos = []
    leitor = csv.DictReader(io.StringIO(conteudo.lstrip("\ufeff")))
    if leitor.fieldnames is None:
        return []
    campos = {c.strip().lower() for c in leitor.fieldnames}
    if not {"latitude", "longitude", "acq_date", "acq_time"} <= campos:
        primeira = conteudo.strip().splitlines()[0][:120] if conteudo.strip() else ""
        raise ValueError(f"resposta do FIRMS sem as colunas esperadas: {primeira!r}")
    for linha in leitor:
        linha = {k.strip().lower(): (v or "").strip() for k, v in linha.items() if k}
        inst = linha.get("instrument", "")
        sat = linha.get("satellite", "")
        familia = familia_do_satelite(sat, inst)
        conf = linha.get("confidence", "")
        if familia == "viirs":
            conf = CONFIANCA_VIIRS.get(conf.lower(), conf or None)
        focos.append(
            Foco(
                lat=float(linha["latitude"]),
                lon=float(linha["longitude"]),
                quando=_hora_firms(linha["acq_date"], linha["acq_time"]),
                satelite=sat or inst,
                familia=familia,
                fonte="nasa",
                confianca=conf or None,
            )
        )
    return focos


def _primeiro(linha: dict, nomes: Iterable[str]) -> str | None:
    for n in nomes:
        if n in linha and linha[n] not in (None, ""):
            return linha[n]
    return None


def _hora_inpe(texto: str) -> datetime:
    texto = texto.strip().replace("T", " ").rstrip("Z")
    for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M", "%Y/%m/%d %H:%M:%S", "%d/%m/%Y %H:%M:%S", "%d/%m/%Y %H:%M"):
        try:
            return datetime.strptime(texto, fmt).replace(tzinfo=UTC)
        except ValueError:
            continue
    raise ValueError(f"data do INPE em formato desconhecido: {texto!r}")


def ler_inpe(conteudo: str) -> list[Foco]:
    """CSV do INPE. O de 10 minutos tem lat, lon, satelite e data; os outros têm mais colunas
    (como data_hora_gmt). As horas do INPE estão em UTC."""
    focos = []
    leitor = csv.DictReader(io.StringIO(conteudo.lstrip("\ufeff")))
    if leitor.fieldnames is None:
        return []
    for linha in leitor:
        linha = {k.strip().lower(): (v or "").strip() for k, v in linha.items() if k}
        lat = _primeiro(linha, ("lat", "latitude"))
        lon = _primeiro(linha, ("lon", "longitude"))
        quando = _primeiro(linha, ("data_hora_gmt", "datahora", "data_hora", "data_pas", "data"))
        sat = _primeiro(linha, ("satelite", "satellite")) or ""
        if lat is None or lon is None or quando is None:
            raise ValueError(f"CSV do INPE sem latitude, longitude ou data: colunas {list(linha)}")
        focos.append(
            Foco(
                lat=float(lat.replace(",", ".")),
                lon=float(lon.replace(",", ".")),
                quando=_hora_inpe(quando),
                satelite=sat,
                familia=familia_do_satelite(sat),
                fonte="inpe",
            )
        )
    return focos


# --------------------------------------------------------------------------- download


class FonteIndisponivel(RuntimeError):
    """A fonte não respondeu ou não tem o arquivo pedido. A mensagem nunca traz a chave."""


def _baixar(url: str, timeout: float = 60.0) -> str | None:
    """Texto da URL, ou None se o arquivo não existe (404)."""
    from . import rede

    r = rede.get(url, timeout=timeout)
    if r.status_code == 404:
        return None
    r.raise_for_status()
    if "dataserver-coids.inpe.br" in url:
        return r.content.decode("latin-1")
    return r.text


def area_texto(bbox: tuple[float, float, float, float]) -> str:
    oeste, sul, leste, norte = bbox
    return f"{oeste:.4f},{sul:.4f},{leste:.4f},{norte:.4f}"


def baixar_firms(
    key: str,
    bbox: tuple[float, float, float, float],
    dias: int = 1,
    fontes: Iterable[str] = FONTES_FIRMS_NRT,
    data: date | None = None,
) -> list[Foco]:
    """Focos do FIRMS na área. Com `data`, devolve `dias` dias a partir dela (arquivo histórico
    se a fonte terminar em _SP)."""
    if not key:
        raise ValueError("falta a chave do FIRMS (FIRMS_MAP_KEY)")
    if not 1 <= dias <= FIRMS_MAX_DIAS:
        raise ValueError(f"o FIRMS aceita de 1 a {FIRMS_MAX_DIAS} dias por chamada")
    focos: list[Foco] = []
    for fonte in fontes:
        url = FIRMS_API.format(key=key, fonte=fonte, area=area_texto(bbox), dias=dias)
        if data:
            url += f"/{data.isoformat()}"
        try:
            conteudo = _baixar(url)
        except requests.RequestException as exc:  # a mensagem traz a URL, e a URL traz a chave
            raise FonteIndisponivel(f"FIRMS, {fonte}: {type(exc).__name__}: {exc}".replace(key, "[chave]")) from None
        if not conteudo:
            raise FonteIndisponivel(f"FIRMS, {fonte}: sem resposta")
        focos += ler_firms(conteudo)
    return focos


@dataclass
class Consulta:
    """Focos lidos e se eles cobrem a janela pedida. Lista vazia com `completa` falso é falta de
    dado, não ausência de fogo."""

    focos: list[Foco] = field(default_factory=list)
    completa: bool = False
    falhas: list[str] = field(default_factory=list)


def _dias_da_janela(agora: datetime, janela_h: int) -> list[date]:
    primeiro, ultimo = (agora - timedelta(hours=janela_h)).astimezone(UTC).date(), agora.astimezone(UTC).date()
    return [primeiro + timedelta(days=i) for i in range((ultimo - primeiro).days + 1)]


def _consultar_inpe(agora: datetime, janela_h: int) -> Consulta:
    r = Consulta()
    for dia in _dias_da_janela(agora, janela_h):
        try:
            conteudo = _baixar(INPE_DIARIO.format(ymd=dia.strftime("%Y%m%d")))
            if conteudo:
                r.focos += ler_inpe(conteudo)
            elif dia != agora.astimezone(UTC).date() or agora.astimezone(UTC).hour >= INPE_VIRADA_H:
                r.falhas.append(f"INPE: falta o arquivo de {dia:%d/%m/%Y}")
        except (requests.RequestException, ValueError) as exc:
            r.falhas.append(f"INPE, {dia:%d/%m/%Y}: {type(exc).__name__}")
    ultimo = max((f.quando for f in r.focos if f.quando <= agora), default=None)
    if not r.falhas and (ultimo is None or agora - ultimo > timedelta(hours=INPE_ATRASO_H)):
        r.falhas.append(f"INPE: nenhum foco no país nas últimas {INPE_ATRASO_H} horas; o arquivo parece parado")
    r.completa = not r.falhas
    return r


def _consultar_firms(key: str, bbox: tuple[float, float, float, float], agora: datetime, janela_h: int) -> Consulta:
    r = Consulta()
    dias = _dias_da_janela(agora, janela_h)
    for fonte in FONTES_FIRMS_NRT:
        for i in range(0, len(dias), FIRMS_MAX_DIAS):
            lote = dias[i:i + FIRMS_MAX_DIAS]
            try:
                r.focos += baixar_firms(key, bbox, dias=len(lote), fontes=(fonte,), data=lote[0])
            except (FonteIndisponivel, ValueError) as exc:
                r.falhas.append(str(exc).replace(key, "[chave]"))
    if datetime.now(UTC) - agora > timedelta(days=NRT_GUARDA_DIAS):
        r.falhas.append("FIRMS: data antiga demais para os focos em tempo quase real")
    r.completa = not r.falhas
    return r


def consultar(
    agora: datetime,
    bbox: tuple[float, float, float, float],
    key: str | None = None,
    janela_h: int = 24,
) -> Consulta:
    """Focos do INPE e, com chave, da NASA na janela que termina em `agora`.

    Uma fonte fora do ar não derruba a outra. A consulta é completa quando pelo menos uma das
    duas cobriu a janela inteira.
    """
    partes = [_consultar_inpe(agora, janela_h)]
    if key:
        partes.append(_consultar_firms(key, bbox, agora, janela_h))
    falhas = [m for p in partes for m in p.falhas]
    for m in falhas:
        log.warning("consulta de focos: %s", m)
    return Consulta(na_caixa([f for p in partes for f in p.focos], bbox), any(p.completa for p in partes), falhas)


def baixar_inpe_mes(ano: int, mes: int) -> list[Foco]:
    conteudo = _baixar(INPE_MENSAL.format(ym=f"{ano}{mes:02d}"), timeout=300)
    return ler_inpe(conteudo) if conteudo else []


def na_caixa(focos: Iterable[Foco], bbox: tuple[float, float, float, float]) -> list[Foco]:
    oeste, sul, leste, norte = bbox
    return [f for f in focos if oeste <= f.lon <= leste and sul <= f.lat <= norte]


def salvar_csv(focos: Iterable[Foco], caminho) -> int:
    """Grava focos num CSV próprio do fogo-perto (lat, lon, quando, satelite, familia, fonte,
    confianca), usado pela avaliação."""
    n = 0
    with open(caminho, "w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(["lat", "lon", "quando", "satelite", "familia", "fonte", "confianca"])
        for f in focos:
            w.writerow([f"{f.lat:.5f}", f"{f.lon:.5f}", f.quando.isoformat(), f.satelite, f.familia, f.fonte, f.confianca or ""])
            n += 1
    return n


def ler_csv_proprio(caminho) -> list[Foco]:
    with open(caminho, encoding="utf-8") as fh:
        return [
            Foco(
                lat=float(r["lat"]),
                lon=float(r["lon"]),
                quando=datetime.fromisoformat(r["quando"]),
                satelite=r["satelite"],
                familia=r["familia"],  # type: ignore[arg-type]
                fonte=r["fonte"],
                confianca=r.get("confianca") or None,
            )
            for r in csv.DictReader(fh)
        ]
