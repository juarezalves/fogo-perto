import json

from fogo_perto.avaliacao import modelo_eval
from fogo_perto.texto import nucleo


class EcoLLM:
    """Devolve o próprio texto base: tudo deve ser aprovado."""

    def invoke(self, msgs):
        base = msgs[-1].content.split("TEXTO BASE:\n", 1)[1]

        class R:
            content = json.dumps({"aviso": base})

        return R()


class MentirosoLLM:
    def invoke(self, msgs):
        class R:
            content = json.dumps({"aviso": "Fogo a 99 km, mas está tudo seguro."})

        return R()


def test_eco_conta_como_copia_e_nao_como_aprovado():
    r = modelo_eval.avaliar(EcoLLM(), 60, pausa_s=0)
    assert r["avisos"] == 64 and r["copias_do_texto_fixo"] == 64 and r["aprovados"] == 0


def test_mentiroso_recusado_sempre():
    r = modelo_eval.avaliar(MentirosoLLM(), 10, pausa_s=0)
    assert r["aprovados"] == 0 and r["motivos_recusa"]
    assert nucleo  # o texto fixo continua disponível
