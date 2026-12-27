"""A caçada: junta as fontes, o agente e a memória. É isto que roda todo dia."""
import json
import re
import threading
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from pathlib import Path

from . import fontes, paginas
from .agente import investigar
from .ferramentas import DECISOES
from .modelo import Claude, ModeloFalhou

AO_MESMO_TEMPO = 6      # vagas investigadas em paralelo
POR_CACADA = 24         # teto de vagas por rodada: é o freio de gasto
NIVEIS = ("nenhum", "básico", "intermediário", "avançado", "fluente")
EM_BRANCO = {"curso": "Computação", "periodo": None, "formatura": None, "cidade": None, "ingles": None,
             "aceita": "remoto no Brasil; híbrido ou presencial só na minha cidade", "habilidades": None,
             "projetos": [], "nao_quero": []}        # None quer dizer "não sei": o agente pergunta, não chuta


def _limpar(campo, valor):
    """Confere o que veio do painel antes de gravar no perfil. Vazio volta a ser desconhecido (null)."""
    if campo in ("habilidades", "projetos", "nao_quero"):
        itens = valor if isinstance(valor, list) else re.split(r"[,;\n]", str(valor or ""))
        itens = [str(i).strip()[:120] for i in itens if str(i).strip()][:40]
        return itens or (None if campo == "habilidades" else [])
    valor = str(valor if valor is not None else "").strip()[:80]
    if not valor:
        return None
    if campo == "periodo" and valor.isdigit() and 1 <= int(valor) <= 14:
        return int(valor)
    if campo == "formatura" and re.fullmatch(r"20\d\d-(0[1-9]|1[0-2])", valor):
        return valor
    if campo == "ingles" and valor in NIVEIS:
        return valor
    if campo in ("cidade", "curso", "aceita"):
        return valor
    raise ValueError(f"não entendi o que você colocou em {campo}")


class Cacada:
    def __init__(self, memoria, arquivo_do_perfil, modelo=None, abrir=paginas.abrir, limite=POR_CACADA):
        self.memoria, self.arquivo, self.abrir, self.limite = memoria, Path(arquivo_do_perfil), abrir, limite
        self.modelo = modelo or Claude()
        self._parar, self._rodando = threading.Event(), threading.Lock()
        self.avisos = []

    # --- perfil: um arquivo de texto que você pode abrir e editar ---
    @property
    def perfil(self):
        return json.loads(self.arquivo.read_text(encoding="utf-8")) if self.arquivo.exists() else dict(EM_BRANCO)

    def atualizar_perfil(self, respostas):
        """Grava o que você respondeu e devolve só as vagas cuja decisão pode mudar por causa disso."""
        antes = self.perfil
        novo = {campo: _limpar(campo, valor) for campo, valor in respostas.items()}
        mudou = {campo for campo, valor in novo.items() if valor != antes.get(campo)}
        self.arquivo.write_text(json.dumps({**antes, **novo}, ensure_ascii=False, indent=2), encoding="utf-8")
        ja_pesavam = {c for c in mudou if antes.get(c) or c in ("habilidades", "projetos", "nao_quero")}

        def afetada(v):
            fim = v["conclusao"]
            if not fim or v["candidatura"] or v["recusa"]:
                return False
            if fim["decisao"] == "vale":
                return bool(ja_pesavam)
            if fim["decisao"] == "conferir":           # o site não abriu, mas o que você respondeu já pode eliminar a vaga
                return bool(mudou)
            dependia = {fim.get("criterio"), *fim.get("campos", [])} | ({"aceita"} if fim.get("criterio") == "cidade" else set())
            return bool(mudou & dependia)
        return [v for v in self.memoria.vagas() if afetada(v)]

    def recusar(self, chave, motivo):
        """Seu motivo vai para o perfil. Da próxima vez, o agente já descarta vagas assim."""
        motivo = str(motivo or "").strip()[:120]
        self.memoria.marcar(chave, "recusa", motivo or "sem motivo")
        lista = self.perfil.get("nao_quero") or []
        if motivo and motivo not in lista:
            self.atualizar_perfil({"nao_quero": lista + [motivo]})

    def desfazer(self, chave):
        """Volta atrás no que você marcou, inclusive no motivo que tinha ido para o perfil."""
        motivo = self.memoria.vaga(chave)["recusa"]
        for coluna in ("gabarito", "candidatura", "recusa"):
            self.memoria.marcar(chave, coluna, None)
        lista = self.perfil.get("nao_quero") or []
        if motivo in lista:
            self.atualizar_perfil({"nao_quero": [m for m in lista if m != motivo]})

    def corrigir(self, chave, decisao):
        """Você disse qual era a decisão certa: a vaga vira caso de teste (python avaliar.py --parte suas)."""
        if decisao not in DECISOES:
            raise ValueError("decisão desconhecida")
        self.memoria.marcar(chave, "gabarito", {"decisao": decisao, "quando": date.today().isoformat(), "perfil": self.perfil})

    # --- execução ---
    @property
    def rodando(self):
        return self._rodando.locked()

    def parar(self):
        self._parar.set()

    def _pela_metade(self):
        """Vagas que pararam no meio, ou que esperavam uma resposta que você já deu."""
        perfil = self.perfil
        return [v for v in self.memoria.vagas() if not v["recusa"] and not v["candidatura"] and (
                not v["conclusao"] or any(perfil.get(c) is not None for c in v["conclusao"].get("campos", [])))]

    def cacar(self, vagas=None):
        """Coleta vagas novas (ou reinvestiga as que você passar) e conclui uma por uma."""
        if not self._rodando.acquire(blocking=False):
            raise ValueError("já tem uma caçada em andamento")
        try:
            self._parar.clear()
            self.avisos = []
            if vagas is None:
                antigas = self._pela_metade()[:self.limite]
                novas, self.avisos = fontes.coletar(self.memoria.vistas(), limite=self.limite - len(antigas))
                vagas = antigas + novas
                if not vagas and not self.avisos:
                    self.avisos = ["Nenhuma vaga nova desde a última caçada."]
            rodada, perfil = self.memoria.nova_rodada(), self.perfil
            for v in vagas:
                self.memoria.guardar(v, rodada, "fila")
            with ThreadPoolExecutor(AO_MESMO_TEMPO) as equipe:
                list(equipe.map(lambda v: self._uma(v, rodada, perfil), vagas))
        finally:
            self._rodando.release()

    def _uma(self, vaga, rodada, perfil):
        chave = vaga["chave"]
        if self._parar.is_set():
            return self.memoria.situacao(chave, "parada")

        def abrir(url):
            texto, links = self.abrir(url)
            self.memoria.pagina(chave, url, texto, links)      # guardada para virar caso de teste
            return texto, links

        try:
            self.memoria.situacao(chave, "lendo")
            self.memoria.guardar(fontes.completar(vaga), rodada, "lendo")
            conclusao = investigar(vaga, perfil, date.today().isoformat(), self.modelo, abrir,
                                   lambda p: self.memoria.passo(chave, rodada, p), self._parar.is_set)
            self.memoria.situacao(chave, "pronta" if conclusao else "parada", conclusao)
        except paginas.PaginaFalhou as e:
            self.memoria.situacao(chave, "pronta", {"decisao": "conferir", "motivo": f"Não consegui ler o anúncio: {e}.",
                                                    "provas": [], "confirmada": False, "passos": 0, "custo": 0})
        except ModeloFalhou as e:
            self.memoria.situacao(chave, "parada")
            if str(e) not in self.avisos:
                self.avisos.append(str(e))
            if "logado" in str(e) or "limit" in str(e).lower():
                self.parar()                                   # não adianta insistir nas outras
