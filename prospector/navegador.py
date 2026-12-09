"""Modo navegador: abre no Edge/Chrome do seu computador os sites que recusaram a leitura normal do robô.

Como funciona:
  - usa o navegador já instalado (Microsoft Edge ou Google Chrome) por meio do Playwright;
  - perfil próprio em dados/navegador (não usa o seu Edge/Chrome do dia a dia, nem senhas ou histórico);
  - abre cada site como uma pessoa: página inicial, 1 página de pagamento e 1 de produto, com pausas;
  - a análise é a mesma do robô (gateway por meio de pagamento, plataforma, contatos, produto);
  - NÃO disfarça nada: o navegador se apresenta como controlado por automação, sem "user agent" falso, sem
    resolver CAPTCHA sozinho e sem serviços de quebra de CAPTCHA;
  - se o site mostrar "Verificando acesso…" / "Confirme que é humano", o programa espera a verificação do
    próprio site terminar; se ela pedir um clique, avisa na tela para VOCÊ clicar na janela (ou pula);
  - respeita o robots.txt.

Uso (normalmente o assistente faz isso sozinho):
    python -m prospector.navegador resultados/x/varredura.json -o resultados/x/navegador
    python -m prospector.navegador resultados/prospeccao_todos_gateways.xlsx -o resultados/bloqueados_navegador
    python -m prospector.navegador resultados/x/varredura.json --alvo Getnet   (destaca um gateway)
    python -m prospector.navegador lista.txt --oculto        (sem janela; quem pedir clique é pulado)
"""
from __future__ import annotations

import argparse
import base64
import importlib
import json
import subprocess
import sys
import time
import urllib.robotparser
from pathlib import Path
from urllib.parse import urlparse

import requests

from . import scraper as SC
from . import signatures as S
from .nichos import NichoMatcher
from .produto import Produto

PERFIL = Path(__file__).resolve().parent.parent / "dados" / "navegador"
BLOQUEIOS = ("bloqueado_antibot", "http_403", "http_429", "http_503", "erro: ReadTimeout", "erro: ConnectTimeout")
ESPERA_AUTOMATICA = 15  # segundos para a verificação do próprio site terminar sozinha


class SemNavegador(RuntimeError):
    pass


def disponivel() -> bool:
    try:
        importlib.import_module("playwright.sync_api")
        return True
    except ImportError:
        return False


def instalar() -> bool:
    """Instala o pacote Playwright (uma vez). Usa o Edge/Chrome já instalado: não baixa navegador."""
    if disponivel():
        return True
    print("Instalando o componente do navegador (uma vez, ~40 MB)…", file=sys.stderr)
    subprocess.run([sys.executable, "-m", "pip", "install", "--quiet", "--disable-pip-version-check",
                    "--no-warn-script-location", "playwright"], check=False)
    importlib.invalidate_caches()
    try:  # pip pode ter criado agora a pasta de pacotes do usuário, que o Python só lê ao iniciar
        import site

        site.addsitedir(site.getusersitepackages())
    except Exception:
        pass
    return disponivel()


class Resposta:
    """Imita requests.Response, para o scraper reaproveitar a mesma análise."""

    def __init__(self, url: str, status: int, corpo: str | bytes, tipo: str = "text/html; charset=utf-8"):
        self.url = url
        self.status_code = status
        self.content = corpo.encode("utf-8") if isinstance(corpo, str) else corpo
        self.headers = {"content-type": tipo}

    @property
    def text(self) -> str:
        return self.content.decode("utf-8", errors="replace")

    def json(self):
        return json.loads(self.text)


_FETCH_JS = """async ([u, limite]) => {
  try {
    const r = await fetch(u, {credentials: 'same-origin'});
    const b = new Uint8Array(await r.arrayBuffer()).subarray(0, limite);
    let s = '';
    for (let i = 0; i < b.length; i += 0x8000) s += String.fromCharCode.apply(null, b.subarray(i, i + 0x8000));
    return [r.status, r.headers.get('content-type') || '', btoa(s), r.url];
  } catch (e) { return [0, '', '', String(e)]; }
}"""


def _enter_apertado() -> bool:
    """Enter no console durante a espera = pular este site."""
    try:
        import msvcrt  # Windows

        apertou = False
        while msvcrt.kbhit():
            apertou = msvcrt.getwch() in "\r\n" or apertou
        return apertou
    except ImportError:
        import select

        try:
            if select.select([sys.stdin], [], [], 0)[0]:
                sys.stdin.readline()
                return True
        except (OSError, ValueError):
            pass
        return False


class Navegador:
    """Uma janela do Edge/Chrome com perfil próprio; abre uma página por vez."""

    def __init__(self, visivel: bool = True, espera_humano: int = 90, canal: str | None = None,
                 executavel: str | None = None, aviso=None):
        try:
            from playwright.sync_api import Error, TimeoutError, sync_playwright
        except ImportError as e:
            raise SemNavegador("componente Playwright não instalado (pip install playwright)") from e
        self._Erro, self._Tempo = Error, TimeoutError
        self.visivel, self.espera_humano = visivel, espera_humano
        self.aviso = aviso or (lambda m: print(m, file=sys.stderr, flush=True))
        self.recusados: set[str] = set()  # sites cuja verificação não foi resolvida (não pergunta de novo)
        self.humano: set[str] = set()  # sites liberados com a sua ajuda
        self.sem_resposta = 0  # pedidos seguidos sem resposta: depois de 2, para de pedir (você saiu de perto)
        self._pw = sync_playwright().start()
        erros = []
        canais = [canal] if canal else ([None] if executavel else ["msedge", "chrome", None])
        for c in canais:
            kw = dict(headless=not visivel, locale="pt-BR", viewport={"width": 1280, "height": 860})
            if executavel:
                kw["executable_path"] = executavel
            elif c:
                kw["channel"] = c
            try:
                pasta = PERFIL / (c or "chromium")
                pasta.mkdir(parents=True, exist_ok=True)
                self.ctx = self._pw.chromium.launch_persistent_context(str(pasta), **kw)
                self.canal = {"msedge": "Microsoft Edge", "chrome": "Google Chrome"}.get(c or "", "Chromium")
                break
            except Exception as e:  # navegador ausente: tenta o próximo
                erros.append(f"{c or 'chromium'}: {str(e).strip().splitlines()[0][:150]}")
        else:
            self._pw.stop()
            raise SemNavegador("nenhum navegador abriu (" + "; ".join(erros) + ")")
        self.ctx.set_default_timeout(30_000)
        self.page = self.ctx.pages[0] if self.ctx.pages else self.ctx.new_page()
        self.reqs: list[str] = []
        self.page.on("request", self._anota)

    # ------------------------------------------------------------------ básico

    def _anota(self, req):
        try:
            if req.resource_type in ("script", "xhr", "fetch", "document") and len(self.reqs) < 400:
                self.reqs.append(req.url[:300])
        except Exception:
            pass

    def fechar(self):
        for f in (self.ctx.close, self._pw.stop):
            try:
                f()
            except Exception:
                pass

    def _assenta(self, ms: int = 4000):
        try:
            self.page.wait_for_load_state("networkidle", timeout=ms)
        except Exception:
            pass

    def _html(self) -> str:
        for _ in range(3):
            try:
                return self.page.content()
            except Exception:  # página ainda navegando
                self.page.wait_for_timeout(700)
        return ""

    def _ir(self, url: str, tempo: int):
        try:
            return self.page.goto(url, wait_until="domcontentloaded", timeout=tempo * 1000)
        except self._Tempo:
            return None
        except self._Erro as e:
            msg = str(e)
            if "ERR_ABORTED" in msg or "Download is starting" in msg:
                return None
            raise requests.ConnectionError(msg.splitlines()[0][:200]) from None

    # ------------------------------------------------------------------ verificação "não sou robô"

    def _passou(self) -> bool:
        return not S.tela_de_verificacao(self._html())

    def _espera_verificacao(self, host: str) -> bool:
        """Espera a verificação do próprio site; se precisar de clique, pede a você. True = liberou."""
        if host in self.recusados:
            return False
        fim = time.monotonic() + ESPERA_AUTOMATICA
        while time.monotonic() < fim:
            self.page.wait_for_timeout(1000)
            if self._passou():
                self._assenta()
                return True
        if not self.visivel or self.espera_humano <= 0 or self.sem_resposta >= 2:
            self.recusados.add(host)
            return False
        try:
            self.page.bring_to_front()
        except Exception:
            pass
        self.aviso(f"\a\n  >> {host} pediu a verificação \"não sou robô\". Clique na caixa da janela do navegador "
                   f"(espero até {self.espera_humano} s; Enter aqui = pular este site).")
        fim = time.monotonic() + self.espera_humano
        pulou = False
        while time.monotonic() < fim:
            self.page.wait_for_timeout(1000)
            if _enter_apertado():
                pulou = True
                break
            if self._passou():
                self._assenta()
                self.humano.add(host)
                self.sem_resposta = 0
                self.aviso("     liberado, continuando…")
                return True
        self.recusados.add(host)
        self.sem_resposta = 0 if pulou else self.sem_resposta + 1
        self.aviso("     pulado (fica em \"Verificar manualmente\").")
        if self.sem_resposta >= 2:
            self.aviso("     Sem resposta duas vezes: os próximos sites que pedirem verificação serão pulados.")
        return False

    # ------------------------------------------------------------------ leitura

    def abrir(self, url: str, tempo: int = 35) -> Resposta:
        """Abre a página e devolve o HTML depois do JavaScript, com os endereços que a página carregou."""
        self.reqs.clear()
        resp = self._ir(url, tempo)
        self._assenta()
        status = resp.status if resp is not None else 200
        html = self._html()
        if resp is None and len(html) < 500:
            raise requests.Timeout(f"a página não carregou em {tempo} s")
        if S.tela_de_verificacao(html):
            if self._espera_verificacao(urlparse(url).netloc.lower()):
                html, status = self._html(), 200
        extra = ""
        if self.reqs:  # scripts e chamadas que a página fez (ex.: SDK do gateway carregado depois)
            extra = ("\n<script type=\"text/x-requisicoes-do-navegador\">\n"
                     + "\n".join(dict.fromkeys(self.reqs)) + "\n</script>")
        return Resposta(self.page.url or url, status, html + extra)

    def buscar(self, url: str, limite: int = 6_000_000) -> Resposta:
        """Arquivo (JSON, XML, robots.txt) pelo próprio navegador: fetch na página do mesmo site."""
        atual = urlparse(self.page.url or "")
        alvo = urlparse(url)
        if (atual.scheme, atual.netloc) != (alvo.scheme, alvo.netloc):
            self.abrir(f"{alvo.scheme}://{alvo.netloc}/robots.txt")  # mesma origem, sem abrir outra página
        try:
            st, tipo, b64, final = self.page.evaluate(_FETCH_JS, [url, limite])
        except self._Erro:
            return Resposta(url, 0, b"", "")
        return Resposta(final or url, int(st or 0), base64.b64decode(b64 or ""), tipo or "")


class NavegadorFetcher(SC.Fetcher):
    """Fetcher do scraper que abre as páginas no navegador.

    robots.txt, sitemaps e APIs tentam antes a leitura normal (mais rápida) e só passam pelo navegador
    quando o site recusa.
    """

    def __init__(self, nav: Navegador, timeout: int = SC.TIMEOUT):
        super().__init__(timeout)
        self.nav = nav

    @staticmethod
    def _recusou(r) -> bool:
        return r.status_code in (401, 403, 429, 503) or S.tela_de_verificacao(SC._texto(r)[:200_000])

    def allowed(self, url: str) -> bool:
        p = urlparse(url)
        base = f"{p.scheme}://{p.netloc}"
        if base not in self.robots:
            texto = None
            try:
                r = self._raw_get(base + "/robots.txt", max_bytes=500_000)
                if self._recusou(r):
                    raise requests.RequestException("recusado")
                if r.status_code == 200 and "html" not in r.headers.get("content-type", ""):
                    texto = r.text
            except requests.RequestException:
                self.nav.abrir(base + "/robots.txt")  # passa pela verificação do site, se houver
                r = self.nav.buscar(base + "/robots.txt", 500_000)
                if r.status_code == 200 and "html" not in r.headers.get("content-type", ""):
                    texto = r.text
            if texto is None:
                self.robots[base] = None
            else:
                rp = urllib.robotparser.RobotFileParser()
                rp.parse(texto.splitlines())
                self.robots[base] = rp
        rp = self.robots[base]
        return True if rp is None else rp.can_fetch(SC.ROBOTS_UA, url)

    def get_pagina(self, url: str, max_bytes: int = SC.MAX_BYTES):
        if not self.allowed(url):
            raise PermissionError("robots.txt")
        return self.nav.abrir(url)

    def get(self, url: str, max_bytes: int = SC.MAX_BYTES):
        if not self.allowed(url):
            raise PermissionError("robots.txt")
        try:
            r = self._raw_get(url, max_bytes)
            if not self._recusou(r):
                return r
        except requests.RequestException:
            pass
        return self.nav.buscar(url, max_bytes)


def _observacao(nav: Navegador, r: SC.Result) -> str:
    host = urlparse(r.url_final or r.site).netloc.lower()
    if r.status == "bloqueado_antibot":
        return "aberto no navegador: o site pediu verificação \"não sou robô\" e ela não foi concluída"
    if r.status.startswith(("http_", "erro")):
        return "aberto no navegador: o site recusou também"
    return "lido pelo navegador" + (" (depois da sua verificação)" if host in nav.humano else "")


def reler(sites: list[str], alvo: str = "Rede", nicho: NichoMatcher | None = None, produto: Produto | None = None,
          produto_quando: str = "alvo", visivel: bool = True, espera_humano: int = 90, so_lojas: bool = True,
          ao_resultado=None, aviso=None, canal: str | None = None, executavel: str | None = None) -> list[SC.Result]:
    """Abre os sites no navegador (um por vez) e devolve os resultados no mesmo formato do scraper."""
    nav = Navegador(visivel=visivel, espera_humano=espera_humano, canal=canal, executavel=executavel, aviso=aviso)
    (aviso or (lambda m: print(m, file=sys.stderr, flush=True)))(
        f"  Navegador aberto: {nav.canal}{'' if visivel else ' (oculto)'}. Não feche a janela dele.")
    antes = SC.MAX_EXTRA_PAGES
    SC.MAX_EXTRA_PAGES = 1  # no navegador: início + 1 página de pagamento + 1 de produto
    out: list[SC.Result] = []
    try:
        for i, s in enumerate(sites, 1):
            if nav.page.is_closed():  # você fechou a aba/janela: tenta abrir outra; se não der, para
                try:
                    nav.page = nav.ctx.new_page()
                    nav.page.on("request", nav._anota)
                except Exception:
                    (aviso or print)("  A janela do navegador foi fechada: parando o modo navegador.")
                    break
            f = NavegadorFetcher(nav)
            try:
                r = SC._scan_site(f, s, alvo, so_lojas, nicho, produto, produto_quando)
            except Exception as e:  # nunca para por causa de um site
                r = SC.Result(site=SC.normalize(s), status=f"erro: {type(e).__name__}", alvo=alvo)
            finally:
                f.close()
            r.observacao = _observacao(nav, r)
            out.append(r)
            if ao_resultado:
                ao_resultado(i, len(sites), r)
            try:
                nav.page.goto("about:blank")
            except Exception:
                pass
    finally:
        SC.MAX_EXTRA_PAGES = antes
        nav.fechar()
    return out


def sites_bloqueados(caminho: str) -> list[str]:
    """Sites que recusaram o robô numa varredura anterior (.json do scraper, planilha .xlsx ou lista .txt)."""
    p = Path(caminho)
    if p.suffix.lower() == ".txt":
        return SC.read_sites([str(p)])
    if p.suffix.lower() == ".json":
        rows = json.loads(p.read_text(encoding="utf-8"))
    else:
        from openpyxl import load_workbook

        wb = load_workbook(p, read_only=True)
        abas = ["Verificar manualmente"] if "Verificar manualmente" in wb.sheetnames else wb.sheetnames
        rows = []
        for aba in abas:
            it = wb[aba].iter_rows(values_only=True)
            cab = [str(c or "") for c in next(it, [])]
            rows += [dict(zip(cab, linha)) for linha in it]
    vistos, out = set(), []
    for r in rows:
        st = str(r.get("status") or "")
        site = str(r.get("site") or "")
        if site.startswith("http") and st.startswith(BLOQUEIOS) and site not in vistos:
            vistos.add(site)
            out.append(site)
    return out


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("entrada", help="varredura .json, planilha .xlsx (aba Verificar manualmente) ou lista .txt")
    ap.add_argument("-o", "--saida", default="resultados/navegador", help="prefixo dos arquivos de saída")
    ap.add_argument("--alvo", default="todos", help="gateway procurado (ex.: Rede) ou todos (padrão)")
    ap.add_argument("--nicho")
    ap.add_argument("--produto", help="palavra-chave de produto (ex.: monitor)")
    ap.add_argument("--produto-quando", choices=("alvo", "todos"), default=None,
                    help="conferir o produto só nas lojas com o gateway-alvo ou em todas (padrão com --alvo todos)")
    ap.add_argument("--oculto", action="store_true", help="sem janela (sites que pedirem clique são pulados)")
    ap.add_argument("--espera", type=int, default=90, help="segundos esperando você clicar na verificação")
    ap.add_argument("--limite", type=int, help="no máximo N sites")
    ap.add_argument("--canal", choices=("msedge", "chrome"), help="navegador (padrão: Edge, senão Chrome)")
    ap.add_argument("--executavel", help="caminho de outro navegador Chromium")
    ap.add_argument("--formatos", default="csv,xlsx,json")
    a = ap.parse_args(argv)
    todos = a.alvo.lower() in SC.TODOS
    if todos:
        a.alvo = "todos"
    elif a.alvo not in S.GATEWAYS:
        ap.error(f"--alvo deve ser um de: {', '.join(S.GATEWAYS)} ou todos")
    quando = a.produto_quando or ("todos" if todos else "alvo")
    sites = sites_bloqueados(a.entrada)[: a.limite] if a.limite else sites_bloqueados(a.entrada)
    if not sites:
        print("Nenhum site bloqueado nessa entrada.", file=sys.stderr)
        return []
    if not instalar():
        raise SystemExit("Não consegui instalar o Playwright (pip install playwright).")
    produto = Produto(a.produto) if a.produto else None
    nicho = NichoMatcher.from_arg(a.nicho) if a.nicho else None
    print(f"Abrindo {len(sites)} sites no navegador…", file=sys.stderr)

    def mostra(i, n, r):
        marca = ""
        if r.usa_alvo != "nao":
            marca = f">> {a.alvo.upper()} {'CONFIRMADA' if r.usa_alvo == 'sim' else 'provável'} "
        if r.vende_produto in ("sim", "provavel"):
            marca += f"[vende {produto.texto}] "
        extra = f" | {r.gateways}" if r.gateways else ""
        print(f"  [{i}/{n}] {marca}{r.status:<18} {r.site}{extra}", file=sys.stderr, flush=True)

    res = reler(sites, a.alvo, nicho, produto, quando, visivel=not a.oculto, espera_humano=a.espera,
                ao_resultado=mostra, canal=a.canal, executavel=a.executavel)
    SC.write_outputs(res, a.saida, tuple(x for x in a.formatos.split(",") if x))
    ok = sum(r.status == "ok" for r in res)
    print(f"\nLidos pelo navegador: {ok} de {len(res)}. Arquivos: {a.saida}.*", file=sys.stderr)
    return res


if __name__ == "__main__":
    main()
