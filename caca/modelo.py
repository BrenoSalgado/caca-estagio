"""O modelo: lê a conversa até aqui e devolve UM próximo passo. Só isso.

O Claude Code entra apenas como porta de acesso ao modelo, com todas as ferramentas dele
desligadas. Quem repete, executa, confere e decide quando parar é o agente.py.
Para trocar de modelo ou de fornecedor, só este arquivo muda.
"""
import json
import os
import shutil
import subprocess
import tempfile
from pathlib import Path

from .ferramentas import CRITERIOS, DECISOES, DO_PERFIL
from .paginas import SEM_JANELA

NOMES = {"pequeno": "claude-haiku-5-5", "grande": "claude-opus-5-6"}
TEXTO, LISTA = {"type": "string"}, {"type": "array", "items": {"type": "string"}}
CONCLUSAO = {
    "decisao": {"enum": list(DECISOES)},
    "motivo": {**TEXTO, "maxLength": 260, "description": "No máximo 2 frases curtas, faladas para o estudante."},
    "provas": {**LISTA, "description": "De 1 a 3 trechos curtos copiados ao pé da letra."},
    "campos": {"type": "array", "items": {"enum": list(DO_PERFIL)},
               "description": "Só em perguntar: tudo o que falta saber para decidir."},
    "criterio": {"enum": list(CRITERIOS), "description": "Só em descartar: o que elimina a vaga."},
    "rascunho": {**TEXTO, "description": "Só em vale: apresentação de 3 a 5 frases."},
    "destaques": {**LISTA, "description": "Só em vale: até 3 itens copiados de habilidades ou projetos do perfil, os que mais importam aqui."},
}
PASSO = {
    "type": "object",
    "properties": {
        "porque": {**TEXTO, "description": "Uma frase curta: por que este passo."},
        "ferramenta": {"enum": ["abrir_pagina", "concluir"]},
        "argumentos": {"type": "object", "properties": {"url": TEXTO, **CONCLUSAO}},
    },
    "required": ["porque", "ferramenta", "argumentos"],
}
RESPOSTA_UNICA = {"type": "object", "properties": CONCLUSAO, "required": ["decisao", "motivo", "provas"]}


class ModeloFalhou(Exception):
    pass


class Claude:
    def __init__(self, tamanho="pequeno"):
        self.nome = NOMES[tamanho]
        self.programa = os.environ.get("CACA_CLAUDE") or shutil.which("claude")

    def proximo_passo(self, instrucoes, conversa, esquema=PASSO):
        """Devolve (resposta no formato do esquema, custo em dólares a preço de API)."""
        if not self.programa:
            raise ModeloFalhou("O Claude Code não está instalado (comando claude).")
        for tentativa in (1, 2):
            try:
                return self._chamar(instrucoes, json.dumps(conversa, ensure_ascii=False, indent=1), esquema)
            except ModeloFalhou as e:
                if tentativa == 2 or "logado" in str(e) or "limit" in str(e).lower():
                    raise

    def _chamar(self, instrucoes, pedido, esquema):
        # Pasta vazia: o modelo não enxerga este projeto nem o gabarito dos testes.
        with tempfile.TemporaryDirectory(prefix="caca-", ignore_cleanup_errors=True) as pasta:
            arquivo = Path(pasta, "instrucoes.txt")
            arquivo.write_text(instrucoes, encoding="utf-8")
            comando = [self.programa, "-p", "--model", self.nome, "--system-prompt-file", str(arquivo),
                       "--json-schema", json.dumps(esquema), "--output-format", "json", "--tools", "",
                       "--strict-mcp-config", "--setting-sources", "", "--no-session-persistence"]
            try:
                r = subprocess.run(comando, input=pedido, cwd=pasta, capture_output=True, timeout=90,
                                   encoding="utf-8", errors="replace", creationflags=SEM_JANELA)
            except subprocess.TimeoutExpired:
                raise ModeloFalhou("O modelo demorou demais.") from None
        linhas = [l for l in r.stdout.splitlines() if l.startswith("{")]
        if not linhas:
            raise ModeloFalhou((r.stderr or r.stdout or "sem resposta").strip()[-300:])
        saida = json.loads(linhas[-1])
        if saida.get("api_error") == "no_credential":
            raise ModeloFalhou("O Claude Code não está logado. Rode: claude auth login")
        resposta = saida.get("structured_output")
        if saida.get("is_error") or not isinstance(resposta, dict):
            raise ModeloFalhou(str(saida.get("result") or saida.get("subtype") or "resposta fora do formato")[:300])
        return resposta, saida.get("total_cost_usd") or 0
