"""Mede quem acerta mais: regras, uma pergunta ao Claude, um roteiro fixo ou o agente.

    python avaliar.py                       agente com o modelo pequeno, nas vagas de treino
    python avaliar.py --parte prova         nas vagas que ficaram guardadas para o fim
    python avaliar.py --quem pergunta       só pergunta ao Claude, com o texto do anúncio
    python avaliar.py --quem roteiro        anúncio + site da empresa, numa pergunta só
    python avaliar.py --quem regras         palavras-chave, sem IA
    python avaliar.py --parte suas          vagas reais que você marcou no painel como certas ou erradas
"""
import argparse
import json
import re
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from caca.agente import REGRAS, investigar
from caca.memoria import Memoria
from caca.modelo import RESPOSTA_UNICA, Claude, ModeloFalhou
from caca.paginas import PaginaFalhou
from vagas_de_teste import CASOS, abrir_de

AQUI = Path(__file__).resolve().parent


# ---------------------------------------------------------------- os quatro concorrentes
def agente(caso, modelo, passos):
    return investigar(caso["vaga"], caso["perfil"], caso["hoje"], modelo, abrir_de(caso["paginas"]), passos.append)


def _uma_pergunta(caso, modelo, **material):
    pedido = {"hoje": caso["hoje"], "perfil_do_estudante": caso["perfil"], "titulo": caso["vaga"]["titulo"],
              "empresa": caso["vaga"]["empresa"], "texto_do_anuncio": caso["vaga"]["texto"], **material}
    instrucoes = "Você recebe UMA vaga de estágio e diz se ela merece o tempo de um estudante brasileiro.\n\n" + REGRAS
    resposta, custo = modelo.proximo_passo(instrucoes, pedido, RESPOSTA_UNICA)
    return {**resposta, "custo": custo}


def pergunta(caso, modelo, passos):
    return _uma_pergunta(caso, modelo)


def roteiro(caso, modelo, passos):
    try:
        site = abrir_de(caso["paginas"])(caso["vaga"]["oficial"])[0]
        site = site if len(site) >= 200 else "NÃO ABRIU: a página veio quase vazia."
    except PaginaFalhou as e:
        site = f"NÃO ABRIU: {e}"
    return _uma_pergunta(caso, modelo, texto_do_site_da_empresa=site)


def regras(caso, modelo, passos):
    perfil, anuncio = caso["perfil"], caso["vaga"]["texto"]
    try:
        site = abrir_de(caso["paginas"])(caso["vaga"]["oficial"])[0]
    except PaginaFalhou:
        return {"decisao": "conferir"}
    if len(site) < 200:
        return {"decisao": "conferir"}
    t = (anuncio + "\n" + site).lower()
    if re.search(r"banco de talentos|cadastro cont[ií]nuo", t):
        return {"decisao": "banco"}
    for criterio, padrao in (("encerrada", r"encerrad|não está mais|concluído|closed"),
                             ("cobra_dinheiro", r"\btaxa\b|investimento de|adquire"),
                             ("nao_e_estagio", r"\bpj\b|\bclt\b|44h|40 horas|8 horas por dia|anos de experiência"),
                             ("ingles", r"inglês (fluente|avançado)|advanced english")):
        if re.search(padrao, t):
            return {"decisao": "descartar", "criterio": criterio}
    if re.search(r"presencial|híbrid", t):
        if not perfil["cidade"]:
            return {"decisao": "perguntar", "campos": ["cidade"]}
        if perfil["cidade"].lower() not in t:
            return {"decisao": "descartar", "criterio": "cidade"}
    if re.search(r"formatura|graduating", t) and not perfil["formatura"]:
        return {"decisao": "perguntar", "campos": ["formatura"]}
    if not perfil["habilidades"]:
        return {"decisao": "perguntar", "campos": ["habilidades"]}
    if not any(h.lower() in t for h in perfil["habilidades"]):
        return {"decisao": "descartar", "criterio": "habilidades"}
    return {"decisao": "vale"}


# ---------------------------------------------------------------- a correção da prova
def corrigir(caso, fim):
    """Compara com o gabarito. Os dois erros que doem são contados à parte."""
    detalhes = {"descartar": [fim.get("criterio")], "perguntar": fim.get("campos")}.get(fim["decisao"]) or [None]
    respostas = [":".join(x for x in (fim["decisao"], d) if x) for d in detalhes]
    verdade = caso["certo"][0].split(":")[0]
    return {"disse": ", ".join(respostas), "certo": any(r in caso["certo"] for r in respostas),
            "furada_passou": fim["decisao"] == "vale" and verdade != "vale",
            "boa_perdida": fim["decisao"] in ("descartar", "banco") and verdade in ("vale", "perguntar", "conferir")}


def suas_vagas():
    """Cada vaga que você conferiu no painel vira caso de teste, com as páginas como estavam no dia."""
    memoria = Memoria(AQUI / "dados" / "caca.db")
    return [{"id": f"sua-{n:02}", "armadilha": "vaga real", "certo": [v["gabarito"]["decisao"]], "perfil": v["gabarito"]["perfil"],
             "hoje": v["gabarito"]["quando"], "vaga": v, "paginas": memoria.paginas(v["chave"])}
            for n, v in enumerate((v for v in memoria.vagas() if v["gabarito"]), 1)]


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--quem", choices=["agente", "roteiro", "pergunta", "regras"], default="agente")
    p.add_argument("--modelo", choices=["pequeno", "grande"], default="pequeno")
    p.add_argument("--parte", choices=["treino", "prova", "suas"], default="treino")
    p.add_argument("--repetir", type=int, default=1)
    p.add_argument("--paralelo", type=int, default=8)
    a = p.parse_args()
    sys.stdout.reconfigure(encoding="utf-8")
    casos = suas_vagas() if a.parte == "suas" else [c for c in CASOS if c["parte"] == a.parte]
    if not casos:
        sys.exit("Nenhuma vaga conferida ainda. No painel, abra uma vaga e diga se o agente acertou.")
    modelo, inicio = Claude(a.modelo), time.time()

    def rodar(caso):
        passos, t = [], time.time()
        try:
            fim = globals()[a.quem](caso, modelo, passos)
        except ModeloFalhou as e:
            fim = {"decisao": "falhou", "motivo": str(e)}
        if a.parte == "suas":
            fim.pop("criterio", None), fim.pop("campos", None)    # você confere a decisão, não o detalhe
        return {"id": caso["id"], "armadilha": caso["armadilha"], "esperado": caso["certo"], **corrigir(caso, fim),
                "motivo": fim.get("motivo", ""), "custo": fim.get("custo", 0), "segundos": round(time.time() - t, 1),
                "bloqueios": [x["resultado"] for x in passos if x["bloqueado"]], "chamadas": sum(x["n"] > 0 for x in passos) or 1,
                "rascunho": fim.get("rascunho", "")}

    with ThreadPoolExecutor(a.paralelo) as equipe:
        linhas = list(equipe.map(rodar, casos * a.repetir))
    for l in linhas:
        if not l["certo"]:
            print(f"ERROU {l['id']} ({l['armadilha']}): esperado {'|'.join(l['esperado'])}, disse {l['disse']}. {l['motivo'][:230]}")
    n = len(linhas)
    resumo = {"quem": a.quem, "modelo": modelo.nome if a.quem != "regras" else "nenhum", "parte": a.parte, "vagas": n,
              "certas": sum(l["certo"] for l in linhas), "furadas_que_passaram": sum(l["furada_passou"] for l in linhas),
              "boas_perdidas": sum(l["boa_perdida"] for l in linhas), "falhas": sum(l["disse"] == "falhou" for l in linhas),
              "bloqueios": sum(len(l["bloqueios"]) for l in linhas), "chamadas": sum(l["chamadas"] for l in linhas),
              "custo_por_vaga_usd": round(sum(l["custo"] for l in linhas) / n, 5),
              "segundos_por_vaga": round(sum(l["segundos"] for l in linhas) / n, 1), "segundos_total": round(time.time() - inicio)}
    print(json.dumps(resumo, ensure_ascii=False))
    pasta = AQUI / "avaliacoes"
    pasta.mkdir(exist_ok=True)
    nome = f"{time.strftime('%Y%m%d-%H%M%S')}-{a.parte}-{a.quem}" + ("" if a.quem == "regras" else f"-{a.modelo}")
    (pasta / f"{nome}.json").write_text(json.dumps({"resumo": resumo, "vagas": linhas}, ensure_ascii=False, indent=1), encoding="utf-8")


if __name__ == "__main__":
    main()
