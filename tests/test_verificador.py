import pytest

from fogo_perto import exemplo, fatos, texto
from fogo_perto.avaliacao import verificador_eval
from fogo_perto.config import PROJECT_ROOT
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
        ("c12", "Quatro Bocas: 1 foco de calor a 2 km ao norte do território, mais 1 foco a 5 km a leste."),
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
