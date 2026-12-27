import json

from fogo_perto import aviso, exemplo, fatos

CENARIOS = {c.id: c for c in exemplo.cenarios()}


def F(cid):
    c = CENARIOS[cid]
    return fatos.calcular(c.comunidade, c.focos, agora=exemplo.AGORA)


class FakeLLM:
    def __init__(self, resposta):
        self.resposta = resposta
        self.chamadas = 0

    def invoke(self, msgs):
        self.chamadas += 1
        if isinstance(self.resposta, Exception):
            raise self.resposta

        class R:
            content = self.resposta

        return R()


def test_sem_modelo_usa_texto_fixo_e_partes_fixas():
    a = aviso.montar(F("c02"))
    assert a.fonte_nucleo == "fixo"
    assert "não é incêndio confirmado" in a.texto
    assert "193" in a.texto
    assert "Dados fictícios" in a.texto


def test_modelo_aprovado():
    bom = "Atenção, Rio das Garças: o satélite viu 3 focos de calor a leste, entre 8 e 9 km do território."
    a = aviso.montar(F("c02"), FakeLLM(json.dumps({"aviso": bom})))
    assert a.fonte_nucleo == "modelo"
    assert a.texto.startswith(bom)
    assert "193" in a.texto  # a orientação continua fixa


def test_modelo_recusado_cai_no_fixo():
    ruim = "Rio das Garças: 3 focos de calor a 2 km a leste, mas pode ficar tranquilo."
    a = aviso.montar(F("c02"), FakeLLM(json.dumps({"aviso": ruim})))
    assert a.fonte_nucleo == "fixo"
    assert a.motivos_recusa
    assert "tranquilo" not in a.texto


def test_json_ruim_e_erro_caem_no_fixo():
    a = aviso.montar(F("c02"), FakeLLM("isto não é json"))
    assert a.fonte_nucleo == "fixo" and a.erro_modelo
    b = aviso.montar(F("c02"), FakeLLM(RuntimeError("503 UNAVAILABLE")))
    assert b.fonte_nucleo == "fixo" and "503" in b.erro_modelo


def test_json_com_cerca_de_codigo():
    bom = "Atenção, Rio das Garças: 3 focos de calor de 8 a 9 km do território, a leste."
    a = aviso.montar(F("c02"), FakeLLM("```json\n" + json.dumps({"aviso": bom}) + "\n```"))
    assert a.fonte_nucleo == "modelo"


def test_sem_foco_nao_chama_o_modelo():
    llm = FakeLLM(json.dumps({"aviso": "qualquer coisa"}))
    a = aviso.montar(F("c01"), llm)
    assert llm.chamadas == 0
    assert "não viu foco" in a.texto
    assert "Nuvem e fumaça" in a.texto


def test_rodape_com_fontes_reais():
    f = F("c02")
    f.fontes = ["inpe", "nasa"]
    f.satelites = ["GOES-19", "NOAA-20"]
    assert "Dados: NASA FIRMS e INPE (GOES-19, NOAA-20)." in aviso.montar(f).texto


def test_exemplo_das_instrucoes_passa_no_verificador():
    import re

    from fogo_perto import texto
    from fogo_perto.modelos import Fatos, Grupo
    from fogo_perto.verificador import verificar

    f = Fatos("Aldeia Exemplo", "aldeia", True, "perto", 10, 24, 3, 0, 3,
              grupos=[Grupo("sul", 1, 3, 3, n_focos=1), Grupo("leste", 2, 4, 6, n_focos=2)], hora="15h10", data="02/08")
    assert texto.nucleo(f) in aviso.PROMPT_SISTEMA
    exemplo_resposta = json.loads(re.search(r'\{"aviso": "Atenção.*?"\}', aviso.PROMPT_SISTEMA)[0])["aviso"]
    r = verificar(exemplo_resposta, f)
    assert r.ok, r.motivos


def test_copia_do_texto_fixo_nao_conta_como_texto_do_modelo():
    from fogo_perto import texto

    a = aviso.montar(F("c12"), FakeLLM(json.dumps({"aviso": texto.nucleo(F("c12"))})))
    assert a.copia and a.fonte_nucleo == "fixo" and not a.motivos_recusa
