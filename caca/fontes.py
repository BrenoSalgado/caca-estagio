"""De onde vêm as vagas. Tudo aqui é código comum: nenhum modelo é chamado."""
import json
import re
from datetime import date, timedelta
from urllib.parse import quote

from .paginas import PaginaFalhou, baixar, links_de, texto_de

EU_DEV = "https://eu.dev.br"
REPOSITORIOS = ["backend-br/vagas", "frontendbr/vagas", "datascience-br/vagas", "react-brasil/vagas",
                "qa-brasil/vagas", "pydevbr/vagas", "androiddevbr/vagas", "phpdevbr/vagas"]
DE_COMPUTACAO = re.compile(r"software|desenvolv|developer|dados|\bdata\b|\bi\.?a\b|\bai\b|\bti\b|tecnologia|program|"
                           r"full.?stack|back.?end|front.?end|cloud|devops|\bqa\b|\bbi\b|business intelligence|"
                           r"sistemas de informa", re.I)


def _eu_dev(desde):
    _, codigo = baixar(f"{EU_DEV}/vagas/nivel/estagio/")
    for bloco in codigo.split("<li class=job-row ")[1:]:
        m = re.search(r"job-row__title href=([^\s>]+)>(.*?)</a>.*?job-row__company>(.*?)</span>.*?datetime=(\S+)", bloco, re.S)
        if m and m[4] >= desde:
            modo = re.search(r"data-mod=(\w+)", bloco)
            yield {"titulo": texto_de(m[2]), "empresa": texto_de(m[3]), "link": EU_DEV + m[1], "publicada": m[4],
                   "modalidade": modo[1] if modo else "", "fonte": "eu.dev.br"}


def _github(desde):
    busca = f"estágio in:title state:open created:>={desde} " + " ".join("repo:" + r for r in REPOSITORIOS)
    _, corpo = baixar("https://api.github.com/search/issues?per_page=50&q=" + quote(busca))
    for i in json.loads(corpo)["items"]:
        texto = i["body"] or ""
        oficial = re.search(r"https?://[^\s)>\]]+", re.split(r"(?i)como se candidatar", texto)[-1])
        yield {"titulo": i["title"], "empresa": "", "link": i["html_url"], "publicada": i["created_at"][:10],
               "modalidade": "remoto" if "remoto" in (i["title"] + texto).lower() else "", "fonte": "GitHub",
               "texto": texto, "oficial": oficial[0] if oficial else None}


def chave_de(vaga):
    """A mesma vaga sai em vários lugares. O que não muda é o link oficial ou, sem ele, empresa e título."""
    if vaga.get("oficial"):
        return vaga["oficial"].rstrip("/")
    return re.sub(r"\W+", "-", f"{vaga['empresa']} {vaga['titulo']}".lower()).strip("-")


def coletar(ja_vistas=frozenset(), dias=45, limite=24):
    """Vagas novas de computação, remotas primeiro. Devolve (vagas, avisos)."""
    desde, vagas, avisos = (date.today() - timedelta(days=dias)).isoformat(), [], []
    for nome, fonte in (("GitHub", _github), ("eu.dev.br", _eu_dev)):
        try:
            vagas += fonte(desde)
        except (PaginaFalhou, ValueError, KeyError) as e:
            avisos.append(f"Não consegui ler {nome}: {e}")
    vagas.sort(key=lambda v: (v["modalidade"] == "remoto", v["publicada"]), reverse=True)
    novas = {}
    for v in vagas:
        if DE_COMPUTACAO.search(v["titulo"]) and chave_de(v) not in ja_vistas:
            novas.setdefault(chave_de(v), {**v, "chave": chave_de(v)})
    return list(novas.values())[:limite], avisos


def completar(vaga):
    """Baixa o texto do anúncio, se a listagem não trouxe."""
    if not vaga.get("texto"):
        final, codigo = baixar(vaga["link"])
        vaga["texto"] = re.split(r"\nSalvar vaga\n|\nVagas parecidas", texto_de(codigo))[0]
        vaga["oficial"] = next((u for u, r in links_de(codigo, final).items() if "candidatar no site" in r.lower()), None)
    return vaga
