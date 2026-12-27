"""Ler páginas da internet com educação: só sites públicos, um pedido por vez, respeitando o robots.txt."""
import html
import ipaddress
import json
import re
import shutil
import socket
import subprocess
import tempfile
import threading
import time
import urllib.error
import urllib.request
from urllib.parse import urljoin, urlsplit
from urllib.robotparser import RobotFileParser

NOME = "caca-estagio"
CABECALHO = {"User-Agent": f"{NOME}/1.0 (uso pessoal)"}
MAX_BYTES = 1_500_000
SEM_JANELA = getattr(subprocess, "CREATE_NO_WINDOW", 0)      # no Windows, não pisca janelas pretas
ESPERA = 6           # segundos até desistir de um endereço
PAUSA = 0.2          # segundos entre dois pedidos ao mesmo site
PAUSA_LONGA = 6      # quando o site responde "calma" (erro 429)
NAVEGADORES = ["msedge", "google-chrome", "chromium", "chrome",
               r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
               r"C:\Program Files\Google\Chrome\Application\chrome.exe",
               "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"]


class PaginaFalhou(Exception):
    def __init__(self, motivo, codigo=None):
        super().__init__(motivo)
        self.codigo = codigo             # código HTTP, quando o site chegou a responder


def _so_publico(url):
    """Impede que um link leve o agente para dentro da rede de casa."""
    p = urlsplit(url)
    if p.scheme not in ("http", "https") or not p.hostname:
        raise PaginaFalhou("só abro endereços http e https")
    try:
        enderecos = {i[4][0] for i in socket.getaddrinfo(p.hostname, None)}
    except (OSError, UnicodeError):
        raise PaginaFalhou("o endereço não existe") from None
    if not all(ipaddress.ip_address(e.split("%")[0]).is_global for e in enderecos):
        raise PaginaFalhou("endereço de rede interna")


class _Redireciona(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        _so_publico(newurl)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


_abridor = urllib.request.build_opener(_Redireciona)
_filas, _robots, _trava = {}, {}, threading.Lock()


def _fila_do_site(url):
    partes = urlsplit(url).hostname.split(".")
    site = ".".join(partes[-3:] if len(partes[-2]) <= 3 else partes[-2:])
    with _trava:
        return _filas.setdefault(site, {"vez": threading.Lock(), "livre_em": 0.0})


def baixar(url, tentativas=3):
    """Devolve (endereço final, código da página)."""
    _so_publico(url)
    fila = _fila_do_site(url)
    for tentativa in range(1, tentativas + 1):
        with fila["vez"]:
            time.sleep(max(0.0, fila["livre_em"] - time.monotonic()))
            pausa = PAUSA
            try:
                with _abridor.open(urllib.request.Request(url, headers=CABECALHO), timeout=ESPERA) as r:
                    return r.geturl(), r.read(MAX_BYTES).decode(r.headers.get_content_charset() or "utf-8", "replace")
            except urllib.error.HTTPError as e:
                if e.code != 429 or tentativa == tentativas:
                    raise PaginaFalhou(f"o site respondeu erro {e.code}", e.code) from None
                pausa = PAUSA_LONGA
            except (OSError, ValueError, LookupError) as e:
                raise PaginaFalhou("o site não respondeu" if "timed out" in str(e) else
                                   f"não abriu ({type(e).__name__})") from None
            finally:
                fila["livre_em"] = time.monotonic() + pausa


def _pode_ler(url):
    """O robots.txt é onde o dono do site diz o que programas podem ler."""
    p = urlsplit(url)
    raiz = f"{p.scheme}://{p.netloc}"
    if raiz not in _robots:
        regras = RobotFileParser()
        try:
            regras.parse(baixar(raiz + "/robots.txt", tentativas=1)[1].splitlines())
        except PaginaFalhou as e:
            if e.codigo is None:
                raise                    # o site está fora do ar, não adianta tentar a página
            regras.allow_all = True      # sem robots.txt: a própria página dirá se pode
        _robots[raiz] = regras
    return _robots[raiz].can_fetch(NOME, url)


def texto_de(codigo):
    codigo = re.sub(r"(?is)<(script|style|svg|nav|noscript|header|footer)\b.*?</\1>", " ", codigo)
    codigo = re.sub(r"(?i)<(br|/p|/li|/h\d|/div|/tr)\b[^>]*>", "\n", codigo)
    texto = html.unescape(re.sub(r"<[^>]+>", " ", codigo))
    linhas = (re.sub(r"\s+", " ", x).strip() for x in texto.split("\n"))
    return "\n".join(l for l in linhas if l and "cookie" not in l.lower())


def links_de(codigo, base):
    links = {}
    for m in re.finditer(r"(?is)<a\b[^>]*?href=(\"[^\"]*\"|'[^']*'|[^\s>]+)[^>]*>(.*?)</a>", codigo):
        try:
            url = urljoin(base, html.unescape(m[1].strip("\"'")))
        except ValueError:
            continue
        rotulo = re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", m[2]))).strip()
        if url.startswith("http") and rotulo:
            links.setdefault(url, rotulo[:80])
    return links


def ficha_da_vaga(codigo):
    """Muitos sites montam a vaga com JavaScript, mas publicam uma ficha para programas (schema.org)."""
    def achar(no):
        if isinstance(no, list):
            return next((a for a in map(achar, no) if a), None)
        if isinstance(no, dict):
            return no if no.get("@type") == "JobPosting" else achar(no.get("@graph"))

    for bloco in re.findall(r"(?is)<script[^>]*application/ld\+json[^>]*>(.*?)</script>", codigo):
        try:
            ficha = achar(json.loads(bloco, strict=False))
        except ValueError:
            continue
        if ficha:
            if not ficha.get("title"):
                return "AVISO: a ficha desta página está sem título e sem data. Costuma ser sinal de vaga retirada do ar."
            limpo = lambda v: texto_de(html.unescape(str(v or "")))
            local = ficha.get("jobLocation")
            local = local[0] if isinstance(local, list) and local else local
            endereco = local.get("address") if isinstance(local, dict) else None
            cidade = endereco.get("addressLocality") if isinstance(endereco, dict) else endereco
            campos = {"Título": ficha.get("title"), "Local": cidade, "Publicada em": str(ficha.get("datePosted") or "")[:10],
                      "Inscrições até": str(ficha.get("validThrough") or "")[:10], "Descrição": ficha.get("description")}
            return "\n".join(f"{nome}: {limpo(v)}" for nome, v in campos.items() if v)
    return ""


_um_navegador = threading.Semaphore(2)      # no máximo dois abertos, para não pesar no computador


def _montar_no_navegador(url):
    """Há páginas que só existem depois do JavaScript. Um navegador sem janela monta a página para nós."""
    programa = next((p for p in map(shutil.which, NAVEGADORES) if p), None)
    if not programa:
        return ""
    with _um_navegador, tempfile.TemporaryDirectory(prefix="caca-", ignore_cleanup_errors=True) as pasta:
        try:
            r = subprocess.run([programa, "--headless=new", "--disable-gpu", "--no-first-run", f"--user-data-dir={pasta}",
                                f"--user-agent={CABECALHO['User-Agent']}", "--virtual-time-budget=12000", "--dump-dom", url],
                               capture_output=True, timeout=20, creationflags=SEM_JANELA)
        except (subprocess.TimeoutExpired, OSError):
            return ""
    return r.stdout.decode("utf-8", "replace")


def aviso_de_desvio(final):
    return (f"AVISO: o link da vaga me levou para outro endereço: {final} . "
            "Muitos sites fazem isso quando a vaga sai do ar. Veja se esta página ainda fala da vaga.")


def abrir(url):
    """Devolve (texto, links) de uma página pública."""
    if not _pode_ler(url):
        raise PaginaFalhou("o site pede que programas não leiam esta página")
    final, codigo = baixar(url)
    if len(ficha_da_vaga(codigo) + texto_de(codigo)) < 200:
        codigo = _montar_no_navegador(final) or codigo
    desviou = urlsplit(final)[1:3] != urlsplit(url)[1:3]
    partes = aviso_de_desvio(final) if desviou else "", ficha_da_vaga(codigo), texto_de(codigo)
    return "\n".join(x for x in partes if x), links_de(codigo, final)
