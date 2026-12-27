"""A memória: o que o agente já viu, cada passo que deu e o que você respondeu."""
import json
import sqlite3
import threading
import time

DA_VAGA = ("chave", "titulo", "empresa", "link", "oficial", "publicada", "modalidade", "fonte", "texto")
TABELAS = """
CREATE TABLE IF NOT EXISTS vaga (
    chave TEXT PRIMARY KEY, rodada INTEGER, dados TEXT, situacao TEXT, conclusao TEXT,
    gabarito TEXT,        -- a decisão certa, segundo você
    candidatura TEXT,     -- quando você se candidatou
    recusa TEXT           -- por que você não quis
);
CREATE TABLE IF NOT EXISTS passo (id INTEGER PRIMARY KEY, chave TEXT, rodada INTEGER, quando REAL, dados TEXT);
CREATE TABLE IF NOT EXISTS pagina (chave TEXT, url TEXT, texto TEXT, links TEXT, PRIMARY KEY (chave, url));
"""


class Memoria:
    def __init__(self, caminho):
        self._trava = threading.RLock()
        self._banco = sqlite3.connect(caminho, check_same_thread=False, isolation_level=None)
        self._banco.row_factory = sqlite3.Row
        self._banco.executescript(TABELAS)

    def _rodar(self, sql, *valores):
        with self._trava:
            return self._banco.execute(sql, valores).fetchall()

    # --- o que o agente grava ---
    def nova_rodada(self):
        return self._rodar("SELECT COALESCE(MAX(rodada), 0) + 1 AS n FROM vaga")[0]["n"]

    def vistas(self):
        return {l["chave"] for l in self._rodar("SELECT chave FROM vaga")}

    def arrumar(self):
        """Se o programa fechou no meio de uma caçada, o que estava em andamento fica marcado como parado."""
        self._rodar("UPDATE vaga SET situacao = 'parada' WHERE situacao IN ('fila', 'lendo')")

    def guardar(self, vaga, rodada, situacao):
        self._rodar("INSERT INTO vaga (chave, rodada, dados, situacao) VALUES (?, ?, ?, ?) ON CONFLICT (chave) DO UPDATE "
                    "SET rodada = excluded.rodada, dados = excluded.dados, situacao = excluded.situacao",
                    vaga["chave"], rodada, json.dumps({k: vaga.get(k) for k in DA_VAGA}, ensure_ascii=False), situacao)

    def passo(self, chave, rodada, dados):
        self._rodar("INSERT INTO passo (chave, rodada, quando, dados) VALUES (?, ?, ?, ?)",
                    chave, rodada, time.time(), json.dumps(dados, ensure_ascii=False))

    def pagina(self, chave, url, texto, links):
        self._rodar("INSERT OR REPLACE INTO pagina VALUES (?, ?, ?, ?)", chave, url, texto, json.dumps(links))

    def situacao(self, chave, situacao, conclusao=None):
        self._rodar("UPDATE vaga SET situacao = ?, conclusao = COALESCE(?, conclusao) WHERE chave = ?",
                    situacao, json.dumps(conclusao, ensure_ascii=False) if conclusao else None, chave)

    # --- o que você grava ---
    def marcar(self, chave, coluna, valor):
        if coluna not in ("gabarito", "candidatura", "recusa"):
            raise ValueError("marca desconhecida")
        valor = None if valor is None else json.dumps(valor, ensure_ascii=False)
        self._rodar(f"UPDATE vaga SET {coluna} = ? WHERE chave = ?", valor, chave)

    # --- leitura ---
    def vagas(self):
        linhas = self._rodar("SELECT * FROM vaga ORDER BY rodada, rowid")
        marcas = ("conclusao", "gabarito", "candidatura", "recusa")
        return [{**json.loads(l["dados"]), "rodada": l["rodada"], "situacao": l["situacao"],
                 **{m: json.loads(l[m] or "null") for m in marcas}} for l in linhas]

    def vaga(self, chave):
        achadas = [v for v in self.vagas() if v["chave"] == chave]
        if not achadas:
            raise ValueError("vaga não encontrada")
        return achadas[0]

    def passos(self, depois_de=0):
        return [{"id": l["id"], "chave": l["chave"], "rodada": l["rodada"], "quando": l["quando"], **json.loads(l["dados"])}
                for l in self._rodar("SELECT * FROM passo WHERE id > ? ORDER BY id", depois_de)]

    def paginas(self, chave):
        return {l["url"]: (l["texto"], json.loads(l["links"]))
                for l in self._rodar("SELECT * FROM pagina WHERE chave = ?", chave)}
