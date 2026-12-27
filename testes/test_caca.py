"""Testes das travas e do laço, sem internet e sem modelo:  python -m unittest discover testes"""
import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from caca import paginas  # noqa: E402
from caca.agente import MAX_PASSOS, investigar  # noqa: E402
from caca.cacada import Cacada  # noqa: E402
from caca.ferramentas import Investigacao  # noqa: E402
from caca.memoria import Memoria  # noqa: E402
from caca.modelo import ModeloFalhou  # noqa: E402
from vagas_de_teste import CASOS, PERFIL, abrir_de  # noqa: E402

SITE = "https://nuvem.example/vaga"
TEXTO = "Estágio em Python. Trabalho remoto, 6 horas por dia. Requisitos: cursar Computação e conhecer Python. " * 3
RASCUNHO = "Sou estudante de Ciência da Computação e conheço Python, que usei em uma API de biblioteca."
VALE = {"decisao": "vale", "motivo": "Está aberta e pede só Python.", "provas": ["Trabalho remoto, 6 horas por dia"],
        "rascunho": RASCUNHO, "destaques": ["Python"]}


def vaga(**extra):
    return {"chave": SITE, "titulo": "Estágio em Python", "empresa": "Nuvem", "link": "https://lista.example/1",
            "oficial": SITE, "publicada": "2026-12-20", "modalidade": "remoto", "texto": "Estágio remoto em Python.", **extra}


def passo(ferramenta="concluir", **argumentos):
    return {"porque": "teste", "ferramenta": ferramenta, "argumentos": argumentos}


class ModeloDeMentira:
    """Devolve passos combinados. O último se repete para sempre."""
    nome = "mentira"

    def __init__(self, *passos):
        self.passos, self.conversas = list(passos), []

    def proximo_passo(self, instrucoes, conversa):
        self.conversas.append(json.dumps(conversa, ensure_ascii=False))
        p = self.passos.pop(0) if len(self.passos) > 1 else self.passos[0]
        if isinstance(p, Exception):
            raise p
        return p, 0.001


class Travas(unittest.TestCase):
    def setUp(self):
        self.novo()

    def novo(self, perfil=None, site=(TEXTO, {"https://nuvem.example/edital": "Edital"})):
        self.inv = Investigacao(vaga(), {**PERFIL, **(perfil or {})}, abrir_de({SITE: site, "https://nuvem.example/edital": (TEXTO, {})}))
        self.inv.comecar()

    def tentar(self, **argumentos):
        resultado, fim, bloqueado = self.inv.executar("concluir", argumentos)
        self.assertEqual(bloqueado, fim is None)
        return fim or resultado

    def test_decisao_boa_passa(self):
        self.assertEqual(self.tentar(**VALE)["destaques"], ["Python"])

    def test_prova_inventada_nao_passa(self):
        self.assertIn("não está em nada que você leu", self.tentar(**{**VALE, "provas": ["bolsa de R$ 5.000"]}))
        self.assertIn("1 a 3 trechos", self.tentar(**{**VALE, "provas": []}))

    def test_rascunho_nao_inventa(self):
        for texto, aviso in ((RASCUNHO + " Também domino Docker.", "docker"),
                             (RASCUNHO + " Tenho três anos de experiência com isso.", "experiência"),
                             (RASCUNHO + " Trabalhei em projetos reais.", "experiência"),
                             (RASCUNHO + " Tenho inglês fluente.", "inglês fluente")):
            self.assertIn(aviso, self.tentar(**{**VALE, "rascunho": texto}))

    def test_java_nao_se_confunde_com_javascript(self):
        self.novo({"habilidades": ["JavaScript"], "projetos": []})
        base = {**VALE, "destaques": []}
        self.assertIn("java,", self.tentar(**{**base, "rascunho": "Sou estudante de Computação e já programo em Java faz tempo."}))
        self.assertIsInstance(self.tentar(**{**base, "rascunho": "Sou estudante de Computação e já programo em JavaScript."}), dict)

    def test_destaque_tem_que_vir_do_perfil(self):
        self.assertIn("Fora do perfil", self.tentar(**{**VALE, "destaques": ["Kubernetes"]}))

    def test_nao_elimina_por_dado_que_nao_sabe(self):
        self.novo({"ingles": None})
        fim = dict(decisao="descartar", motivo="A vaga pede inglês fluente.", provas=["Trabalho remoto"])
        self.assertIn("use perguntar", self.tentar(**fim, criterio="ingles"))
        self.assertEqual(self.tentar(**{**fim, "decisao": "perguntar"}, campos=["ingles"])["campos"], ["ingles"])

    def test_almoco_nao_conta_como_jornada(self):
        site = (TEXTO + " Horário: 07h às 14h, ou 9:00 às 16:30, ou das 8h às 18h. Regime CLT.", {})
        fim = dict(decisao="descartar", motivo="Passa do limite da lei do estágio.", criterio="nao_e_estagio")
        for trecho, passa in (("07h às 14h", False), ("8h às 18h", True), ("Regime CLT", True), ("9:00 às 16:30", True)):
            self.novo(site=site)
            self.assertEqual(self.inv.executar("concluir", {**fim, "provas": [trecho]})[2], not passa, trecho)

    def test_nao_pergunta_o_que_ja_sabe(self):
        self.assertIn("já informa cidade", self.tentar(decisao="perguntar", motivo="Depende de onde você mora.",
                                                       provas=["Trabalho remoto"], campos=["cidade"]))

    def test_site_fora_do_ar_nao_vira_vale(self):
        self.novo(site=paginas.PaginaFalhou("o site respondeu erro 403", 403))
        fim = {**VALE, "provas": ["Estágio remoto em Python"]}
        self.assertIn("use conferir", self.tentar(**fim))
        self.assertEqual(self.tentar(**{**fim, "decisao": "conferir"})["decisao"], "conferir")

    def test_pagina_de_erro_nao_confirma_a_vaga(self):
        # Caso real: o site abriu só com o aviso de erro, e a trava antiga contava qualquer texto como vaga confirmada.
        self.novo(site=("Problem with the service. Please try again. " + "Home. Teams. Locations. Privacy. " * 10, {}))
        fim = {**VALE, "provas": ["Estágio remoto em Python"]}
        self.assertIn("use conferir", self.tentar(**fim))
        self.assertEqual(self.tentar(**{**fim, "decisao": "conferir"})["decisao"], "conferir")

    def test_pagina_vazia_nao_e_vaga_encerrada(self):
        # A prova pegou este: o primeiro conserto das páginas curtas fez o agente riscar uma vaga boa.
        for site in ("Vetor Automação", "Carreiras. Sobre nós. Privacidade. " * 9):
            self.novo(site=(site, {}))
            fim = dict(decisao="descartar", criterio="encerrada", motivo="O site não mostra esta vaga.", provas=["Estágio remoto em Python"])
            self.assertIn("use conferir", self.tentar(**fim))
            self.assertEqual(self.tentar(**{**fim, "decisao": "conferir"})["decisao"], "conferir")

    def test_pagina_de_uma_linha_tambem_e_lida(self):
        # Caso real: a página inteira era o aviso de que a vaga saiu do ar, e o agente jogava fora por ser curta.
        self.novo(site=("A página que você está procurando não existe.", {}))
        fim = self.tentar(decisao="descartar", criterio="encerrada", motivo="Saiu do ar no site da empresa.", provas=["não existe"])
        self.assertEqual(fim["criterio"], "encerrada")

    def test_conferir_nao_serve_de_desculpa(self):
        self.assertIn("decida com o que leu", self.tentar(**{**VALE, "decisao": "conferir"}))

    def test_so_abre_link_que_apareceu(self):
        self.assertIn("só abro links", self.inv.executar("abrir_pagina", {"url": "https://outro.example/"})[0])
        self.assertFalse(self.inv.executar("abrir_pagina", {"url": "https://nuvem.example/edital"})[2])
        self.assertIn("já foi aberta", self.inv.executar("abrir_pagina", {"url": "https://nuvem.example/edital"})[0])

    def test_nao_existe_ferramenta_de_enviar(self):
        self.assertIn("não existe", self.inv.executar("enviar_candidatura", {})[0])
        self.assertIn("deve ser um objeto", self.inv.executar("concluir", "vale")[0])


class Laco(unittest.TestCase):
    def rodar(self, *passos, **extra):
        self.modelo, self.trilha = ModeloDeMentira(*passos), []
        return investigar(vaga(), PERFIL, "2026-12-27", self.modelo, abrir_de({SITE: (TEXTO, {})}), self.trilha.append, **extra)

    def test_o_bloqueio_volta_para_o_modelo_e_ele_corrige(self):
        fim = self.rodar(passo(**{**VALE, "provas": ["inventei isto aqui"]}), passo(**VALE))
        self.assertEqual((fim["decisao"], fim["passos"]), ("vale", 2))
        self.assertIn("BLOQUEADO", self.modelo.conversas[1])
        self.assertEqual([p["bloqueado"] for p in self.trilha], [False, True, False])
        self.assertAlmostEqual(sum(p.get("custo", 0) for p in self.trilha), fim["custo"])

    def test_laco_sem_fim_para_e_vai_para_a_pessoa(self):
        fim = self.rodar(passo("abrir_pagina", url="https://outro.example/"))
        self.assertEqual((fim["decisao"], len(self.modelo.conversas)), ("conferir", MAX_PASSOS))

    def test_mandou_parar_parou(self):
        self.assertIsNone(self.rodar(passo(**VALE), parar=lambda: True))
        self.assertEqual(self.modelo.conversas, [])


class CacadaInteira(unittest.TestCase):
    def setUp(self):
        self.pasta = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(self.pasta.cleanup)
        self.perfil = Path(self.pasta.name, "perfil.json")
        self.perfil.write_text(json.dumps({**PERFIL, "cidade": None, "nao_quero": []}), encoding="utf-8")

    def nova(self, *passos, site=(TEXTO, {})):
        return Cacada(Memoria(":memory:"), self.perfil, ModeloDeMentira(*passos), abrir_de({SITE: site}))

    def test_responder_reabre_so_o_que_dependia(self):
        c = self.nova(passo(decisao="perguntar", motivo="Depende da sua cidade.", provas=["Trabalho remoto"], campos=["cidade"]))
        c.cacar([vaga()])
        self.assertEqual(c.atualizar_perfil({"ingles": "avançado"}), [])
        self.assertEqual(len(c.atualizar_perfil({"cidade": " Recife "})), 1)
        self.assertEqual(c.perfil["cidade"], "Recife")
        with self.assertRaises(ValueError):
            c.atualizar_perfil({"formatura": "amanhã"})

    def test_site_fechado_e_reavaliado_quando_voce_responde(self):
        c = self.nova(passo(decisao="conferir", motivo="O site da empresa não abriu.", provas=["Estágio remoto em Python"]),
                      site=paginas.PaginaFalhou("o site respondeu erro 403", 403))
        c.cacar([vaga()])
        self.assertEqual(len(c.atualizar_perfil({"cidade": "Recife"})), 1)
        self.assertEqual(c.atualizar_perfil({"cidade": "Recife"}), [])            # nada mudou

    def test_aceitar_mudar_de_cidade_reabre_as_que_eram_longe(self):
        self.perfil.write_text(json.dumps(PERFIL), encoding="utf-8")
        c = self.nova(passo(decisao="descartar", criterio="cidade", motivo="Fica em outra cidade.", provas=["Trabalho remoto"]))
        c.cacar([vaga()])
        self.assertEqual(c.atualizar_perfil({"ingles": "fluente"}), [])
        self.assertEqual(len(c.atualizar_perfil({"aceita": "qualquer lugar do Brasil"})), 1)

    def test_modelo_caiu_a_vaga_volta_para_a_fila(self):
        c = self.nova(ModeloFalhou("O Claude Code não está logado."))
        c.cacar([vaga()])
        self.assertEqual((c.memoria.vagas()[0]["situacao"], len(c.avisos)), ("parada", 1))
        self.assertEqual([v["chave"] for v in c._pela_metade()], [SITE])

    def test_resposta_dada_e_nao_reavaliada_volta_para_a_fila(self):
        c = self.nova(passo(decisao="perguntar", motivo="Depende da sua cidade.", provas=["Trabalho remoto"], campos=["cidade"]))
        c.cacar([vaga()])
        self.assertEqual(c._pela_metade(), [])
        c.atualizar_perfil({"cidade": "Recife"})        # e o programa fechou antes de reavaliar
        self.assertEqual(len(c._pela_metade()), 1)

    def test_recusa_vira_preferencia(self):
        c = self.nova(passo(**VALE))
        c.cacar([vaga()])
        c.recusar(SITE, "suporte técnico")
        self.assertEqual(c.perfil["nao_quero"], ["suporte técnico"])
        self.assertEqual(c.memoria.vaga(SITE)["recusa"], "suporte técnico")
        c.desfazer(SITE)
        self.assertEqual((c.perfil["nao_quero"], c.memoria.vaga(SITE)["recusa"]), ([], None))

    def test_correcao_guarda_o_perfil_do_dia(self):
        c = self.nova(passo(**VALE))
        c.cacar([vaga()])
        c.corrigir(SITE, "descartar")
        self.assertEqual(c.memoria.vaga(SITE)["gabarito"]["perfil"]["curso"], PERFIL["curso"])
        self.assertIn(SITE, c.memoria.paginas(SITE))


class Paginas(unittest.TestCase):
    def test_rede_de_casa_e_bloqueada(self):
        for url in ("http://127.0.0.1/", "http://localhost:8766/", "http://192.168.0.1/", "file:///c:/x"):
            with self.assertRaises(paginas.PaginaFalhou):
                paginas.baixar(url)

    def test_ficha_para_programas(self):
        def html(titulo):
            return ('<script type="application/ld+json">' + json.dumps({"@graph": [{
                "@type": "JobPosting", "title": titulo, "validThrough": "2027-01-10T00:00", "description": "&lt;p&gt;Use SQL&lt;/p&gt;",
                "jobLocation": {"address": {"addressLocality": "Recife"}}}]}) + "</script>")
        ficha = paginas.ficha_da_vaga(html("Estágio"))
        for parte in ("Título: Estágio", "Local: Recife", "Inscrições até: 2027-01-10", "Descrição: Use SQL"):
            self.assertIn(parte, ficha)
        self.assertIn("AVISO", paginas.ficha_da_vaga(html("")))

    def test_texto_sem_menu_nem_aviso_de_cookies(self):
        self.assertEqual(paginas.texto_de("<nav>Menu</nav><p>Vaga aberta</p><p>Usamos cookies</p>"), "Vaga aberta")


class Gabarito(unittest.TestCase):
    def test_cada_armadilha_aparece_nas_duas_partes(self):
        por_parte = lambda p: [c["perfil"] and c["parte"] for c in CASOS if c["parte"] == p]
        self.assertEqual(len(por_parte("treino")), len(por_parte("prova")))
        self.assertEqual(len({c["vaga"]["chave"] for c in CASOS}), len(CASOS))


if __name__ == "__main__":
    unittest.main()
