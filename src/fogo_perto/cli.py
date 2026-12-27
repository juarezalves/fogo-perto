"""Linha de comando do fogo-perto."""

from __future__ import annotations

import argparse
import json
import logging
import sys
from datetime import UTC, date, datetime, timedelta

from . import aviso, comunidades, exemplo, fatos, fontes

# Caixas (oeste, sul, leste, norte) aproximadas dos estados, com folga.
CAIXAS_UF = {
    "PA": (-59.0, -10.0, -46.0, 2.7),
    "AM": (-74.0, -9.9, -56.0, 2.3),
    "AC": (-74.0, -11.2, -66.5, -7.1),
    "RO": (-66.9, -13.8, -59.7, -7.9),
    "RR": (-64.9, -1.6, -58.8, 5.3),
    "AP": (-54.9, -1.3, -49.8, 4.5),
    "TO": (-50.8, -13.5, -45.6, -5.1),
    "MA": (-48.8, -10.3, -41.7, -1.0),
    "MT": (-61.7, -18.1, -50.2, -7.3),
}


def _llm(sem_modelo: bool):
    if sem_modelo:
        return None
    from .config import get_settings
    from .llm import build_llm, redact

    try:
        return build_llm(get_settings())
    except Exception as exc:  # pacote ou chave faltando: segue com o texto fixo
        print(f"(sem modelo: {type(exc).__name__}: {redact(str(exc))})", file=sys.stderr)
        return None


def _agora(texto: str | None) -> datetime:
    if not texto:
        return datetime.now(UTC)
    d = datetime.fromisoformat(texto)
    return d if d.tzinfo else d.replace(tzinfo=UTC)


def cmd_exemplo(a) -> int:
    llm = _llm(a.sem_modelo)
    for c in exemplo.cenarios():
        if a.cenario and c.id != a.cenario:
            continue
        f = fatos.calcular(c.comunidade, c.focos, agora=exemplo.AGORA)
        av = aviso.montar(f, llm)
        print(f"== {c.id}: {c.descricao} (texto {av.fonte_nucleo})\n{av.texto}\n")
    return 0


def cmd_alertar(a) -> int:
    from .config import get_settings

    s = get_settings()
    coms = comunidades.carregar(a.comunidades)
    if a.busca:
        coms = comunidades.buscar(coms, a.busca)
    if not coms:
        print("nenhuma comunidade encontrada", file=sys.stderr)
        return 1
    agora = _agora(a.agora)
    raio, janela = a.raio or s.raio_km, a.janela or s.janela_h
    if a.focos:
        lista, completa = fontes.ler_csv_proprio(a.focos), True
    else:
        c = fontes.consultar(agora, _caixa_de(coms, raio), s.firms_map_key, janela)
        lista, completa = c.focos, c.completa
    llm = _llm(a.sem_modelo)
    saida = []
    for c in coms:
        f = fatos.calcular(c, lista, agora=agora, raio_km=raio, janela_h=janela, perto_km=s.perto_km, dados_completos=completa)
        if a.so_com_fogo and f.nivel == "nenhum":
            continue
        av = aviso.montar(f, llm)
        if a.json:
            saida.append({"comunidade": c.nome, "nivel": f.nivel, "aviso": av.texto, "fonte_texto": av.fonte_nucleo, "fatos": f.to_dict()})
        else:
            print(f"== {c.nome} ({f.nivel}, texto {av.fonte_nucleo})\n{av.texto}\n")
    if a.json:
        print(json.dumps(saida, ensure_ascii=False, indent=2))
    return 0


def _caixa_de(coms, folga_km: float):
    from shapely.ops import unary_union

    from .geo import caixa_com_folga

    return caixa_com_folga(unary_union([c.geometria for c in coms]), folga_km + 2)


def cmd_baixar_comunidades(a) -> int:
    if a.fonte == "funai":
        coms = comunidades.baixar_funai_tis(a.uf)
    elif a.fonte == "cnuc":
        coms = comunidades.baixar_cnuc(a.uf)
    else:
        raise SystemExit("fonte desconhecida")
    n = comunidades.salvar_geojson(coms, a.saida)
    print(f"{n} comunidades gravadas em {a.saida}")
    return 0


def cmd_baixar_focos_historico(a) -> int:
    from .config import get_settings

    key = get_settings().firms_map_key
    if not key:
        print("falta FIRMS_MAP_KEY no .env (chave grátis em firms.modaps.eosdis.nasa.gov/api/map_key)", file=sys.stderr)
        return 1
    caixa = CAIXAS_UF[a.uf] if a.uf else tuple(float(x) for x in a.bbox.split(","))
    inicio, fim = date.fromisoformat(a.inicio), date.fromisoformat(a.fim)
    todos = []
    d = inicio
    while d <= fim:
        dias = min(fontes.FIRMS_MAX_DIAS, (fim - d).days + 1)
        for fonte in a.fontes.split(","):
            lote = fontes.baixar_firms(key, caixa, dias=dias, fontes=(fonte,), data=d)
            todos += lote
            print(f"{fonte} {d} +{dias} dias: {len(lote)} focos", file=sys.stderr)
        d += timedelta(days=dias)
    n = fontes.salvar_csv(todos, a.saida)
    print(f"{n} focos gravados em {a.saida}")
    return 0


def cmd_converter_inpe(a) -> int:
    caixa = CAIXAS_UF[a.uf] if a.uf else (tuple(float(x) for x in a.bbox.split(",")) if a.bbox else None)
    todos = []
    for caminho in a.entrada:
        with open(caminho, "rb") as fh:
            lista = fontes.ler_inpe(fh.read().decode("latin-1"))
        todos += fontes.na_caixa(lista, caixa) if caixa else lista
    n = fontes.salvar_csv(todos, a.saida)
    print(f"{n} focos gravados em {a.saida}")
    return 0


def cmd_avaliar(a) -> int:
    from .avaliacao import calculo, verificador_eval
    from .config import get_settings

    s = get_settings()
    cc = calculo.conferir_cenarios()
    cd = calculo.conferir_distancias(a.sorteados)
    print(f"Cálculo: {cc['conferencias'] - len(cc['falhas'])}/{cc['conferencias']} conferências em {cc['cenarios']} cenários fixos")
    for falha in cc["falhas"]:
        print("  falha:", falha)
    print(f"Distância contra força bruta: {cd['focos']} focos, erro máximo {cd['erro_max_m']} m, mediano {cd['erro_mediano_m']} m")
    for nome, r in (("fixos (usados para ajustar as regras)", verificador_eval.avaliar(s.textos_eval_file)),
                    (f"sorteados ({a.sorteados}, semente {a.semente})", verificador_eval.avaliar_sorteados(a.sorteados, a.semente))):
        print(f"\nVerificador, cenários {nome}:")
        print(f"  textos bons aceitos: {r['bons_ok']}/{r['bons_total']}")
        print(f"  textos errados recusados: {r['ruins_pegos']}/{r['ruins_total']}")
        for tipo, (p, t) in r["por_tipo"].items():
            print(f"    {tipo}: {p}/{t}")
        if a.erros:
            for x in r["recusas_bons"]:
                print("  bom recusado:", x)
            for tipo, lista in r["escapes"].items():
                for x in lista:
                    print(f"  escapou ({tipo}):", x)
    if a.modelo:
        from .avaliacao import modelo_eval

        llm = _llm(False)
        if llm is None:
            print("\nModelo: configure LLM_MODEL e a chave no .env", file=sys.stderr)
            return 1
        r = modelo_eval.avaliar(llm, a.sorteados, semente=a.semente, pausa_s=a.pausa, progresso=lambda cid, f: print(f"  {cid}: {f}", file=sys.stderr))
        print(f"\nModelo ({s.llm_model}): {r['aprovados']} de {r['avisos'] - r['falhas_do_modelo']} avisos aprovados pelo verificador "
              f"({r['taxa_aprovacao']}), {r['copias_do_texto_fixo']} iguais ao texto fixo, {r['falhas_do_modelo']} falhas do modelo, tamanho médio {r['tamanho_medio']} caracteres")
        for m, n in r["motivos_recusa"].items():
            print(f"    recusa: {m}: {n}")
        for x in r["exemplos_recusa"]:
            print("    exemplo:", x)
    return 0


def cmd_avaliar_historico(a) -> int:
    from .avaliacao import historico

    coms = comunidades.carregar(a.comunidades)
    focos = fontes.ler_csv_proprio(a.focos)
    for extra in a.focos_extra or []:
        focos += fontes.ler_csv_proprio(extra)
    cics = historico.ler_cicatrizes(a.cicatrizes)
    r = historico.avaliar(
        coms, focos, cics, date.fromisoformat(a.inicio), date.fromisoformat(a.fim),
        raios=tuple(int(x) for x in a.raios.split(",")), fontes=tuple(a.fontes.split(",")),
        progresso=lambda f, r: print(f"  {f}, {r} km pronto", file=sys.stderr),
    )
    print(f"{r['comunidades']} comunidades, {r['dias']} dias, {r['focos']} focos, {r['cicatrizes']} cicatrizes\n")
    print("| Focos | Raio | Alertas | Confirmados | Precisão | Dias de queima | Com alerta | Cobertura |")
    print("|---|---|---|---|---|---|---|---|")
    for x in r["resultados"].values():
        print(f"| {x['fonte']} | {x['raio_km']} km | {x['alertas']} | {x['confirmados']} | {x['precisao']} | "
              f"{x['dias_de_queima']} | {x['dias_de_queima_com_alerta']} | {x['cobertura']} |")
    if a.saida:
        with open(a.saida, "w", encoding="utf-8") as fh:
            json.dump(r, fh, ensure_ascii=False, indent=2)
    return 0


def main(argv: list[str] | None = None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    logging.basicConfig(level=logging.WARNING, format="%(levelname)s %(message)s")
    p = argparse.ArgumentParser(prog="fogo-perto", description="Alerta de fogo perto de comunidades da Amazônia.")
    sub = p.add_subparsers(dest="cmd", required=True)

    e = sub.add_parser("exemplo", help="avisos dos cenários fictícios")
    e.add_argument("--cenario")
    e.add_argument("--sem-modelo", action="store_true")
    e.set_defaults(f=cmd_exemplo)

    al = sub.add_parser("alertar", help="aviso para comunidades com os focos de agora")
    al.add_argument("--comunidades", required=True, help="GeoJSON, .zip de shapefile ou CSV de pontos")
    al.add_argument("--busca", help="parte do nome da comunidade")
    al.add_argument("--focos", help="CSV do fogo-perto (sem ele, baixa do INPE e, com chave, da NASA)")
    al.add_argument("--raio", type=int)
    al.add_argument("--janela", type=int)
    al.add_argument("--agora", help="data e hora em ISO, em UTC se não tiver fuso")
    al.add_argument("--so-com-fogo", action="store_true")
    al.add_argument("--sem-modelo", action="store_true")
    al.add_argument("--json", action="store_true")
    al.set_defaults(f=cmd_alertar)

    bc = sub.add_parser("baixar-comunidades", help="terras indígenas (Funai) ou unidades de conservação (MMA)")
    bc.add_argument("--fonte", choices=["funai", "cnuc"], default="funai")
    bc.add_argument("--uf", default="PA")
    bc.add_argument("--saida", required=True)
    bc.set_defaults(f=cmd_baixar_comunidades)

    bf = sub.add_parser("baixar-focos-historico", help="focos do arquivo histórico da NASA (precisa de FIRMS_MAP_KEY)")
    bf.add_argument("--inicio", required=True)
    bf.add_argument("--fim", required=True)
    bf.add_argument("--uf", default="PA")
    bf.add_argument("--bbox", help="oeste,sul,leste,norte (no lugar de --uf)")
    bf.add_argument("--fontes", default="VIIRS_SNPP_SP")
    bf.add_argument("--saida", required=True)
    bf.set_defaults(f=cmd_baixar_focos_historico)

    ci = sub.add_parser("converter-inpe", help="converte CSVs do INPE (mensal, diário) para o formato do fogo-perto")
    ci.add_argument("--entrada", nargs="+", required=True)
    ci.add_argument("--uf")
    ci.add_argument("--bbox")
    ci.add_argument("--saida", required=True)
    ci.set_defaults(f=cmd_converter_inpe)

    av = sub.add_parser("avaliar", help="confere o cálculo, o verificador e, com --modelo, o texto do LLM")
    av.add_argument("--sorteados", type=int, default=60)
    av.add_argument("--semente", type=int, default=2026, help="7 foi usada para ajustar o verificador; 2026 não")
    av.add_argument("--modelo", action="store_true")
    av.add_argument("--pausa", type=float, default=5.0, help="segundos entre chamadas ao modelo")
    av.add_argument("--erros", action="store_true")
    av.set_defaults(f=cmd_avaliar)

    ah = sub.add_parser("avaliar-historico", help="alertas de uma temporada contra as cicatrizes de queimada")
    ah.add_argument("--comunidades", required=True)
    ah.add_argument("--focos", required=True)
    ah.add_argument("--focos-extra", nargs="*")
    ah.add_argument("--cicatrizes", required=True)
    ah.add_argument("--inicio", required=True)
    ah.add_argument("--fim", required=True)
    ah.add_argument("--raios", default="5,10,20")
    ah.add_argument("--fontes", default="viirs,goes,todos")
    ah.add_argument("--saida")
    ah.set_defaults(f=cmd_avaliar_historico)

    a = p.parse_args(argv)
    return a.f(a)


if __name__ == "__main__":
    raise SystemExit(main())
