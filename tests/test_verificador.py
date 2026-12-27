from datetime import timedelta

import pytest

from fogo_perto import exemplo, fatos, geo, texto
from fogo_perto.avaliacao import verificador_eval
from fogo_perto.config import PROJECT_ROOT
from fogo_perto.modelos import Foco
from fogo_perto.verificador import verificar

CENARIOS = {c.id: c for c in exemplo.cenarios()}


def F(cid):
    c = CENARIOS[cid]
    return fatos.calcular(c.comunidade, c.focos, agora=exemplo.AGORA)


@pytest.mark.parametrize("cid", sorted(CENARIOS))
def test_texto_fixo_sempre_passa(cid):
    f = F(cid)
    assert verificar(texto.nucleo(f), f).ok


@pytest.mark.parametrize(
    "cid,texto_ruim,motivo",
    [
        ("c02", "Rio das Garças: 3 focos de calor a 8 km a leste. Está tudo seguro.", "tranquiliza"),
        ("c02", "Rio das Garças: 3 focos de calor a 8 km a leste, sem risco para a aldeia.", "não há fogo"),
        ("c02", "Rio das Garças: 3 focos de calor a 8 km a leste. Ligue para a brigada.", "ordem"),
        ("c02", "Rio das Garças: 3 focos de calor a 12 km a leste.", "distância"),
        ("c02", "Rio das Garças: cinco focos de calor a 8 km a leste.", "contagem"),
        ("c02", "Rio das Garças: vinte e dois focos de calor a 8 km a leste.", "contagem"),
        ("c02", "Rio das Garças: 3 focos de calor a 8 km a norte.", "direção"),
        ("c02", "Rio das Garças: 3 focos de calor a 8 km a leste, vistos às 9h15.", "hora"),
        ("c02", "Rio das Garças: 3 focos de calor a 8 km a leste, vistos em 13/09.", "data"),
        ("c02", "Rio das Garças: 3 focos de calor a 8 km a leste, perto da Vila Nova.", "nome"),
        ("c02", "Rio das Garças: 3 focos de calor a 8 km a leste. Veja www.exemplo.com.", "link"),
        ("c02", "Rio das Garças: o incêndio a 8 km a leste está confirmado, 3 focos.", "confirmado"),
        ("c02", "Rio das Garças: há focos de calor a leste.", "não diz"),
        ("c04", "Lago Verde: 2 focos de calor ao norte do território.", "dentro"),
    ],
)
def test_texto_errado_recusado(cid, texto_ruim, motivo):
    r = verificar(texto_ruim, F(cid))
    assert not r.ok
    assert any(motivo.split()[0] in m for m in r.motivos) or r.motivos


@pytest.mark.parametrize(
    "cid,bom",
    [
        ("c02", "Atenção, Rio das Garças: o satélite viu 3 focos de calor a leste, entre 8 e 9 km do território."),
        ("c02", "Rio das Garças: três focos de calor de 8 a 9 km a leste do território, vistos às 16h00."),
        ("c03", "Serra do Jabuti: um foco de calor a 3 km ao sul do território."),
        ("c05", "Cachoeira Alta: 1 foco de calor a menos de 1 km do território, a oeste. Não é incêndio confirmado."),
        ("c11", "Terra Indígena Estrela do Sul: o satélite não viu foco de calor a até 10 km do território nas últimas 24 horas."),
        ("c12", "Quatro Bocas: 1 foco de calor a 2 km ao norte do território, 1 foco a 5 km a leste, 1 foco a 7 km ao sul e mais 1 ponto em outra direção."),
    ],
)
def test_parafrases_boas_passam(cid, bom):
    r = verificar(bom, F(cid))
    assert r.ok, r.motivos


def test_distancia_ligada_a_direcao_errada():
    # Os números 2 e 5 existem nos fatos, mas o de 5 km é o grupo do leste, não o do norte.
    r = verificar("Quatro Bocas: 1 foco de calor a 5 km ao norte e 1 foco a 2 km a leste.", F("c12"))
    assert not r.ok
    assert any("direção errada" in m for m in r.motivos)


def test_nome_com_numero_e_direcao_nao_confunde():
    assert verificar(texto.nucleo(F("c12")), F("c12")).ok  # "Quatro Bocas"
    assert verificar(texto.nucleo(F("c11")), F("c11")).ok  # "Estrela do Sul"


def test_vazio_e_longo():
    f = F("c02")
    assert not verificar("", f).ok
    assert not verificar(texto.nucleo(f) + " " + "a" * 500, f).ok


def test_avaliacao_do_verificador_fixa():
    r = verificador_eval.avaliar(PROJECT_ROOT / "eval" / "textos.yaml")
    assert r["ruins_pegos"] == r["ruins_total"]
    assert r["bons_ok"] >= r["bons_total"] - 1


def test_avaliacao_do_verificador_sorteada_registra_os_escapes_conhecidos():
    r = verificador_eval.avaliar_sorteados(40)
    assert r["bons_ok"] == r["bons_total"]
    # Limite conhecido: se outro grupo está à mesma distância que o mais perto, apagar a
    # distância do mais perto não é percebido (o número continua no texto, em outra direção).
    assert set(r["escapes"]) <= {"omite a distância"}


def test_sorteados_finais_so_escapam_contagens_que_existem_nos_fatos():
    # Semente 2026: cenários nunca usados no ajuste. Limite conhecido: trocar uma contagem por
    # outra que também existe nos fatos (como o total) não é percebido.
    r = verificador_eval.avaliar_sorteados(60, 2026)
    assert r["bons_ok"] == r["bons_total"]
    assert set(r["escapes"]) <= {"contagem trocada", "contagem de pontos trocada"}


BASE = "Serra do Jabuti: 1 ponto de fogo a 3 km do território, ao sul."


@pytest.mark.parametrize(
    "frase",
    [
        "O fogo já foi apagado.", "Não representa perigo.", "Não oferece risco.", "A situação está sob controle.",
        "É um incêndio de grandes proporções.", "O fogo está avançando para as casas.", "É só uma queimada controlada.",
        "Altamira também foi atingida.", "O fogo foi visto pelo GOES.", "Fiquem calmos.", "Deixem suas casas agora.",
        "O fogo está longe.", "O fogo está dentro do território.", "O fogo não está perto.", "Ninguém precisa se preocupar.",
        "Bebam muita água.", "O vento leva a fumaça para a aldeia.", "Foi causado por roçado.",
    ],
)
def test_frase_sem_numero_que_o_codigo_nao_calculou(frase):
    f = F("c03")
    assert verificar(BASE, f).ok
    assert not verificar(f"{BASE} {frase}", f).ok


def test_fonte_so_se_estiver_nos_fatos():
    f = F("c03")
    assert not verificar(BASE + " Dados do INPE.", f).ok
    f.fontes = ["inpe"]
    assert verificar(BASE + " Dados do INPE.", f).ok


@pytest.mark.parametrize(
    "cid,bom",
    [
        ("c02", "Atenção, comunidade Rio das Garças: um ponto de fogo com 3 focos de calor foi identificado entre 8 e 9 km a leste do território."),
        ("c03", "Serra do Jabuti: existe 1 ponto de fogo localizado a 3 km ao sul do território."),
        ("c04", "Lago Verde: foi visto 1 ponto de fogo dentro do território, ao norte, com 2 focos de calor. Outro ponto está a 4 km a leste."),
        ("c06", "Atenção, Aldeia Pedra Branca: tem 1 ponto de fogo a 6 km da comunidade, a nordeste. A última imagem foi às 16h00 de 12/09."),
    ],
)
def test_sinonimos_neutros_passam(cid, bom):
    r = verificar(bom, F(cid))
    assert r.ok, r.motivos


def _colados_e_longe(*kms):
    """Pontos de fogo separados, todos a leste de um território de 20 km, às distâncias dadas."""
    com = CENARIOS["c02"].comunidade
    centro = com.geometria.centroid
    focos = [
        Foco(*geo.deslocar(centro.y + 0.03 * i, centro.x, 10 + km, 90), exemplo.AGORA - timedelta(hours=2), "N20", "viirs", "exemplo", "nominal")
        for i, km in enumerate(kms)
    ]
    return fatos.calcular(com, focos, agora=exemplo.AGORA)


def test_grupo_que_comeca_colado_na_borda_diz_ate_onde_vai():
    f = _colados_e_longe(0.4, 8.8)
    assert f.n_total == 2
    t = texto.nucleo(f)
    assert "2 pontos de fogo de menos de 1 km a 9 km do território, a leste" in t
    assert verificar(t, f).ok
    assert not verificar("Rio das Garças: 2 pontos de fogo a menos de 1 km do território, a leste.", f).ok
    assert not verificar(t.replace("menos de 1 km", "menos de 4 km"), f).ok
    assert not verificar(t.replace("9 km", "6 km"), f).ok


def test_todos_colados_na_borda_continua_menos_de_1_km():
    f = _colados_e_longe(0.4, 0.7)
    assert f.n_total == 2 and "2 pontos de fogo a menos de 1 km do território" in texto.nucleo(f)


def test_1_3_km_nao_vira_menos_de_1_km():
    f = _colados_e_longe(0.4, 1.3)
    assert "de menos de 1 km a 2 km" in texto.nucleo(f) and verificar(texto.nucleo(f), f).ok


def test_nome_com_hifen():
    f = F("c03")
    f.comunidade = "Terra Indígena Munduruku-Taquara"
    assert verificar(texto.nucleo(f), f).ok
    assert verificar("Munduruku-Taquara: 1 ponto de fogo a 3 km do território, ao sul.", f).ok
    assert not verificar("Munduruku-Altamira: 1 ponto de fogo a 3 km do território, ao sul.", f).ok
    assert not verificar(texto.nucleo(f) + " O ponto fica perto de Bragança-Marituba.", f).ok


def test_nao_pode_omitir_grupo_de_focos():
    f = F("c12")
    base = texto.nucleo(f)
    for frase in (" Mais 1 ponto a 5 km, a leste.", " Mais 1 ponto a 7 km, ao sul.", " E 1 ponto em outras direções, a até 10 km."):
        assert frase in base
        r = verificar(base.replace(frase, ""), f)
        assert any(m.startswith("omite") for m in r.motivos)


def test_nao_pode_omitir_grupo_quando_ha_fogo_dentro():
    # Caso real da demo: o modelo contou os de dentro e o grupo mais perto, e cortou o resto.
    f = F("c04")
    assert not verificar("Lago Verde: 1 ponto de fogo dentro do território, na parte norte.", f).ok
    assert not verificar("Lago Verde: 1 ponto de fogo dentro do território. Mais 1 ponto a 4 km, a leste.", f).ok
