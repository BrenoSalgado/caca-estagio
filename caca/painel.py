"""O painel: mostra o agente trabalhando e recebe as suas decisões. Só atende este computador."""
import json
import threading
from collections import Counter
from datetime import date
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

PAGINA = Path(__file__).with_name("painel.html")


def estado(cacada, desde):
    vagas, perfil = cacada.memoria.vagas(), cacada.perfil
    perguntas = Counter(campo for v in vagas if v["conclusao"] and not v["recusa"] and not v["candidatura"]
                        for campo in v["conclusao"].get("campos", []) if perfil.get(campo) is None)
    conferidas = [v for v in vagas if v["gabarito"]]
    passos = cacada.memoria.passos(desde)
    for p in passos:
        p["resultado"] = p["resultado"][:700]
    return {"rodando": cacada.rodando, "avisos": cacada.avisos, "perfil": perfil, "modelo": cacada.modelo.nome,
            "perguntas": perguntas, "passos": passos,
            "vagas": [{k: v[k] for k in v if k != "texto"} for v in vagas],
            "placar": {"conferidas": len(conferidas),
                       "certas": sum(v["gabarito"]["decisao"] == v["conclusao"]["decisao"] for v in conferidas)}}


def acao(cacada, rota, d):
    def cacar_ao_fundo(vagas=None):
        def rodar():
            try:
                cacada.cacar(vagas)
            except Exception as e:                      # o erro aparece no painel, em vez de sumir na linha de fundo
                cacada.avisos = [f"A caçada parou: {e}"]
        if cacada.rodando:
            raise ValueError("espere a caçada atual terminar")
        threading.Thread(target=rodar, daemon=True).start()

    if rota == "/api/cacar":
        cacar_ao_fundo()
    elif rota == "/api/parar":
        cacada.parar()
    elif rota == "/api/perfil":
        if cacada.rodando:
            raise ValueError("espere a caçada atual terminar")
        afetadas = cacada.atualizar_perfil(d["respostas"])
        if afetadas:
            cacar_ao_fundo(afetadas)
        return {"ok": True, "reavaliando": len(afetadas)}
    elif rota == "/api/tentar":
        cacar_ao_fundo([cacada.memoria.vaga(d["chave"])])
    elif rota == "/api/corrigir":
        cacada.corrigir(cacada.memoria.vaga(d["chave"])["chave"], d["decisao"])
    elif rota == "/api/recusar":
        cacada.recusar(cacada.memoria.vaga(d["chave"])["chave"], d.get("motivo"))
    elif rota == "/api/candidatar":
        cacada.memoria.marcar(cacada.memoria.vaga(d["chave"])["chave"], "candidatura", date.today().isoformat())
    elif rota == "/api/desfazer":
        cacada.desfazer(d["chave"])
    else:
        raise ValueError("rota desconhecida")
    return {"ok": True}


def servidor(cacada, porta):
    class Painel(BaseHTTPRequestHandler):
        def _responder(self, corpo, tipo="application/json", codigo=200):
            dados = corpo if isinstance(corpo, bytes) else json.dumps(corpo, ensure_ascii=False).encode()
            self.send_response(codigo)
            self.send_header("Content-Type", f"{tipo}; charset=utf-8")
            self.send_header("Content-Length", str(len(dados)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(dados)

        def _tratar(self, funcao):
            # Outro site aberto no seu navegador não pode mandar no agente.
            if (self.headers.get("Host") or "").rsplit(":", 1)[0] not in ("localhost", "127.0.0.1"):
                return self._responder({"erro": "acesso só deste computador"}, codigo=403)
            try:
                self._responder(funcao())
            except (ValueError, KeyError, TypeError, AttributeError) as e:
                self._responder({"erro": str(e)}, codigo=400)

        def do_GET(self):
            url = urlsplit(self.path)
            if url.path == "/":
                return self._responder(PAGINA.read_bytes(), "text/html")
            if url.path == "/api/estado":
                return self._tratar(lambda: estado(cacada, int(parse_qs(url.query).get("desde", ["0"])[0])))
            self._responder({"erro": "não encontrado"}, codigo=404)

        def do_POST(self):
            if self.headers.get("Content-Type") != "application/json":
                return self._responder({"erro": "envie JSON"}, codigo=415)
            corpo = self.rfile.read(min(int(self.headers.get("Content-Length") or 0), 100_000))
            self._tratar(lambda: acao(cacada, self.path, json.loads(corpo or b"{}")))

        def log_message(self, *_):
            pass

    return ThreadingHTTPServer(("127.0.0.1", porta), Painel)
