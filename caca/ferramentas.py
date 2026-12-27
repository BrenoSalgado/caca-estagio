"""O que o agente pode fazer, e o que o código não deixa.

São só duas ferramentas: abrir uma página e concluir. Não existe ferramenta de
enviar candidatura. O que não está aqui o modelo não faz, por mais convencido que esteja.

Cada trava devolve o motivo ao modelo, que tenta de novo do jeito certo.
"""
import re
import unicodedata

from .paginas import PaginaFalhou

DECISOES = {
    "vale": "está aberta e você cumpre o obrigatório",
    "perguntar": "falta um dado seu para decidir",
    "conferir": "o site da empresa não abriu, veja você",
    "banco": "banco de talentos, sem vaga aberta agora",
    "descartar": "não serve",
}
DO_PERFIL = ("formatura", "periodo", "cidade", "ingles", "habilidades")   # o que o agente pode perguntar
CRITERIOS = ("encerrada", "nao_e_estagio", "cobra_dinheiro", "curso", "nao_quero") + DO_PERFIL
MAX_PAGINAS = 4
MAX_TEXTO = 9000
TURNO = re.compile(r"(\d{1,2})\s?[h:]\s?(\d{2})?h?\s*(?:às|as|a|até|to|-|–)\s*(\d{1,2})\s?[h:]?\s?(\d{2})?", re.I)   # das 9h às 16h30
UTEIS = re.compile(r"edital|regulamento|requisit|inscri|candidat|vaga|est[aá]gi|intern|apply|job|programa|detalhe", re.I)
DE_ESTAGIO = re.compile(r"\best[aá]gi|\bintern(ship)?s?\b|\btrainee", re.I)
SAIU_DO_AR = re.compile(r"exist|não encontr|não está mais|encerrad|expirad|conclu[ií]d|not found|no longer|closed|filled|"
                        r"outro endereço|\d{1,2}/\d{1,2}|\d{4}-\d{2}|\d de [a-zç]+", re.I)      # ou a data do prazo
SEM_A_VAGA = ("AVISO: o site respondeu, mas esta página não mostra a vaga. Só é encerrada se um trecho diz que a página ou a vaga "
              "não existe mais, ou que o link levou para outro endereço. Fora isso, é falha do site: use conferir.\n\n")
TECNOLOGIAS = ["python", "java", "javascript", "typescript", "react", "angular", "vue", "node", "c#", ".net", "c++",
               "golang", "php", "ruby", "kotlin", "swift", "sql", "postgresql", "mysql", "mongodb", "docker", "kubernetes",
               "aws", "azure", "gcp", "git", "linux", "fastapi", "django", "flask", "langchain", "langgraph", "power bi",
               "excel", "spark", "airflow", "dbt", "snowflake", "terraform", "html", "css"]


class Bloqueio(Exception):
    """Uma trava impediu a ação."""


def normal(texto):
    """Tira acento, maiúscula e pontuação, para comparar só as palavras."""
    texto = unicodedata.normalize("NFKD", str(texto)).encode("ascii", "ignore").decode().lower()
    return re.sub(r"[^a-z0-9$%+#.]+", " ", texto).strip()


def cita(tecnologia, texto):
    return re.search(rf"(?<![a-z0-9]){re.escape(tecnologia)}(?![a-z0-9+#])", normal(texto))


class Investigacao:
    """Tudo o que já foi lido sobre uma vaga. É contra isto que as travas conferem o modelo."""

    def __init__(self, vaga, perfil, abrir):
        self.perfil, self._abrir = perfil, abrir
        self.oficial = vaga.get("oficial")
        self.lido = [vaga["texto"][:MAX_TEXTO]]
        self.permitidos = {self.oficial, vaga["link"], *re.findall(r"https?://[^\s)>\]\"']+", vaga["texto"])}
        self.abertas = set()
        self.confirmada = False          # o site oficial mostrou a vaga? Página de erro também abre

    def comecar(self):
        """Conferir o site da empresa vale para toda vaga. O que é sempre igual não é decisão: o código faz."""
        return self.executar("abrir_pagina", {"url": self.oficial})[0] if self.oficial else "O anúncio não tem link oficial."

    def abrir_pagina(self, url=None, **_):
        if url not in self.permitidos:
            raise Bloqueio("só abro links que apareceram no anúncio ou em página já aberta")
        if url in self.abertas:
            raise Bloqueio("esta página já foi aberta; releia a conversa")
        if len(self.abertas) >= MAX_PAGINAS:
            raise Bloqueio(f"limite de {MAX_PAGINAS} páginas por vaga; conclua com o que já leu")
        self.abertas.add(url)
        try:
            texto, links = self._abrir(url)
        except PaginaFalhou as e:
            return f"NÃO ABRIU: {e}."
        fala_da_vaga = bool(DE_ESTAGIO.search(texto))
        if len(texto) < 200 and not fala_da_vaga and not SAIU_DO_AR.search(texto):
            return f"NÃO ABRIU: a página veio quase vazia ({texto[:80]!r}), só funciona num navegador."
        self.confirmada |= url == self.oficial and fala_da_vaga
        self.lido.append(texto[:MAX_TEXTO])
        self.permitidos |= set(links)
        melhores = sorted(links.items(), key=lambda l: not UTEIS.search(l[1] + l[0]))[:20]
        aviso = SEM_A_VAGA if url == self.oficial and not fala_da_vaga else ""
        return aviso + texto[:MAX_TEXTO] + "\n\nLinks desta página:\n" + "\n".join(f"- {r}: {u}" for u, r in melhores)

    def concluir(self, decisao=None, motivo="", provas=(), campos=(), criterio=None, rascunho="", destaques=(), **_):
        if decisao not in DECISOES:
            raise Bloqueio(f"decisao deve ser uma destas: {', '.join(DECISOES)}")
        if self.oficial and not self.confirmada and decisao in ("vale", "perguntar"):
            raise Bloqueio("o site da empresa não mostrou a vaga, então não dá para garantir; use conferir")
        if decisao == "conferir" and (self.confirmada or not self.oficial):
            raise Bloqueio("conferir é só para quando o site da empresa não mostra a vaga; decida com o que leu")
        if len(str(motivo)) < 15:
            raise Bloqueio("explique o motivo em uma ou duas frases")
        self._conferir_provas(provas)
        fim = {"decisao": decisao, "motivo": motivo, "provas": list(provas), "confirmada": self.confirmada}
        if decisao == "perguntar":
            if not campos or not set(campos) <= set(DO_PERFIL):
                raise Bloqueio(f"diga em campos o que falta saber, só com: {', '.join(DO_PERFIL)}")
            sabidos = [c for c in campos if self.perfil.get(c) is not None]
            if sabidos:
                raise Bloqueio(f"o perfil já informa {sabidos[0]}: {self.perfil[sabidos[0]]!r}. Não pergunte o que já sabe")
            fim["campos"] = list(dict.fromkeys(campos))
        if decisao == "descartar":
            if criterio not in CRITERIOS:
                raise Bloqueio(f"criterio deve ser um destes: {', '.join(CRITERIOS)}")
            if criterio in DO_PERFIL + ("nao_quero",) and not self.perfil.get(criterio):
                raise Bloqueio(f"você não sabe {criterio} do estudante, então não pode descartar por isso; use perguntar")
            if criterio == "nao_e_estagio":
                self._conferir_horario(provas)
            if criterio == "encerrada" and self.oficial and not self.confirmada and not SAIU_DO_AR.search(" ".join(provas)):
                raise Bloqueio("cite o trecho que diz que a vaga saiu do ar ou que o prazo passou; se não existe, use conferir")
            fim["criterio"] = criterio
        if decisao == "vale":
            fim |= {"rascunho": rascunho, "destaques": self._conferir_destaques(destaques)}
            self._conferir_rascunho(rascunho)
        return fim

    def _conferir_provas(self, provas):
        """Toda decisão cita o que leu, ao pé da letra. É assim que invenção não passa."""
        if not isinstance(provas, (list, tuple)) or not 1 <= len(provas) <= 3:
            raise Bloqueio("cite em provas de 1 a 3 trechos copiados do que você leu")
        lido = normal(" ".join(self.lido))
        for p in provas:
            if len(normal(p)) < 4 or normal(p) not in lido:
                raise Bloqueio(f"este trecho não está em nada que você leu: {str(p)[:100]!r}. Copie ao pé da letra")

    def _conferir_horario(self, provas):
        """Conta quem faz é o código. O modelo já jogou fora uma vaga boa, das 7h às 14h, por esquecer o almoço."""
        for h1, m1, h2, m2 in TURNO.findall(" | ".join(provas)):
            if 0 < int(h2) + int(m2 or 0) / 60 - int(h1) - int(m1 or 0) / 60 <= 7:
                raise Bloqueio(f"das {h1}h às {h2}h, tirando o almoço, são no máximo 6 horas, e isso a lei permite. "
                               "Se outro fato elimina a vaga, cite só ele")

    def _conferir_destaques(self, destaques):
        """Adaptar o currículo é escolher o que mostrar primeiro, não criar coisa nova."""
        tem = {normal(x): x for x in (self.perfil.get("habilidades") or []) + (self.perfil.get("projetos") or [])}
        fora = [d for d in destaques or () if normal(d) not in tem]
        if fora:
            raise Bloqueio(f"destaques só pode ter itens do perfil, copiados como estão. Fora do perfil: {fora[0]!r}")
        return [tem[normal(d)] for d in destaques or ()]

    def _conferir_rascunho(self, rascunho):
        """O rascunho só afirma o que está no perfil."""
        if len(str(rascunho)) < 40:
            raise Bloqueio("para vale, escreva em rascunho uma apresentação curta")
        perfil, texto = self.perfil, normal(rascunho)
        sabe = " ".join((perfil.get("habilidades") or []) + (perfil.get("projetos") or []))
        for t in TECNOLOGIAS:
            if cita(t, texto) and not cita(t, sabe):
                raise Bloqueio(f"o rascunho cita {t}, que não está no perfil. Não invente habilidade")
        if re.search(r"(tenho|possuo|com|minha) (\w+ ){0,3}experiencia|\btrabalh(o|ei) (com|como|em|na|no)\b", texto):
            raise Bloqueio("o perfil não fala em experiência de trabalho; diga o que ele conhece ou fez em projeto")
        nivel = re.search(r"ingles (?:\w+ )?(basico|intermediario|avancado|fluente)", texto)
        if nivel and nivel[1] != normal(perfil.get("ingles") or ""):
            raise Bloqueio(f"o rascunho diz inglês {nivel[1]}, mas o perfil não diz isso")

    def executar(self, nome, argumentos):
        """Roda a ferramenta que o modelo pediu. Devolve (resultado, conclusão, foi bloqueado?)."""
        try:
            if not isinstance(argumentos, dict):
                raise Bloqueio("argumentos deve ser um objeto")
            if nome == "abrir_pagina":
                return self.abrir_pagina(**argumentos), None, False
            if nome == "concluir":
                return "Concluído.", self.concluir(**argumentos), False
            raise Bloqueio(f"a ferramenta {nome!r} não existe")
        except Bloqueio as b:
            return f"BLOQUEADO: {b}.", None, True
