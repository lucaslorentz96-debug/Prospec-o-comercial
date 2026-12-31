"""Modo navegador: abre no Edge/Chrome do seu computador os sites que recusaram a leitura normal do robô.

Como funciona:
  - usa o navegador já instalado (Microsoft Edge ou Google Chrome) por meio do Playwright;
  - perfil próprio em dados/navegador (não usa o seu Edge/Chrome do dia a dia, nem senhas ou histórico);
  - abre cada site como uma pessoa: página inicial, 1 página de pagamento e 1 de produto, com pausas;
  - lê 4 sites ao mesmo tempo, cada um numa aba da mesma janela (--abas muda o número; sozinho, 6);
  - a análise é a mesma do robô (gateway por meio de pagamento, plataforma, contatos, produto);
  - NÃO disfarça nada: o navegador se apresenta como controlado por automação, sem "user agent" falso, sem
    resolver CAPTCHA sozinho e sem serviços de quebra de CAPTCHA;
  - se o site mostrar "Verificando acesso…" / "Confirme que é humano", o programa espera a verificação do
    próprio site terminar; se ela pedir um clique, avisa na tela para VOCÊ clicar na janela (ou pula);
  - sozinho (--espera 0, o que o assistente usa): não pede clique nenhum; o site cuja verificação não passa
    sozinha fica separado, e no fim você escolhe se quer clicar nesses (sites_para_clique);
  - não abre ao mesmo tempo várias lojas do mesmo servidor: Tray, Nuvemshop, Shopify… atendem milhares de
    lojas no mesmo servidor, que recusa quem abre muitas de uma vez. Se o servidor de muitas lojas recusar
    várias seguidas (bloqueio do seu IP por excesso de acessos), as lojas dele que faltam ficam para depois;
  - tela de pagamento (--pagamento): uma loja por vez, VOCÊ põe um produto no carrinho e vai até a forma de
    pagamento (entrando ou se cadastrando na loja, se ela pedir; a janela "Meus dados" copia os seus dados para
    colar). O programa não clica nem preenche nada na loja: só lê as opções da tela e anota quem cobra cada meio;
  - respeita o robots.txt.

Uso (normalmente o assistente faz isso sozinho):
    python -m prospector.navegador resultados/x/varredura.json -o resultados/x/navegador
    python -m prospector.navegador resultados/prospeccao_todos_gateways.xlsx -o resultados/bloqueados_navegador
    python -m prospector.navegador resultados/x/varredura.json --alvo Getnet   (destaca um gateway)
    python -m prospector.navegador lista.txt --oculto        (sem janela; quem pedir clique é pulado)
    python -m prospector.navegador resultados/x/varredura.json --sozinho   (robô devagar + navegador sem clique)
    python -m prospector.navegador resultados/x/varredura.json --pagamento (lojas com selo: tela de pagamento)
"""
from __future__ import annotations

import argparse
import asyncio
import base64
import concurrent.futures
import importlib
import json
import queue
import re
import subprocess
import sys
import threading
import time
import urllib.robotparser
from dataclasses import fields
from pathlib import Path
from urllib.parse import urlparse

import requests

from . import ao_fechar as AF
from . import meios as M
from . import meus_dados as MD
from . import scraper as SC
from . import signatures as S
from .nichos import NichoMatcher
from .produto import Produto

PERFIL = Path(__file__).resolve().parent.parent / "dados" / "navegador"
BLOQUEIOS = SC.PARA_O_NAVEGADOR  # o que o navegador relê de uma varredura anterior
ESPERA_AUTOMATICA = 15  # segundos para a verificação do próprio site terminar sozinha
PAGAMENTO_MIN = 15  # minutos esperando você chegar na tela de pagamento de uma loja
SEM_NOME_SEG = 60  # tela de pagamento que não diz o gateway: segundos até seguir para a próxima loja
ABAS = 4  # sites abertos ao mesmo tempo, um em cada aba
ABAS_SOZINHO = 6  # sem ninguém clicando, dá para abrir mais
POR_SERVIDOR = 2  # sites do mesmo servidor abertos ao mesmo tempo
RECUSAS_SEGUIDAS = 6  # recusas seguidas de um servidor com muitas lojas: bloqueou o seu IP por excesso de acessos
SERVIDOR_GRANDE = 8  # servidor de pelo menos tantos sites da lista: é de uma plataforma de lojas
ADIADO = "adiado"  # o servidor do site estava recusando tudo: não foi aberto agora (fica como estava)
PEDIU_CLIQUE = "pediu a verificação"  # na observação: a verificação "não sou robô" não passou sozinha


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
    """Uma janela do Edge/Chrome com perfil próprio. Cada site é lido numa aba (Aba) e várias abas trabalham
    ao mesmo tempo. O Playwright roda num fio (thread) só dele; as abas são usadas pelos fios da varredura."""

    def __init__(self, visivel: bool = True, espera_humano: int = 90, canal: str | None = None,
                 executavel: str | None = None, aviso=None, logar: bool = False):
        try:
            from playwright.async_api import Error, TimeoutError, async_playwright
        except ImportError as e:
            raise SemNavegador("componente Playwright não instalado (pip install playwright)") from e
        self._Erro, self._Tempo = Error, TimeoutError
        self.visivel, self.espera_humano = visivel, espera_humano
        self.logar = logar  # pausar na parede de login para VOCÊ entrar (confirmar gateway logado)
        self.aviso = aviso or (lambda m: print(m, file=sys.stderr, flush=True))
        self.recusados: set[str] = set()  # sites cuja verificação não foi resolvida (não pergunta de novo)
        self.logados: set[str] = set()  # sites em que você já entrou (o perfil guarda o cookie)
        self.recusou_login: set[str] = set()  # sites cujo login você pulou (não pergunta de novo)
        self.humano: set[str] = set()  # sites liberados com a sua ajuda
        self.pulados: set[str] = set()  # sites em que você não clicou na verificação (pulou ou não respondeu)
        self.desafios: dict[str, str] = {}  # site → tela de verificação que não passou (não abre de novo)
        self.sem_resposta = 0  # pedidos seguidos sem resposta: depois de 2, para de pedir (você saiu de perto)
        self.fechar_popups = True  # janela que o site abre sozinho fecha (na tela de pagamento quem navega é você)
        self.meus = MD.ler() if logar else {}  # seus dados: tirados do que é anotado das lojas lidas com login
        self.do_programa: set = set()  # páginas em que o programa lê sozinho (não são a sua tela de pagamento)
        self.fechado = False  # a janela foi fechada (por você ou no fim)
        self._parado = False
        self._loop = asyncio.new_event_loop()
        self._fio = threading.Thread(target=self._loop.run_forever, name="navegador", daemon=True)
        self._fio.start()
        try:
            self._rodar(self._abre(async_playwright, canal, executavel), 180)
        except BaseException:
            self._para()
            raise

    # ------------------------------------------------------------------ fio do navegador

    def _rodar(self, tarefa, tempo: float | None = None):
        """Roda uma tarefa no fio do navegador e devolve o resultado (ou a exceção dela)."""
        if self._parado:
            tarefa.close()
            raise SemNavegador("o navegador foi fechado")
        fut = asyncio.run_coroutine_threadsafe(tarefa, self._loop)
        limite = None if tempo is None else time.monotonic() + tempo
        while True:
            try:
                return fut.result(timeout=1)
            except concurrent.futures.TimeoutError:
                if fut.done():  # a própria tarefa terminou com TimeoutError
                    raise
                if self._parado:
                    fut.cancel()
                    raise SemNavegador("o navegador foi fechado") from None
                if limite is not None and time.monotonic() > limite:
                    fut.cancel()
                    raise requests.ReadTimeout("o navegador não respondeu") from None

    async def _abre(self, async_playwright, canal, executavel):
        self._vez_humano = asyncio.Lock()  # um pedido de clique por vez
        self._pw = await async_playwright().start()
        erros = []
        canais = [canal] if canal else ([None] if executavel else ["msedge", "chrome", None])
        for c in canais:
            kw = dict(headless=not self.visivel, locale="pt-BR", viewport={"width": 1280, "height": 860})
            if executavel:
                kw["executable_path"] = executavel
            elif c:
                kw["channel"] = c
            try:
                pasta = PERFIL / (c or "chromium")
                pasta.mkdir(parents=True, exist_ok=True)
                self.ctx = await self._pw.chromium.launch_persistent_context(str(pasta), **kw)
                self.canal = {"msedge": "Microsoft Edge", "chrome": "Google Chrome"}.get(c or "", "Chromium")
                break
            except Exception as e:  # navegador ausente: tenta o próximo
                erros.append(f"{c or 'chromium'}: {str(e).strip().splitlines()[0][:150]}")
        else:
            await self._pw.stop()
            raise SemNavegador("nenhum navegador abriu (" + "; ".join(erros) + ")")
        self.ctx.set_default_timeout(30_000)
        self.ctx.on("close", lambda *_: setattr(self, "fechado", True))
        self.ctx.on("page", self._popup)
        self._sobra = list(self.ctx.pages)  # a aba que o navegador abre sozinho vira a primeira aba

    def _popup(self, page):
        """Janela que o site abriu sozinho (propaganda, chat): fecha, para não acumular numa leitura longa.
        Com fechar_popups desligado (você navegando), fecha só as que a aba do programa abriu."""
        async def fecha():
            try:
                quem = await page.opener()
                if quem is not None and (self.fechar_popups or quem in self.do_programa):
                    await page.close()
            except Exception:
                pass

        asyncio.ensure_future(fecha())

    def nova_aba(self) -> "Aba":
        aba = Aba(self, self._rodar(self._nova_pagina(), 60))
        self._rodar(aba._liga(), 30)
        return aba

    async def _nova_pagina(self):
        return self._sobra.pop() if self._sobra else await self.ctx.new_page()

    def fechar(self):
        if self._parado:
            return
        try:  # fecha a janela primeiro: o que as abas estavam fazendo termina com erro, na hora
            asyncio.run_coroutine_threadsafe(self._fecha(), self._loop).result(30)
        except Exception:
            pass
        self._para()

    async def _fecha(self):
        self.fechado = True
        for f in (self.ctx.close, self._pw.stop):
            try:
                await f()
            except Exception:
                pass

    def _para(self):
        self._parado = True
        self._loop.call_soon_threadsafe(self._loop.stop)
        self._fio.join(10)


class Aba:
    """Uma aba do navegador; um fio da varredura por vez lê um site nela."""

    def __init__(self, nav: Navegador, page):
        self.nav, self.page = nav, page
        self.reqs: list[str] = []
        self.sozinha = False  # lê sem pedir nada a você (a aba do programa, enquanto você navega na sua)

    async def _liga(self):
        self.page.on("request", self._anota)

    def _anota(self, req):
        try:
            if req.resource_type in ("script", "xhr", "fetch", "document") and len(self.reqs) < 400:
                self.reqs.append(req.url[:300])
        except Exception:
            pass

    # ------------------------------------------------------------------ chamadas dos fios da varredura

    def fechada(self) -> bool:
        return self.nav.fechado or self.page.is_closed()

    def _limite(self, tempo: int) -> float | None:
        """Tempo máximo de uma chamada. Sem ninguém para clicar, nada pode prender a aba (página que nunca
        termina de carregar, servidor que não responde); com você clicando, a espera é a sua."""
        if self.nav.visivel and self.nav.espera_humano > 0 and not self.sozinha:
            return None
        return tempo + ESPERA_AUTOMATICA + 60

    def abrir(self, url: str, tempo: int = 35) -> Resposta:
        """Abre a página e devolve o HTML depois do JavaScript, com os endereços que a página carregou."""
        return self.nav._rodar(self._abrir(url, tempo), self._limite(tempo))

    def buscar(self, url: str, limite: int = 6_000_000) -> Resposta:
        """Arquivo (JSON, XML, robots.txt) pelo próprio navegador: fetch na página do mesmo site."""
        tempo = self._limite(35)
        return self.nav._rodar(self._buscar(url, limite), tempo and tempo + 30)

    def limpar(self):
        try:
            self.nav._rodar(self.page.goto("about:blank"), 15)
        except Exception:
            pass

    # ------------------------------------------------------------------ no fio do navegador

    async def _assenta(self, ms: int = 4000):
        try:
            await self.page.wait_for_load_state("networkidle", timeout=ms)
        except Exception:
            pass

    async def _html(self) -> str:
        for _ in range(3):
            try:
                return await self.page.content()
            except Exception:  # página ainda navegando
                if self.page.is_closed():
                    raise requests.ConnectionError("a aba do navegador foi fechada") from None
                await asyncio.sleep(0.7)
        return ""

    async def _ir(self, url: str, tempo: int):
        try:
            return await self.page.goto(url, wait_until="domcontentloaded", timeout=tempo * 1000)
        except self.nav._Tempo:
            return None
        except self.nav._Erro as e:
            msg = str(e).splitlines()[0][:200]
            if "ERR_ABORTED" in msg or "Download is starting" in msg:
                return None
            if re.search(r"ERR_CERT|ERR_SSL", msg):
                raise requests.exceptions.SSLError(msg) from None
            if re.search(r"ERR_(?:CONNECTION_)?TIMED_OUT", msg):
                raise requests.ConnectTimeout(msg) from None
            raise requests.ConnectionError(msg) from None

    async def _passou(self) -> bool:
        return not S.tela_de_verificacao(await self._html())

    async def _espera_verificacao(self, host: str) -> bool:
        """Espera a verificação do próprio site; se precisar de clique, pede a você. True = liberou."""
        nav = self.nav
        if host in nav.recusados:
            return False
        fim = time.monotonic() + ESPERA_AUTOMATICA
        while time.monotonic() < fim:
            await asyncio.sleep(1)
            if await self._passou():
                await self._assenta()
                return True
        if self.sozinha:  # quem pede o clique é a sua aba, se a loja pedir para você também
            return False
        if not nav.visivel or nav.espera_humano <= 0 or nav.sem_resposta >= 2:
            nav.recusados.add(host)
            return False
        async with nav._vez_humano:  # um pedido por vez; as outras abas seguem trabalhando
            if await self._passou():  # liberou enquanto esperava a vez
                await self._assenta()
                return True
            if nav.sem_resposta >= 2:
                nav.recusados.add(host)
                return False
            try:
                await self.page.bring_to_front()
            except Exception:
                pass
            nav.aviso(f"\a\n  >> {host} pediu a verificação \"não sou robô\". Clique na caixa da janela do "
                      f"navegador (espero até {nav.espera_humano} s; Enter aqui = pular este site).")
            fim = time.monotonic() + nav.espera_humano
            pulou = False
            while time.monotonic() < fim:
                await asyncio.sleep(1)
                if _enter_apertado():
                    pulou = True
                    break
                if await self._passou():
                    await self._assenta()
                    nav.humano.add(host)
                    nav.sem_resposta = 0
                    nav.aviso("     liberado, continuando…")
                    return True
            nav.recusados.add(host)
            nav.pulados.add(host)
            nav.sem_resposta = 0 if pulou else nav.sem_resposta + 1
            nav.aviso("     pulado (fica em \"Verificar manualmente\").")
            if nav.sem_resposta >= 2:
                nav.aviso("     Sem resposta duas vezes: os próximos sites que pedirem verificação serão pulados.")
            return False

    async def _espera_login(self, host: str) -> bool:
        """Parede de login: pede para VOCÊ entrar na janela (seu e-mail e senha, na página da própria loja).
        True = a página saiu do login. O cookie fica salvo no perfil, então é uma vez por loja."""
        nav = self.nav
        if host in nav.logados:
            return True
        if self.sozinha or host in nav.recusou_login or not nav.visivel or nav.espera_humano <= 0 \
                or nav.sem_resposta >= 2:
            return False
        async with nav._vez_humano:  # um pedido por vez; as outras abas seguem trabalhando
            if not S.tela_de_login(await self._html(), self.page.url):  # saiu do login enquanto esperava a vez
                nav.logados.add(host)
                return True
            try:
                await self.page.bring_to_front()
            except Exception:
                pass
            nav.aviso(f"\a\n  >> {host} pede login para ver o pagamento. Entre na janela do navegador com os SEUS "
                      f"dados (e-mail e senha, na página da loja); eu sigo sozinho depois. Espero até "
                      f"{nav.espera_humano} s; Enter aqui = pular esta loja.")
            fim = time.monotonic() + nav.espera_humano
            pulou = False
            while time.monotonic() < fim:
                await asyncio.sleep(1)
                if _enter_apertado():
                    pulou = True
                    break
                if not S.tela_de_login(await self._html(), self.page.url):
                    await self._assenta()
                    nav.logados.add(host)
                    nav.sem_resposta = 0
                    nav.aviso("     logado, continuando…")
                    return True
            nav.recusou_login.add(host)
            nav.sem_resposta = 0 if pulou else nav.sem_resposta + 1
            nav.aviso("     pulado (fica como \"selo\": confirme a loja na mão).")
            return False

    async def _abrir(self, url: str, tempo: int) -> Resposta:
        host = urlparse(url).netloc.lower()
        if host in self.nav.desafios and not self.sozinha:  # a verificação não passou: não abre de novo
            return Resposta(url, 403, self.nav.desafios[host])
        self.reqs.clear()
        resp = await self._ir(url, tempo)
        await self._assenta()
        status = resp.status if resp is not None else 200
        html = await self._html()
        if resp is None and len(html) < 500:
            raise requests.ReadTimeout(f"a página não carregou em {tempo} s")
        if S.tela_de_verificacao(html):
            if await self._espera_verificacao(host):
                html, status = await self._html(), 200
            elif not self.sozinha:  # (a sua aba ainda pode passar: a da leitura sozinha não marca o site)
                self.nav.desafios[host] = html
        if self.nav.logar and S.tela_de_login(html, self.page.url):
            if await self._espera_login(urlparse(url).netloc.lower()):
                html, status = await self._html(), 200
        extra = ""
        if self.reqs:  # scripts e chamadas que a página fez (ex.: SDK do gateway carregado depois)
            extra = ("\n<script type=\"text/x-requisicoes-do-navegador\">\n"
                     + "\n".join(dict.fromkeys(self.reqs)) + "\n</script>")
        return Resposta(self.page.url or url, status, html + extra)

    async def _buscar(self, url: str, limite: int) -> Resposta:
        atual = urlparse(self.page.url or "")
        alvo = urlparse(url)
        if (atual.scheme, atual.netloc) != (alvo.scheme, alvo.netloc):
            await self._abrir(f"{alvo.scheme}://{alvo.netloc}/robots.txt", 35)  # mesma origem, sem outra página
        try:
            st, tipo, b64, final = await self.page.evaluate(_FETCH_JS, [url, limite])
        except self.nav._Erro:
            return Resposta(url, 0, b"", "")
        return Resposta(final or url, int(st or 0), base64.b64decode(b64 or ""), tipo or "")

    # ------------------------------------------------------------------ tela de pagamento (você navega)

    def so_esta(self):
        """Fecha as outras abas suas (o checkout da loja anterior não pode ser lido como o da próxima)."""
        async def fecha():
            for p in list(self.nav.ctx.pages):
                if p is not self.page and p not in self.nav.do_programa:
                    try:
                        await p.close()
                    except Exception:
                        pass
        try:
            self.nav._rodar(fecha(), 30)
        except Exception:
            pass

    async def _le_tela(self) -> dict | None:
        """A tela de pagamento em qualquer aba aberta (a loja pode abrir o checkout numa aba nova)."""
        for page in reversed(list(self.nav.ctx.pages)):  # a mais nova primeiro
            try:
                if page in self.nav.do_programa or page.is_closed() or not (page.url or "").startswith("http"):
                    continue
                rotulos, quadros = [], []
                for fr in page.frames:
                    try:
                        rotulos += await asyncio.wait_for(fr.evaluate(_OPCOES_JS), 5) or []
                    except Exception:  # quadro navegando ou fechado
                        pass
                    if fr is not page.main_frame and (fr.url or "").startswith("http"):
                        quadros.append(fr.url)
                tela = ler_tela(page.url, rotulos, quadros)
                if tela:
                    return tela
            except Exception:
                continue
        return None

    async def _vigia_pagamento(self, minutos: int, sem_nome: int | None = None) -> tuple[dict | None, str]:
        """Espera você chegar na tela de pagamento e lê as opções dela. Devolve (tela, motivo): "lida" (as opções
        dizem o gateway), "sem_nome" (a tela ficou sem_nome segundos sem dizer o gateway), "enter" (você pulou a
        loja), "tempo" (passou do limite) ou "janela" (fechou o navegador). Com "enter" e "tempo", tela é a
        melhor tela de pagamento vista até ali (ou None)."""
        fim = time.monotonic() + minutos * 60
        sem_nome = sem_nome or SEM_NOME_SEG
        melhor, antes, iguais, desde, avisou = None, None, 0, 0.0, False
        while time.monotonic() < fim:
            await asyncio.sleep(1.5)
            if self.nav.fechado:
                return melhor, "janela"
            if _enter_apertado():
                return melhor, "enter"
            tela = await self._le_tela()
            if not tela:
                antes, iguais = None, 0
                continue
            chave = (tuple(tela["todos"]), tuple(sorted(tela["gateways"])))
            if chave == antes:
                iguais += 1
            else:  # a tela mudou (carregando, ou você escolheu uma opção): conta de novo
                antes, iguais, desde = chave, 0, time.monotonic()
            if melhor is None or len(tela["gateways"]) >= len(melhor["gateways"]):
                melhor = tela
            if tela["nomeados"] and iguais >= 2:  # a mesma tela em três leituras seguidas: terminou de carregar
                return tela, "lida"
            if tela["nomeados"]:
                continue
            if not avisou:
                avisou = True
                self.nav.aviso(f"\a     Vi a tela de pagamento ({', '.join(tela['tipos'])}), mas as opções não dizem o "
                               "gateway.\n     Se quiser, clique na opção de cartão: às vezes o formulário mostra de "
                               f"quem é. Sigo para a próxima loja em {sem_nome} s (Enter aqui = já).")
            if time.monotonic() - desde >= sem_nome:
                return melhor, "sem_nome"
        return melhor, "tempo"


class NavegadorFetcher(SC.Fetcher):
    """Fetcher do scraper que abre as páginas numa aba do navegador.

    robots.txt, sitemaps e APIs tentam antes a leitura normal (mais rápida) e só passam pelo navegador
    quando o site recusa.
    """

    def __init__(self, aba: Aba, timeout: int = SC.TIMEOUT):
        super().__init__(timeout)
        self.aba = aba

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
                self.aba.abrir(base + "/robots.txt")  # passa pela verificação do site, se houver
                r = self.aba.buscar(base + "/robots.txt", 500_000)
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
        return self.aba.abrir(url)

    def get(self, url: str, max_bytes: int = SC.MAX_BYTES):
        if not self.allowed(url):
            raise PermissionError("robots.txt")
        try:
            r = self._raw_get(url, max_bytes)
            if not self._recusou(r):
                return r
        except requests.RequestException:
            pass
        return self.aba.buscar(url, max_bytes)


def _observacao(nav: Navegador, r: SC.Result) -> str:
    host = urlparse(r.url_final or r.site).netloc.lower()
    quem = SC.quem_recusou(r) if r.status != "ok" else ""
    de = f" ({quem})" if quem else ""
    if r.status == "bloqueado_antibot":
        como = "e ninguém clicou" if host in nav.pulados or urlparse(r.site).netloc.lower() in nav.pulados \
            else "e ela não passou sozinha"
        return f"aberto no navegador: {PEDIU_CLIQUE} \"não sou robô\"{de} {como}"
    if r.status == "fora_do_ar":
        return "aberto no navegador: o site está fora do ar"
    if r.status.startswith("http_"):
        return f"aberto no navegador: o site recusou também{de}"
    if r.status.startswith("erro"):
        return f"aberto no navegador: não abriu também{de}"
    if host in nav.logados:
        return "lido pelo navegador depois do seu login"
    return "lido pelo navegador" + (" (depois da sua verificação)" if host in nav.humano else "")


FECHADO = "erro: navegador fechado"


def reler(sites: list[str], alvo: str = "Rede", nicho: NichoMatcher | None = None, produto: Produto | None = None,
          produto_quando: str = "alvo", visivel: bool = True, espera_humano: int = 90, so_lojas: bool = True,
          ao_resultado=None, aviso=None, canal: str | None = None, executavel: str | None = None,
          abas: int = ABAS, logar: bool = False, servidor: dict[str, str] | None = None) -> list[SC.Result]:
    """Abre os sites no navegador, `abas` ao mesmo tempo (uma aba para cada), e devolve os resultados no
    mesmo formato do scraper. Se a janela for fechada, para e devolve o que já leu.
    espera_humano=0: trabalha sozinho, sem pedir clique (a verificação que não passa sozinha fica de lado).
    logar=True: pausa na parede de login para você entrar com seus dados e lê a loja já logada.
    No máximo POR_SERVIDOR sites do mesmo servidor ao mesmo tempo; os sites de um servidor que está recusando
    tudo (ver Vagas) não são abertos e não entram no resultado (ficam como estavam)."""
    falar = aviso or (lambda m: print(m, file=sys.stderr, flush=True))
    if not sites:
        return []
    if servidor is None:
        if len(sites) > 300:
            falar(f"  Separando os {len(sites)} sites por servidor (para não abrir muitos do mesmo de uma vez)…")
        servidor = servidores(sites)
    abas = max(1, min(abas, len(sites)))
    sites = espalha(sites, servidor, abas)
    vagas = Vagas(servidor, POR_SERVIDOR)
    nav = Navegador(visivel=visivel, espera_humano=espera_humano, canal=canal, executavel=executavel,
                    aviso=aviso, logar=logar)
    sozinho = visivel and espera_humano <= 0 and not logar
    falar(f"  Navegador aberto: {nav.canal}{'' if visivel else ' (oculto)'}, {abas} "
          f"{'abas' if abas > 1 else 'aba'} ao mesmo tempo. "
          + ("Ele trabalha sozinho: não precisa clicar em nada (pode minimizar a janela). " if sozinho else "")
          + "Pode fechar a janela dele quando quiser: o que já foi lido fica salvo.")
    antes = SC.MAX_EXTRA_PAGES
    SC.MAX_EXTRA_PAGES = 1  # no navegador: início + 1 página de pagamento + 1 de produto
    livres: queue.Queue = queue.Queue()
    out: list[SC.Result] = []

    def um(site: str) -> SC.Result:
        if not vagas.entra(site):  # o servidor dele está recusando tudo: fica para depois
            return SC.Result(site=SC.normalize(site), status=ADIADO, alvo=alvo)
        r = None
        try:
            r = _um(site)
            return r
        finally:
            vagas.sai(site, r)

    def _um(site: str) -> SC.Result:
        aba = livres.get()
        try:
            if nav.fechado:
                return SC.Result(site=SC.normalize(site), status=FECHADO, alvo=alvo)
            if aba.fechada():  # você fechou só esta aba: abre outra
                aba = nav.nova_aba()
            f = NavegadorFetcher(aba)
            try:
                r = SC._scan_site(f, site, alvo, so_lojas, nicho, produto, produto_quando)
            except SemNavegador:
                return SC.Result(site=SC.normalize(site), status=FECHADO, alvo=alvo)
            except Exception as e:  # nunca para por causa de um site
                r = SC.Result(site=SC.normalize(site), status=f"erro: {type(e).__name__}", alvo=alvo)
            finally:
                f.close()
            if nav.fechado:
                return SC.Result(site=SC.normalize(site), status=FECHADO, alvo=alvo)
            r.observacao = _observacao(nav, r)
            sem_meus_dados(r, nav.meus)
            aba.limpar()
            return r
        except SemNavegador:
            return SC.Result(site=SC.normalize(site), status=FECHADO, alvo=alvo)
        finally:
            livres.put(aba)

    ex = None
    adiados = 0
    try:
        for _ in range(abas):
            livres.put(nav.nova_aba())
        # o dobro de fios: quem espera a vez de um servidor não deixa uma aba parada
        ex = concurrent.futures.ThreadPoolExecutor(abas * 2, thread_name_prefix="aba")
        futs = [ex.submit(um, s) for s in sites]
        for i, fut in enumerate(concurrent.futures.as_completed(futs), 1):
            r = fut.result()
            if r.status == FECHADO:  # não troca a leitura do robô por "navegador fechado"
                if nav.fechado:
                    falar("\n  A janela do navegador foi fechada: parando o modo navegador.")
                    break
                continue
            if r.status == ADIADO:
                adiados += 1
                continue
            out.append(r)
            if ao_resultado:
                ao_resultado(i, len(sites), r)
    finally:
        if ex is not None:
            ex.shutdown(wait=False, cancel_futures=True)
        SC.MAX_EXTRA_PAGES = antes
        nav.fechar()
        if ex is not None:
            ex.shutdown(wait=True)
    if adiados:
        falar(vagas.aviso(adiados))
    return out


# ---------------------------------------------------------------------- servidores compartilhados

def servidores(sites: list[str], fios: int = 32) -> dict[str, str]:
    """Endereço (IP) do servidor de cada site. Lojas da mesma plataforma (Tray, Nuvemshop, Shopify…) costumam
    responder pelo mesmo servidor, que recusa quem abre muitas delas ao mesmo tempo. Site sem endereço fica de
    fora (não existe mais: o robô e o navegador descobrem sozinhos)."""
    import socket

    def ip(site: str) -> tuple[str, str]:
        host = urlparse(SC.normalize(site)).hostname or ""
        try:
            return site, socket.getaddrinfo(host, 443, type=socket.SOCK_STREAM)[0][4][0]
        except (OSError, UnicodeError, IndexError, ValueError):
            return site, ""

    if not sites:
        return {}
    with concurrent.futures.ThreadPoolExecutor(max(1, min(fios, len(sites))), thread_name_prefix="dns") as ex:
        return {s: i for s, i in ex.map(ip, sites) if i}


def espalha(sites: list[str], servidor: dict[str, str], janela: int) -> list[str]:
    """A mesma ordem (os mais promissores primeiro), mas sem dois sites do mesmo servidor entre `janela` sites
    seguidos, quando dá: os sites abertos ao mesmo tempo ficam em servidores diferentes. O site que precisa
    esperar passa na frente assim que o servidor dele sai da janela."""
    from collections import OrderedDict, deque

    recentes: deque = deque(maxlen=max(0, janela - 1))  # servidores dos últimos sites da fila nova
    espera: OrderedDict[str, deque] = OrderedDict()  # servidor → sites que esperam a vez (na ordem)
    entrada, out = iter(sites), []

    def tira(ip: str) -> str:
        fila = espera[ip]
        site = fila.popleft()
        if not fila:
            del espera[ip]
        return site

    while len(out) < len(sites):
        site = next((tira(ip) for ip in espera if ip not in recentes), None)
        if site is None:
            novo = next(entrada, None)
            if novo is None:  # só sobraram sites de servidores na janela: vai o mais antigo assim mesmo
                site = tira(next(iter(espera)))
            else:
                ip = servidor.get(novo)
                if ip and (ip in recentes or ip in espera):
                    espera.setdefault(ip, deque()).append(novo)
                    continue
                site = novo
        out.append(site)
        recentes.append(servidor.get(site))
    return out


class Vagas:
    """No máximo `por_servidor` sites do mesmo servidor ao mesmo tempo.

    Um servidor que atende muitos sites da lista (SERVIDOR_GRANDE ou mais: é de uma plataforma de lojas) e
    recusou RECUSAS_SEGUIDAS vezes seguidas (erro 403/429 ou conexão derrubada) está bloqueando o seu IP por
    excesso de acessos: insistir não adianta e pode alongar o bloqueio. Os sites dele que faltam não são
    abertos (entra devolve False). Não contam as recusas da Cloudflare e da Vercel: o mesmo endereço delas
    atende sites de donos diferentes, e cada site recusa (ou não) por conta própria."""

    RECUSA = ("http_403", "http_429", "erro: ConnectionError")
    COMPARTILHADOS = {"Cloudflare", "Vercel"}

    def __init__(self, servidor: dict[str, str], por_servidor: int = POR_SERVIDOR,
                 seguidas: int = RECUSAS_SEGUIDAS, grande: int = SERVIDOR_GRANDE):
        from collections import Counter

        self.servidor, self.por_servidor, self.seguidas = servidor, max(1, por_servidor), seguidas
        self.grandes = {ip for ip, n in Counter(servidor.values()).items() if n >= grande}
        self.em_uso: Counter = Counter()
        self.recusas: Counter = Counter()
        self.nome: dict[str, str] = {}  # servidor → quem recusou (ex.: "Tray"), para o aviso
        self.bloqueando: set[str] = set()
        self._cond = threading.Condition()

    def entra(self, site: str) -> bool:
        """Espera a vez no servidor do site. False = o servidor está recusando tudo: não abra o site agora."""
        ip = self.servidor.get(site)
        if not ip:
            return True
        with self._cond:
            while ip not in self.bloqueando and self.em_uso[ip] >= self.por_servidor:
                self._cond.wait(1)
            if ip in self.bloqueando:
                return False
            self.em_uso[ip] += 1
            return True

    def sai(self, site: str, r: SC.Result | None):
        ip = self.servidor.get(site)
        if not ip:
            return
        with self._cond:
            self.em_uso[ip] -= 1
            if r is not None:
                quem = SC.quem_recusou(r)
                if r.status.startswith(self.RECUSA) and quem not in self.COMPARTILHADOS:
                    self.recusas[ip] += 1
                    self.nome[ip] = quem or self.nome.get(ip, "")
                    if self.recusas[ip] >= self.seguidas and ip in self.grandes:
                        self.bloqueando.add(ip)
                elif not r.status.startswith(("erro: navegador",)):
                    self.recusas[ip] = 0
            self._cond.notify_all()

    def aviso(self, adiados: int) -> str:
        quem = ", ".join(sorted({self.nome.get(ip) or f"servidor {ip}" for ip in self.bloqueando}))
        return (f"  {adiados} {'site não foi aberto' if adiados == 1 else 'sites não foram abertos'} agora: o "
                f"servidor deles ({quem}) recusou {self.seguidas} seguidas, o que costuma ser bloqueio do seu IP "
                "por excesso de acessos (costuma passar sozinho depois de um tempo). Eles continuam na lista para a "
                "próxima vez.")


# ---------------------------------------------------------------------- sozinho: robô devagar + navegador

class Gravador:
    """Grava os resultados no .json aos poucos (a cada 10 sites ou 20 s) e, se a janela do programa for
    fechada, na hora (ao_fechar). Um site lido de novo fica só com a leitura mais nova."""

    def __init__(self, saida: str, nome: str = "navegador"):
        self.saida, self.nome = saida, nome
        self.res: dict[str, SC.Result] = {}
        self._novos, self._quando = 0, time.monotonic()
        self._trava = threading.RLock()
        AF.guardar(nome, self.grava)

    def add(self, r: SC.Result):
        with self._trava:
            self.res[r.site] = r
            self._novos += 1
            if self._novos >= 10 or time.monotonic() - self._quando >= 20:
                self._grava()

    def grava(self):
        with self._trava:
            self._grava()

    def _grava(self):
        if self.res:
            SC.write_outputs(list(self.res.values()), self.saida, ("json",))
        self._novos, self._quando = 0, time.monotonic()

    def fim(self) -> list[SC.Result]:
        self.grava()
        AF.soltar(self.nome)
        return list(self.res.values())


def tentar_de_novo(sites: list[str], alvo: str = "todos", nicho: NichoMatcher | None = None,
                   produto: Produto | None = None, produto_quando: str = "alvo", so_lojas: bool = True,
                   fios: int = 8, ao_resultado=None, servidor: dict[str, str] | None = None) -> list[SC.Result]:
    """O robô tenta de novo, devagar: um site por vez em cada servidor. Lê os que recusaram só naquela hora
    (excesso de acessos, limite momentâneo), bem mais rápido que o navegador. Os sites de um servidor que
    continua recusando tudo não são tentados (ver Vagas) e não entram no resultado."""
    if not sites:
        return []
    servidor = servidores(sites) if servidor is None else servidor
    fila = espalha(sites, servidor, fios)
    vagas = Vagas(servidor, 1)
    out: list[SC.Result] = []

    def um(site: str) -> SC.Result:
        if not vagas.entra(site):
            return SC.Result(site=SC.normalize(site), status=ADIADO, alvo=alvo)
        r = None
        try:
            r = SC.scan_site(site, alvo, so_lojas, nicho, SC.TIMEOUT, None, produto, produto_quando)
        except Exception as e:  # nunca para por causa de um site
            r = SC.Result(site=SC.normalize(site), status=f"erro: {type(e).__name__}", alvo=alvo)
        finally:
            vagas.sai(site, r)
        return r

    ex = concurrent.futures.ThreadPoolExecutor(fios, thread_name_prefix="robo")
    try:
        futs = [ex.submit(um, s) for s in fila]
        for i, fut in enumerate(concurrent.futures.as_completed(futs), 1):
            r = fut.result()
            if r.status == ADIADO:
                continue
            if r.status == "ok" and not r.observacao:
                r.observacao = "lido pelo robô numa nova tentativa, mais devagar"
            out.append(r)
            if ao_resultado:
                ao_resultado(i, len(fila), r)
    finally:
        ex.shutdown(wait=False, cancel_futures=True)
    return out


def recuperar(sites: list[str], saida: str, alvo: str = "todos", nicho: NichoMatcher | None = None,
              produto: Produto | None = None, produto_quando: str = "alvo", so_lojas: bool = True,
              abas: int = ABAS_SOZINHO, canal: str | None = None, executavel: str | None = None,
              ao_resultado=None, aviso=None) -> list[SC.Result]:
    """Os sites que recusaram o robô, sem você precisar fazer nada:
      1) o robô tenta de novo, devagar (lê os que só recusaram naquela hora);
      2) os que continuam recusando abrem no navegador, que trabalha sozinho (não pede clique).
    Grava em `saida`.json aos poucos. Devolve os resultados; os sites cuja verificação "não sou robô" não passou
    sozinha ficam com status bloqueado_antibot (ver sites_para_clique)."""
    falar = aviso or (lambda m: print(m, file=sys.stderr, flush=True))
    if not sites:
        return []
    grav = Gravador(saida)

    def recebe(i, n, r, etapa):
        grav.add(r)
        if ao_resultado:
            ao_resultado(i, n, r, etapa)

    try:
        if len(sites) > 300:
            falar(f"  Separando os {len(sites)} sites por servidor (para não abrir muitos do mesmo de uma vez)…")
        servidor = servidores(sites)
        falar(f"\n  1) O robô tenta de novo, devagar, os {len(sites)} sites…")
        lidos = tentar_de_novo(sites, alvo, nicho, produto, produto_quando, so_lojas,
                               ao_resultado=lambda i, n, r: recebe(i, n, r, "robô"), servidor=servidor)
        resolvidos = {r.site for r in lidos if not r.status.startswith(SC.PARA_O_NAVEGADOR)}
        falta = [s for s in sites if SC.normalize(s) not in resolvidos]
        falar(f"\n  Robô: {sum(r.status == 'ok' for r in lidos)} lidos agora. Abrindo os outros {len(falta)} no "
              "navegador…")
        if falta and instalar():
            reler(falta, alvo, nicho, produto, produto_quando, visivel=True, espera_humano=0, so_lojas=so_lojas,
                  ao_resultado=lambda i, n, r: recebe(i, n, r, "navegador"), aviso=aviso, canal=canal,
                  executavel=executavel, abas=abas, servidor=servidor)
        elif falta:
            falar("  Não consegui instalar o componente do navegador (Playwright): esses ficam para depois.")
    finally:
        res = grav.fim()
    return res


def sites_para_clique(linhas) -> list[str]:
    """Sites que o navegador abriu e cuja verificação "não sou robô" não passou sozinha (ou ninguém clicou):
    numa rodada com você clicando, eles abrem. `linhas`: resultados (Result) ou linhas de um .json/planilha."""
    out = []
    for r in linhas:
        get = r.get if isinstance(r, dict) else (lambda k, _r=r: getattr(_r, k, ""))
        obs = str(get("observacao") or "")
        if str(get("status") or "").startswith("bloqueado_antibot") and obs.startswith("aberto no navegador") \
                and ("pediu verificação" in obs or PEDIU_CLIQUE in obs):
            out.append(str(get("site")))
    return list(dict.fromkeys(out))


def _linhas(caminho: str) -> list[dict]:
    """Linhas de um .json do scraper ou de uma planilha .xlsx (só a aba Verificar manualmente, se houver)."""
    p = Path(caminho)
    if p.suffix.lower() == ".json":
        return json.loads(p.read_text(encoding="utf-8"))
    from openpyxl import load_workbook

    wb = load_workbook(p, read_only=True)
    abas = ["Verificar manualmente"] if "Verificar manualmente" in wb.sheetnames else wb.sheetnames
    rows = []
    for aba in abas:
        it = wb[aba].iter_rows(values_only=True)
        cab = [str(c or "") for c in next(it, [])]
        rows += [dict(zip(cab, linha)) for linha in it]
    return rows


def sites_bloqueados(caminho: str) -> list[str]:
    """Sites que recusaram o robô numa varredura anterior (.json do scraper, planilha .xlsx ou lista .txt)."""
    p = Path(caminho)
    if p.suffix.lower() == ".txt":
        return SC.read_sites([str(p)])
    rows = _linhas(caminho)
    vistos, out = set(), []
    for r in rows:
        st = str(r.get("status") or "")
        site = str(r.get("site") or "")
        if site.startswith("http") and st.startswith(BLOQUEIOS) and site not in vistos:
            vistos.add(site)
            out.append(site)
    return out


def pendentes(fontes: list, pasta: Path | None = None) -> dict:
    """Para cada varredura (.json ou planilha), os sites que recusaram o robô e continuam sem leitura:
    fonte → (para ler sozinho, para clicar). Sai o que já foi lido depois (pelo navegador ou por outra varredura
    dos últimos 180 dias, em `pasta`, padrão resultados/). Para clicar: o navegador já abriu o site e a
    verificação "não sou robô" não passou sozinha (lido sozinho de novo daria o mesmo)."""
    from . import discover as D

    por_fonte = {}
    for f in fontes:
        try:
            por_fonte[f] = sites_bloqueados(str(f))
        except Exception:  # arquivo aberto/corrompido: ignora
            continue
    hosts = {D.host(s) for sites in por_fonte.values() for s in sites}
    melhor = D.classificados(hosts, pasta) if hosts else {}
    out = {}
    for f, sites in por_fonte.items():
        ler, clicar = [], []
        for s in sites:
            r = melhor.get(D.host(s))
            if r is not None and D._classificou(r):
                continue
            (clicar if r is not None and sites_para_clique([r]) else ler).append(s)
        if ler or clicar:
            out[f] = (ler, clicar)
    return out


# ---------------------------------------------------------------------- tela de pagamento (você navega)

CONFERIDA = "tela de pagamento conferida"  # na observação: a loja já foi conferida (não é oferecida de novo)

# Opções de pagamento visíveis na página (e em cada quadro): textos curtos com um meio de pagamento, fora do
# cabeçalho, do menu e do rodapé (o rodapé repete os selos da loja inteira), e o alt/title das imagens das
# opções (o logo do gateway no lugar do nome). Só textos: nada do que você digitou nos campos.
_OPCOES_JS = r"""() => {
  const MEIO = /\b(pix|boletos?|cart(?:ão|ao|ões|oes)|cr[eé]dito|d[eé]bito|carteira|pay ?pal|pic ?pay|saldo|transfer[eê]ncia|dep[oó]sito|parcelad[oa]s?)\b/i;
  const FORA = 'footer, header, nav, aside, [class*="footer" i], [id*="footer" i], [class*="rodape" i], [id*="rodape" i]';
  const corpo = (document.body && document.body.innerText) || '';
  if (!MEIO.test(corpo)) return [];
  const out = [], visto = new Set();
  const poe = (t) => {
    t = (t || '').replace(/\s+/g, ' ').trim();
    if (t && t.length <= 100 && !visto.has(t)) { visto.add(t); out.push(t); }
  };
  const aparece = (el) => { const r = el.getBoundingClientRect(); return r.width > 0 && r.height > 0; };
  const sel = 'label, li, button, a, span, div, p, h2, h3, h4, h5, strong, b, td, dt, dd, ' +
              '[role="radio"], [role="tab"], [role="button"]';
  for (const el of document.querySelectorAll(sel)) {
    if (out.length >= 80) break;
    const tc = el.textContent || '';
    if (tc.length > 400 || !MEIO.test(tc)) continue;
    const t = el.innerText || '';
    if (t.length > 140 || t.split('\n').length > 4 || !MEIO.test(t) || el.closest(FORA) || !aparece(el)) continue;
    poe(t);
  }
  const opcao = 'label, li, button, [role="radio"], [class*="payment" i], [class*="pagamento" i], ' +
                '[id*="payment" i], [id*="pagamento" i]';
  for (const el of document.querySelectorAll('img[alt], img[title], [aria-label]')) {
    if (out.length >= 120) break;
    if (el.closest(FORA) || !el.closest(opcao) || !aparece(el)) continue;
    poe(el.getAttribute('alt') || el.getAttribute('aria-label') || el.getAttribute('title'));
  }
  return out;
}"""
_URL_CHECKOUT = re.compile(r"checkout|pagamento|payment|finaliz|fechar|pedido|order|onepage|one-page|etapa|step|"
                           r"confirm", re.I)
_URL_CARRINHO = re.compile(r"(?:^|[/#])(?:carrinho|cart|sacola|basket|bag)(?:[/?#.=_-]|$)", re.I)
_URL_PAGAR = re.compile(r"pagamento|payment|pagar|billing", re.I)
_URL_CONTA = re.compile(r"minha-?conta|my-?account|meus-?pedidos|/account|rastre", re.I)
# páginas que só contam como a loja recebe (não são a tela de pagamento de uma compra)
_URL_INFO = re.compile(r"formas?[-_]de[-_]pagamento|pol[ií]tica|institucional|/paginas?/|/pages?/|ajuda|faq|"
                       r"d[uú]vidas|como-comprar|termos|/blog", re.I)
_URL_COMPRA = re.compile(r"checkout|finaliz|onepage|one-page", re.I)
_TIPOS = [("pix", r"\bpix\b"), ("boleto", r"boleto"), ("débito", r"d[eé]bito"),
          ("cartão", r"cart(?:[aã]o|[oõ]es)|cr[eé]dito"), ("carteira", r"carteira|wallet|saldo"),
          ("transferência", r"transfer[eê]ncia|dep[oó]sito")]
_CARTEIRA = re.compile(r"carteira|wallet|saldo|\bconta\b", re.I)
# formulário ou botão do gateway num quadro (iframe) da tela: o endereço do quadro diz de quem é
QUADRO_GW = {"Mercado Pago": r"mercadopago\.|mercadolibre\.|mercadolivre\.", "PayPal": r"paypal\.com",
             "PagSeguro/PagBank": r"pagseguro\.|pagbank\.", "Stripe": r"stripe\.com", "Adyen": r"adyen\.com",
             "Pagar.me": r"pagar\.me", "Iugu": r"iugu\.com", "Getnet": r"getnet\.com\.br",
             "Cielo": r"cielo\.com\.br", "Rede": r"userede\.com\.br", "Vindi/Yapay": r"vindi\.com\.br|yapay\.com\.br",
             "EBANX": r"ebanx\.com", "Appmax": r"appmax\.com\.br", "Asaas": r"asaas\.com", "PicPay": r"picpay\.com"}


def _limpa(t: str) -> str:
    """Texto de uma opção sem preço e sem números longos (final do cartão salvo, código do pedido)."""
    t = re.sub(r"R\$\s*[\d.,]+", " ", t)
    t = re.sub(r"\d{3,}", "…", t)
    return re.sub(r"\s+", " ", t).strip(" -–|:•")


def _tipos(t: str) -> set[str]:
    return {tipo for tipo, rx in _TIPOS if re.search(rx, t, re.I)}


def ler_tela(url: str, rotulos: list[str], quadros=()) -> dict | None:
    """A tela de pagamento de uma loja, pelos textos das opções (e os quadros com formulário de gateway).
    None = não é a tela de pagamento (outra página, o carrinho, menos de dois meios de pagamento). Devolve:
      gateways: gateway → meios que as opções dele dizem ([] = não diz o meio);
      rotulos: gateway → textos das opções dele;  todos: os textos das opções (um meio cada);
      tipos: meios vistos;  nomeados: gateways com o nome numa opção;
      completa: toda opção de um meio só diz o seu gateway (aí quem não está na tela pode ser rebaixado)."""
    u = urlparse(url)
    onde = f"{u.path}?{u.query}#{u.fragment}"
    if not _URL_CHECKOUT.search(onde) or _URL_CONTA.search(onde) or \
            (_URL_INFO.search(onde) and not _URL_COMPRA.search(onde)) or \
            ((_URL_CARRINHO.search(u.path) or _URL_CARRINHO.search(u.fragment)) and not _URL_PAGAR.search(onde)):
        return None
    tipos: set[str] = set()
    gws: dict[str, list[str]] = {}
    por_gw: dict[str, list[str]] = {}
    todos: list[str] = []
    completa = True
    for t in dict.fromkeys(c for c in (_limpa(x) for x in rotulos) if c):
        seus = _tipos(t)
        pares = M.frases(t)
        nomes = list(dict.fromkeys([gw for _, gw in pares] + M.nomes_no_texto(t)))
        if not seus and any(gw in M.CARTEIRAS for gw in nomes):
            seus = {"carteira"}  # a opção "PayPal" sozinha: pagar com a conta (carteira) dele
        tipos |= seus
        if not seus and not nomes:
            continue
        for meio, gw in pares:
            gws.setdefault(gw, []).append(meio)
        for gw in nomes:
            if not any(g == gw for _, g in pares):  # o nome sem "via": o meio é o da própria opção
                if _CARTEIRA.search(t) or (gw in M.CARTEIRAS and not seus - {"carteira"}):
                    meio = "outros_meios"
                else:
                    meio = M.meio_do_texto(t) if len(seus) == 1 else None
                gws.setdefault(gw, []).extend([meio] if meio else [])
            por_gw.setdefault(gw, []).append(t)
        if len(seus) <= 1:  # uma opção (o bloco com várias opções juntas não conta para "completa")
            todos.append(t)
            if seus and not nomes:
                completa = False  # opção que não diz quem cobra (ex.: só "Pix")
    nomeados = sorted(gws)
    for q in quadros:
        host = urlparse(q).netloc.lower()
        for gw, rx in QUADRO_GW.items():
            if re.search(rx, host):
                gws.setdefault(gw, [])
                por_gw.setdefault(gw, []).append(f"formulário do {gw} na tela")
    if len(tipos) < 2 and not (tipos and gws):
        return None
    return {"gateways": {gw: list(dict.fromkeys(m)) for gw, m in gws.items()},
            "rotulos": {gw: list(dict.fromkeys(v)) for gw, v in por_gw.items()}, "todos": todos[:8],
            "tipos": [t for t, _ in _TIPOS if t in tipos], "nomeados": nomeados, "completa": completa and bool(gws)}


def resumo_tela(tela: dict) -> str:
    """'Mercado Pago (cartão e carteira); PayPal (cartão)'."""
    partes = []
    for gw, meios in tela["gateways"].items():
        ms = [m for m in dict.fromkeys(meios) if m]
        partes.append(f"{gw} ({M.formas(ms)})" if ms else gw)
    return "; ".join(partes)


_CONTATOS = {"emails", "telefones", "whatsapp", "instagram"}


def sem_meus_dados(r: SC.Result, dados: dict) -> None:
    """Tira da leitura feita com o seu login os SEUS dados (ex.: o seu e-mail no topo da página logada não é o
    e-mail da loja). dados = meus_dados.ler()."""
    if not dados:
        return
    for f in fields(r):
        v = getattr(r, f.name)
        if f.name.startswith("_") or not isinstance(v, str) or not v:
            continue
        novo = MD.esconder(v, dados)
        if f.name in _CONTATOS and novo != v:
            novo = "; ".join(p for p in novo.split("; ") if "…" not in p)
        setattr(r, f.name, novo)
    r._evidencias = {gw: MD.esconder(e, dados) for gw, e in r._evidencias.items()}


def _instrucoes(primeira: bool, minutos: int) -> str:
    if not primeira:
        return ("\a  >> Sua vez: ponha um produto no carrinho e siga até a forma de pagamento, sem finalizar "
                "(Enter aqui = pular a loja).")
    return ("\a  >> Agora é com você, na janela do navegador:\n"
            "     1) ponha qualquer produto no carrinho e siga até a tela da FORMA DE PAGAMENTO (não finalize);\n"
            "     2) se a loja pedir login ou cadastro, faça ali mesmo. Na janela \"Meus dados\", clique num dado\n"
            "        para copiar e cole no campo da loja com Ctrl+V;\n"
            "     3) quando a tela de pagamento aparecer, eu leio sozinho e abro a próxima loja.\n"
            "     A outra aba do navegador é o programa lendo as lojas: deixe aberta e use a da frente.\n"
            f"     Enter aqui = pular esta loja. Espero até {minutos} min por loja. O produto fica no carrinho\n"
            "     da loja (não é pedido; tire depois, se quiser).")


def _le_loja(aba: "Aba", site: str, alvo: str, nicho, produto, produto_quando: str) -> SC.Result:
    """A leitura normal da loja (início, página de pagamento, um produto) numa aba do navegador."""
    f = NavegadorFetcher(aba)
    try:
        return SC._scan_site(f, site, alvo, False, nicho, produto, produto_quando)
    except SemNavegador:
        raise
    except Exception as e:  # nunca para por causa de uma loja
        return SC.Result(site=SC.normalize(site), status=f"erro: {type(e).__name__}", alvo=alvo)
    finally:
        f.close()


def conferir_pagamento(sites: list[str], alvo: str = "todos", nicho: NichoMatcher | None = None,
                       produto: Produto | None = None, produto_quando: str = "alvo", canal: str | None = None,
                       executavel: str | None = None, aviso=None, ao_resultado=None,
                       minutos: int = PAGAMENTO_MIN) -> list[SC.Result]:
    """Confere cada loja na TELA DE PAGAMENTO, com você navegando, uma loja por vez:
      1) a loja abre na sua aba; ao mesmo tempo, uma aba do programa (atrás) lê a loja sozinha e já vai lendo a
         próxima, então você não espera a leitura;
      2) você põe qualquer produto no carrinho e vai até a tela de pagamento, sem finalizar a compra; se a loja
         pedir cadastro, você faz (a janela "Meus dados" copia seus dados para colar);
      3) o programa lê as opções da tela sozinho, anota quem cobra cada meio ("confirmado") e abre a próxima.
    Não clica em nada da loja e não preenche nada: só lê o que aparece na janela. Lojas puladas não entram no
    resultado (ficam como estavam)."""
    falar = aviso or (lambda m: print(m, file=sys.stderr, flush=True))
    nav = Navegador(visivel=True, espera_humano=180, canal=canal, executavel=executavel, aviso=falar, logar=True)
    nav.fechar_popups = False  # o checkout pode abrir numa aba nova: quem navega é você
    antes = SC.MAX_EXTRA_PAGES
    SC.MAX_EXTRA_PAGES = 1  # início + 1 página de pagamento + 1 de produto
    leitor = concurrent.futures.ThreadPoolExecutor(max_workers=1, thread_name_prefix="leitura")
    out: list[SC.Result] = []
    try:
        programa = [nav.nova_aba()]  # a aba em que o programa lê as lojas sozinho (abre primeiro: fica atrás)
        programa[0].sozinha = True
        nav.do_programa.add(programa[0].page)
        sua = [nav.nova_aba()]  # a sua aba (a da frente)

        def le(site: str) -> SC.Result:  # no fio da leitura
            if programa[0].fechada():  # a aba do programa foi fechada: abre outra, atrás da sua
                if nav.fechado:
                    raise SemNavegador("o navegador foi fechado")
                nova = nav.nova_aba()
                nova.sozinha = True
                nav.do_programa.add(nova.page)
                programa[0] = nova
                try:
                    nav._rodar(sua[0].page.bring_to_front(), 10)
                except Exception:
                    pass
            return _le_loja(programa[0], site, alvo, nicho, produto, produto_quando)

        futuros: dict[int, concurrent.futures.Future] = {}

        def agenda(j: int):
            if j < len(sites) and j not in futuros:
                futuros[j] = leitor.submit(le, sites[j])

        for i, site in enumerate(sites):
            if nav.fechado:
                break
            if sua[0].fechada():
                sua[0] = nav.nova_aba()
            aba = sua[0]
            aba.so_esta()
            agenda(i)
            agenda(i + 1)  # a próxima loja já vai sendo lida enquanto você confere esta
            falar(f"\n  Loja {i + 1}/{len(sites)}: {site}")
            try:
                nav._rodar(aba._ir(SC.normalize(site), 35), 90)
            except SemNavegador:
                break
            except Exception as e:
                if nav.fechado:
                    break
                falar(f"     A loja não abriu ({str(e)[:80]}): pulei.")
                continue
            falar(_instrucoes(i == 0, minutos))
            try:
                tela, motivo = nav._rodar(aba._vigia_pagamento(minutos), None)
            except SemNavegador:
                break
            if motivo == "janela" or nav.fechado:
                break
            if not tela:
                falar("     " + ("Pulada" if motivo == "enter" else f"Passaram {minutos} min") +
                      ": a loja fica como estava.")
                continue
            try:
                fut = futuros.pop(i)
                try:
                    r = fut.result(timeout=1)
                except concurrent.futures.TimeoutError:
                    falar("     Terminando de ler a loja…")
                    r = fut.result()
                if r.status != "ok":  # a aba do programa não passou (verificação, login): lê na sua aba
                    falar("     Lendo a loja na sua aba…")
                    r = _le_loja(aba, site, alvo, nicho, produto, produto_quando)
            except SemNavegador:
                break
            if nav.fechado:
                break
            if r.status != "ok":
                falar(f"     Não consegui ler a loja agora ({r.status}): fica como estava.")
                continue
            if SC.aplica_tela(r, tela, alvo):
                r.observacao = f"{CONFERIDA} no navegador, com você: {resumo_tela(tela)}"
                falar(f"\a     Tela de pagamento lida: {resumo_tela(tela)}.")
            else:
                r.observacao = (f"{CONFERIDA} no navegador, com você: as opções ({', '.join(tela['tipos'])}) "
                                "não dizem o gateway")
                falar("     A tela de pagamento não diz o nome do gateway: a loja fica como estava (anotado).")
            sem_meus_dados(r, nav.meus)
            out.append(r)
            if ao_resultado:
                ao_resultado(i + 1, len(sites), r)
    finally:
        SC.MAX_EXTRA_PAGES = antes
        nav.fechar()  # primeiro: a leitura que estiver no meio termina na hora
        leitor.shutdown(wait=False, cancel_futures=True)
    return out


def sites_para_pagamento(caminho: str) -> list[str]:
    """Lojas só com selo para conferir na tela de pagamento; as já conferidas antes ficam de fora."""
    return sites_para_login(caminho, pular_logadas=False, pular_conferidas=True)


def lojas_com_selo(rows, pular_logadas: bool = True, pular_conferidas: bool = False) -> list[str]:
    """Das linhas de uma varredura: lojas lidas que só mostram selo (um gateway aparece, mas nenhum confirmado).
    As lidas agora vêm antes das que vieram de uma varredura anterior. pular_logadas: sem as que já foram lidas
    depois do seu login e continuam só com selo; pular_conferidas: sem as já conferidas na tela de pagamento."""
    vistos, out, de_antes = set(), [], []
    for r in rows:
        site = str(r.get("site") or "")
        gw = str(r.get("gateways") or "")
        if site.startswith("http") and str(r.get("status") or "") == "ok" and site not in vistos \
                and "(selo)" in gw and "(confirmado)" not in gw:
            vistos.add(site)
            obs = str(r.get("observacao") or "")
            if (pular_logadas and "depois do seu login" in obs) or (pular_conferidas and CONFERIDA in obs):
                continue
            (de_antes if "(varredura anterior)" in obs else out).append(site)
    return out + de_antes


def sites_para_login(caminho: str, pular_logadas: bool = True, pular_conferidas: bool = False) -> list[str]:
    """Lojas lidas que só mostram selo (um gateway aparece, mas nenhum confirmado): dá para confirmar logando.
    De um .json do scraper ou planilha .xlsx; num .txt, as linhas (você escolhe as lojas).
    As lidas agora vêm antes das que vieram de uma varredura anterior. pular_logadas: tira as que já foram lidas
    depois do seu login (numa varredura anterior) e continuam só com selo: abrir de novo daria o mesmo."""
    p = Path(caminho)
    if p.suffix.lower() == ".txt":
        return SC.read_sites([str(p)])
    if p.suffix.lower() == ".json":
        rows = json.loads(p.read_text(encoding="utf-8"))
    else:
        from openpyxl import load_workbook

        wb = load_workbook(p, read_only=True)
        rows = []
        for aba in wb.sheetnames:
            it = wb[aba].iter_rows(values_only=True)
            cab = [str(c or "") for c in next(it, [])]
            rows += [dict(zip(cab, linha)) for linha in it]
    return lojas_com_selo(rows, pular_logadas, pular_conferidas)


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
    ap.add_argument("--sozinho", action="store_true",
                    help="sem pedir clique: o robô tenta de novo, devagar, e o navegador lê o resto sozinho "
                         f"({ABAS_SOZINHO} abas)")
    ap.add_argument("--clique", action="store_true",
                    help="só os sites cuja verificação \"não sou robô\" não passou sozinha no navegador: você clica")
    ap.add_argument("--logar", action="store_true",
                    help="relê as lojas que só mostram selo e pausa para VOCÊ entrar na janela (confirma o gateway "
                         "logado, com os seus dados; o perfil guarda o login)")
    ap.add_argument("--pagamento", action="store_true",
                    help="lojas que só mostram selo, uma por vez: VOCÊ vai até a tela de pagamento (com o seu login "
                         "ou cadastro) e o programa lê as opções dela; abre a janela Meus dados para copiar e colar")
    ap.add_argument("--espera", type=int, default=90, help="segundos esperando você clicar na verificação/login")
    ap.add_argument("--limite", type=int, help="no máximo N sites")
    ap.add_argument("--abas", type=int, help=f"sites abertos ao mesmo tempo (padrão {ABAS}; --sozinho: {ABAS_SOZINHO})")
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
    if a.pagamento:
        sites = sites_para_pagamento(a.entrada)
    elif a.logar:
        sites = sites_para_login(a.entrada)
    elif a.clique:
        sites = sites_para_clique(_linhas(a.entrada))
    else:
        sites = sites_bloqueados(a.entrada)
    if a.limite:
        sites = sites[: a.limite]
    if not sites:
        print("Nenhuma loja com selo para confirmar." if a.logar or a.pagamento else
              "Nenhum site bloqueado nessa entrada.", file=sys.stderr)
        return []
    if not instalar():
        raise SystemExit("Não consegui instalar o Playwright (pip install playwright).")
    produto = Produto(a.produto) if a.produto else None
    nicho = NichoMatcher.from_arg(a.nicho) if a.nicho else None
    print(f"Abrindo {len(sites)} sites no navegador…", file=sys.stderr)
    grav = None if a.sozinho else Gravador(a.saida)  # --sozinho: recuperar grava

    def mostra(i, n, r, etapa="navegador"):
        if grav is not None:
            grav.add(r)  # fechar a janela (do navegador ou do programa) não perde o que já foi lido
        marca = ""
        if r.usa_alvo != "nao":
            marca = f">> {a.alvo.upper()} {SC.ACHOU.get(r.usa_alvo, 'provável')} "
        if r.vende_produto in ("sim", "provavel"):
            marca += f"[vende {produto.nome}] "
        extra = f" | {r.gateways}" if r.gateways else ""
        print(f"  [{etapa} {i}/{n}] {marca}{r.status:<18} {r.site}{extra}", file=sys.stderr, flush=True)

    if a.pagamento:
        janela = MD.abrir_janela()
        try:
            conferir_pagamento(sites, a.alvo, nicho, produto, quando, canal=a.canal, executavel=a.executavel,
                               ao_resultado=lambda i, n, r: mostra(i, n, r, "pagamento"))
        finally:
            MD.fechar_janela(janela)
            res = grav.fim()
    elif a.sozinho:
        res = recuperar(sites, a.saida, a.alvo, nicho, produto, quando, abas=a.abas or ABAS_SOZINHO, canal=a.canal,
                        executavel=a.executavel, ao_resultado=mostra)
    else:
        try:
            reler(sites, a.alvo, nicho, produto, quando, visivel=not a.oculto, espera_humano=a.espera,
                  ao_resultado=mostra, canal=a.canal, executavel=a.executavel, abas=a.abas or ABAS, logar=a.logar)
        finally:
            res = grav.fim()
    SC.write_outputs(res, a.saida, tuple(x for x in a.formatos.split(",") if x))
    ok = sum(r.status == "ok" for r in res)
    print(f"\nLidos pelo navegador: {ok} de {len(res)}. Arquivos: {a.saida}.*", file=sys.stderr)
    return res


if __name__ == "__main__":
    main()
