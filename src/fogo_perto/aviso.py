"""Monta o aviso: núcleo (fixo ou redigido pelo modelo e conferido) + partes fixas."""

from __future__ import annotations

import json
import logging
import re
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path

import yaml

from . import texto
from .llm import redact
from .modelos import Fatos
from .verificador import verificar

log = logging.getLogger(__name__)

PROMPT_SISTEMA = """Você escreve avisos curtos de fogo para comunidades da Amazônia, em português \
simples, para ler no WhatsApp ou em voz alta no rádio.

Você recebe FATOS em JSON e um TEXTO BASE, que é correto mas telegráfico. Reescreva o TEXTO BASE em \
frases completas, com verbo, como quem dá um recado claro e calmo.
Regras:
- Conte tudo o que está no TEXTO BASE: todos os grupos de pontos de fogo, cada um com a quantidade, a \
distância e a direção, e a hora do mais recente. Não corte nenhum, mesmo que o aviso fique mais longo.
- Use só os números, distâncias, direções, horários e nomes que estão nos FATOS. Não calcule nem some nada.
- Escreva os números em algarismos, e cada distância na mesma frase que a sua direção.
- Não diga que não há fogo, que está tudo seguro, nem que o incêndio está confirmado.
- Não comente a gravidade, a causa nem o avanço do fogo. Não cumprimente.
- Não dê ordens nem telefones: a orientação vem depois, num texto fixo.
- No máximo 500 caracteres.

Exemplo de TEXTO BASE: Fogo perto, Aldeia Exemplo: 1 ponto de fogo a 3 km da comunidade, ao sul. Mais 2 \
pontos de 4 a 6 km, a leste. O mais recente foi visto às 15h10 de 02/08.
Exemplo de resposta: {"aviso": "Atenção, Aldeia Exemplo: o satélite viu 1 ponto de fogo perto da \
comunidade, a 3 km, ao sul. A leste, apareceram mais 2 pontos, de 4 a 6 km. O fogo mais recente foi visto \
às 15h10 de 02/08."}

- Responda só com JSON: {"aviso": "..."}"""


@dataclass
class Aviso:
    texto: str  # mensagem inteira, pronta para enviar
    nucleo: str  # o que o satélite viu
    fonte_nucleo: str  # "modelo" ou "fixo"
    fatos: Fatos
    motivos_recusa: list[str] = field(default_factory=list)
    erro_modelo: str | None = None
    copia: bool = False  # o modelo devolveu o texto fixo sem mudar nada


@lru_cache
def orientacao(caminho: str) -> dict:
    return yaml.safe_load(Path(caminho).read_text(encoding="utf-8"))


def _partes_fixas(f: Fatos, caminho_orientacao: str) -> list[str]:
    ori = orientacao(caminho_orientacao)["o_que_fazer"]
    if f.nivel == "nenhum":
        return [texto.AVISO_NENHUM, *ori["sem_fogo"]]
    if f.nivel == "sem_dados":
        return [texto.AVISO_SEM_DADOS, *ori["sem_fogo"]]
    itens = " ".join(ori["com_fogo"])
    parcial = [] if f.dados_completos else [texto.AVISO_PARCIAL]
    return [*parcial, texto.AVISO_FOCO, "O que fazer: " + itens[:1].lower() + itens[1:]]


def _rodape(f: Fatos) -> str:
    if "exemplo" in f.fontes:
        return "Dados fictícios, só para demonstração."
    fontes = []
    if "nasa" in f.fontes:
        fontes.append("NASA FIRMS")
    if "inpe" in f.fontes:
        fontes.append("INPE")
    if not fontes:
        return ""
    sats = ", ".join(f.satelites)
    return f"Dados: {' e '.join(fontes)} ({sats})."


def _ler_json(conteudo: str) -> str:
    conteudo = conteudo.strip()
    conteudo = re.sub(r"^```(?:json)?\s*|\s*```$", "", conteudo)
    dados = json.loads(conteudo)
    aviso = dados.get("aviso") if isinstance(dados, dict) else None
    if not isinstance(aviso, str):
        raise ValueError("JSON sem o campo 'aviso'")
    return aviso.strip()


def redigir_com_modelo(llm, f: Fatos, base: str) -> str:
    from langchain_core.messages import HumanMessage, SystemMessage

    fatos_json = json.dumps(f.to_dict(), ensure_ascii=False)
    msgs = [
        SystemMessage(PROMPT_SISTEMA),
        HumanMessage(f"FATOS:\n{fatos_json}\n\nTEXTO BASE:\n{base}"),
    ]
    resposta = llm.invoke(msgs)
    conteudo = resposta.content if hasattr(resposta, "content") else str(resposta)
    if isinstance(conteudo, list):  # alguns modelos devolvem partes
        conteudo = "".join(p.get("text", "") if isinstance(p, dict) else str(p) for p in conteudo)
    return _ler_json(conteudo)


def montar(f: Fatos, llm=None, caminho_orientacao: str | Path | None = None) -> Aviso:
    """Aviso completo. Com modelo, o núcleo é reescrito e só fica se passar no verificador.

    Sem foco nenhum o texto é sempre o fixo: não há o que o modelo possa melhorar, e é a frase
    em que um erro ("não há fogo") faria mais mal.
    """
    if caminho_orientacao is None:
        from .config import get_settings

        caminho_orientacao = get_settings().orientacao_file
    base = texto.nucleo(f)
    nucleo, fonte, motivos, erro, copia = base, "fixo", [], None, False
    if llm is not None and f.nivel not in ("nenhum", "sem_dados"):
        try:
            redigido = redigir_com_modelo(llm, f, base)
            r = verificar(redigido, f)
            copia = " ".join(redigido.split()) == base
            if copia:
                pass  # nada foi reescrito: continua contando como texto fixo
            elif r.ok:
                nucleo, fonte = redigido, "modelo"
            else:
                motivos = r.motivos
                log.info("texto do modelo recusado: %s", "; ".join(r.motivos))
        except Exception as exc:  # modelo fora do ar, JSON ruim: fica o texto fixo
            erro = redact(f"{type(exc).__name__}: {exc}")[:300]
            log.warning("modelo falhou, usando texto fixo: %s", erro)
    partes = [nucleo, *_partes_fixas(f, str(caminho_orientacao))]
    rodape = _rodape(f)
    if rodape:
        partes.append(rodape)
    return Aviso("\n\n".join(partes), nucleo, fonte, f, motivos, erro, copia)
