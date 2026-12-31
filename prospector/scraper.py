"""Scraper de prospecção: detecta adquirente/gateway (Rede, Cielo, Getnet, Stone, Pagar.me, Mercado Pago…) e
para qual meio de pagamento (Pix, cartão, parcelado, boleto…), plataforma, nicho e contatos de lojas virtuais.

Uso:
    python -m prospector.scraper sites.txt -o resultados/prospeccao          (todos os gateways)
    python -m prospector.scraper sites.txt --nicho suplementos --so-lojas
    python -m prospector.scraper sites.txt --alvo Cielo --so-lojas          (destaca um gateway)
    python -m prospector.scraper https://loja1.com.br https://loja2.com.br

Regras de boa conduta embutidas:
  - respeita robots.txt;
  - no máximo 5 páginas por site (início + até 3 de pagamento/institucional + 1 produto);
  - lê só o que o próprio site já usa: em lojas WordPress, /wp-json/ e o carrinho vazio; na Tray, a tabela
    "Formas de pagamento" que a página do produto indica;
  - não cria conta, não preenche dados e não entra no checkout: lê só o que a loja mostra a qualquer visitante;
  - pausa entre requisições ao mesmo site;
  - NÃO contorna proteções anti-bot (Cloudflare/Turnstile etc.): o site é só marcado como "bloqueado_antibot".
"""
from __future__ import annotations

import argparse
import csv
import ctypes
import json
import os
import re
import shutil
import signal
import sys
import threading
import time
import urllib.robotparser
from collections import Counter, deque
from concurrent.futures import ProcessPoolExecutor, as_completed
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import urljoin, urlparse

import requests
from bs4 import BeautifulSoup

from . import ao_fechar as AF
from . import compilar as C
from . import discover as D
from . import meios as M
from . import nichos as N
from . import produto as P
from . import signatures as S
from .nichos import NichoMatcher
from .produto import Produto

UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/131.0 Safari/537.36"
)
ROBOTS_UA = "*"
TIMEOUT = 12
MAX_EXTRA_PAGES = 3
DELAY_SAME_SITE = 1.0
MAX_BYTES = 6_000_000  # algumas lojas Nuvemshop têm 3 MB de script antes do <body>

PAY_CONTEXT_STRICT = re.compile(
    r"pagamento|payment|bandeira|band-|flags?\b|flag-|selos?\b|selo-|cart[aã]o|checkout|gateway|"
    r"parcelamento|meios?-de-pag|formas?[-_ ]de[-_ ]pag|forma[-_]pag|seguran[cç]a",
    re.I,
)
PAY_CONTEXT = re.compile(PAY_CONTEXT_STRICT.pattern + r"|footer|rodape|rodapé", re.I)
ECOMMERCE_HINTS = re.compile(
    r"add[-_]?to[-_]?cart|adicionar ao carrinho|comprar agora|/carrinho|/checkout|minicart|mini-cart|"
    r"product-item|produto-item|vitrine|showcase|\"@type\"\s*:\s*\"product\"|og:type\" content=\"product",
    re.I,
)
PRODUCT_URL_CERTA = re.compile(r"/produtos?/[^/?#]+|/products?/[^/?#]+|/p/[^/]+|/[a-z0-9-]+/p/?$", re.I)
PRODUCT_URL = re.compile(r"-p\d+(?:\.html)?$|/\d+-[a-z0-9-]+\.html$|/[a-z0-9-]+-\d{3,}/?$", re.I)
ANO_NO_FIM = re.compile(r"-(?:19|20)\d\d/?$")  # /colecao-verao-2026/ não é produto
TEXT_PAY_WINDOW = re.compile(r"pagamento|parcelamento|maquininha|credenciad|portal|cart[aã]o|cart[õo]es|adquirente|processad|cr[eé]dito|d[eé]bito", re.I)


@dataclass
class Result:
    site: str
    url_final: str = ""
    status: str = ""
    observacao: str = ""  # ex.: "lido pelo navegador", "2ª tentativa"
    titulo: str = ""
    descricao: str = ""
    nicho: str = ""  # termos do nicho encontrados (vazio = sem filtro / não bateu)
    vende_produto: str = ""  # busca por produto: sim / provavel / nao / nao_verificado (vazio = não conferido)
    produtos_achados: str = ""  # exemplos com link, ou por que não achou
    loja_virtual: str = ""
    alvo: str = ""  # gateway procurado (ex.: Rede)
    usa_alvo: str = "nao"  # sim (confirmado) / instalado / selo / provavel / nao
    evidencia_alvo: str = ""
    gateways: str = ""
    # qual gateway faz cada meio de pagamento (ver prospector/meios.py)
    pix: str = ""
    cartao_credito: str = ""
    cartao_parcelado: str = ""
    cartao_debito: str = ""
    boleto: str = ""
    parcelado_sem_cartao: str = ""
    outros_meios: str = ""
    plataforma: str = ""
    emails: str = ""
    telefones: str = ""
    whatsapp: str = ""
    instagram: str = ""
    cnpj: str = ""
    paginas_lidas: int = 0
    _gw: dict = field(default_factory=dict, repr=False)
    _wc: list | None = field(default=None, repr=False)  # formas de pagamento ativas no checkout WooCommerce
    _nuvem: dict = field(default_factory=dict, repr=False)  # Nuvemshop: gateway -> meios (janela de parcelas)
    _tray: dict | None = field(default=None, repr=False)  # Tray: gateway -> meios (tabela do produto); None = não lida
    _meios: dict = field(default_factory=dict, repr=False)  # meio -> {gateway: nível}
    _parcelas: dict = field(default_factory=dict, repr=False)  # gateway -> (máx. parcelas, máx. sem juros)
    _parc_txt: tuple = (0, 0)  # parcelas anunciadas no texto do site
    _txt_meios: list = field(default_factory=list, repr=False)  # (meio, gateway) ditos em frases
    _completo: bool = False  # achou a lista oficial de meios (checkout WooCommerce / janela da Nuvemshop)
    _tela: dict = field(default_factory=dict, repr=False)  # tela de pagamento vista com você: gateway -> meios
    _cartao_direto: bool = False  # Tray: bandeiras sem gateway no nome = adquirente própria
    _prod_links: list = field(default_factory=list, repr=False)  # (nome, url) de links com o produto
    _prod_txt: int = 0  # vezes que o produto aparece no texto das páginas lidas
    _wc_store: bool = False  # WooCommerce com a API pública da loja (/wp-json/wc/store)
    _busca_form: tuple | None = None  # caixa de busca da loja: (endereço, campo, outros campos); () = não tem
    # Guardados no .json para uma varredura futura usar esta leitura sem ler o site de novo (ver reaproveitar)
    _lido_em: str = ""  # data da leitura (AAAA-MM-DD)
    _leitura: str = ""  # "completa" (leu as páginas extras) ou "inicial" (só a página inicial: fora do nicho, não é loja)
    _nichos: dict = field(default_factory=dict, repr=False)  # nichos pré-definidos em que a loja entra → termos
    _nichos_v: str = ""  # versão da lista de nichos usada em _nichos
    _evidencias: dict = field(default_factory=dict, repr=False)  # gateway → evidência (como em evidencia_alvo)
    # produtos conferidos nesta loja (nesta leitura e nas anteriores): busca → [vende_produto, achados, data]
    _produtos: dict = field(default_factory=dict, repr=False)
    _reaproveitado: bool = False  # veio de uma varredura anterior: não foi lido agora
    _conferir: tuple = ()  # o que falta conferir na página inicial ("nicho", "produto"); o resto vale como está
    _conferido: bool = False  # a página inicial foi lida agora para conferir o que faltava


def normalize(site: str) -> str:
    site = site.strip()
    if not site:
        return ""
    if not re.match(r"^https?://", site):
        site = "https://" + site
    p = urlparse(site)
    return f"{p.scheme}://{re.sub(r':(?:443|80)$', '', p.netloc.lower())}/"


class Fetcher:
    def __init__(self, timeout: int = TIMEOUT, proxy: str | None = None):
        self.timeout = timeout
        self.s = requests.Session()
        if proxy:  # proxy próprio do usuário (http://usuario:senha@host:porta ou socks5://…)
            self.s.proxies.update({"http": proxy, "https": proxy})
        self.s.headers.update({"User-Agent": UA, "Accept-Language": "pt-BR,pt;q=0.9"})
        self.robots: dict[str, urllib.robotparser.RobotFileParser | None] = {}

    def allowed(self, url: str) -> bool:
        p = urlparse(url)
        base = f"{p.scheme}://{p.netloc}"
        if base not in self.robots:
            rp = urllib.robotparser.RobotFileParser()
            try:
                r = self._raw_get(base + "/robots.txt", max_bytes=500_000)
                if r.status_code == 200 and "html" not in r.headers.get("content-type", ""):
                    rp.parse(r.text.splitlines())
                    self.robots[base] = rp
                else:
                    self.robots[base] = None  # sem robots.txt = permitido
            except requests.RequestException as e:
                # servidor fora do ar, que não aceita conexão, não responde a tempo ou tem certificado inválido:
                # a página também não abriria; a falha vale para o site (não espera o mesmo tempo de novo)
                sem_conexao = isinstance(e, (requests.exceptions.SSLError, requests.exceptions.Timeout))
                self.robots[base] = e if sem_conexao or status_do_erro(e) == "fora_do_ar" else None
        rp = self.robots[base]
        if isinstance(rp, Exception):
            raise rp
        return True if rp is None else rp.can_fetch(ROBOTS_UA, url)

    def _raw_get(self, url: str, max_bytes: int = MAX_BYTES) -> requests.Response:
        """GET com limite de tamanho e de tempo total (2x timeout)."""
        deadline = time.monotonic() + 2 * self.timeout
        r = self.s.get(url, timeout=(min(self.timeout, 10), self.timeout), allow_redirects=True, stream=True)
        buf = bytearray()
        try:
            for chunk in r.iter_content(65536):
                buf += chunk
                if len(buf) >= max_bytes or time.monotonic() > deadline:
                    break
        finally:
            r.close()
        r._content = bytes(buf)
        r._content_consumed = True
        return r

    def get(self, url: str, max_bytes: int = MAX_BYTES) -> requests.Response:
        if not self.allowed(url):
            raise PermissionError("robots.txt")
        return self._raw_get(url, max_bytes)

    def get_pagina(self, url: str, max_bytes: int = MAX_BYTES) -> requests.Response:
        """Página para ler (início, pagamento, produto). No modo navegador é aberta no Edge/Chrome."""
        return self.get(url, max_bytes)

    def close(self):
        self.s.close()


def _texto(r: requests.Response) -> str:
    """Decodifica a página. Sites que declaram UTF-8 mas mandam Latin-1 ("Pre\ufffdo") são relidos em cp1252;
    sem charset no cabeçalho, tenta UTF-8 antes (o padrão do requests, ISO-8859-1, gera "PreÃ§o")."""
    raw = r.content or b""
    m = re.search(r"charset=[\"']?([\w-]+)", r.headers.get("content-type", ""), re.I)
    for enc in ([m.group(1)] if m else []) + ["utf-8", "cp1252"]:
        try:
            return raw.decode(enc)
        except LookupError:
            continue
        except UnicodeDecodeError as e:
            if e.start >= len(raw) - 4:  # página cortada no limite de tamanho, no meio de um caractere
                return raw.decode(enc, errors="ignore")
    return raw.decode("utf-8", errors="replace")


# o DNS não respondeu (internet caiu, roteador sobrecarregado): não quer dizer que o endereço não existe
_DNS_MOMENTANEO = re.compile(r"Temporary failure in name resolution|Errno 11002|EAI_AGAIN|ERR_NAME_RESOLUTION_FAILED",
                             re.I)
_DNS = re.compile(r"NameResolution|getaddrinfo failed|Name or service not known|No address associated|nodename nor "
                  r"servname|name resolution|Failed to resolve|Errno 1100[14]|ERR_NAME_NOT_RESOLVED", re.I)
_SEM_SERVIDOR = re.compile(r"Connection refused|Errno 111\b|WinError 10061|Tunnel connection failed|No route to host|"
                           r"Network is unreachable|WinError 1006[05]|ERR_CONNECTION_REFUSED|ERR_ADDRESS_UNREACHABLE|"
                           r"ERR_TUNNEL_CONNECTION_FAILED",
                           re.I)
# Cloudflare: 521 servidor desligado, 522/523 servidor não responde, 525/526 certificado do servidor, 530 sem DNS
# respostas da Cloudflare quando não há site atrás dela. O 409 ("error code: 1001") é o domínio que aponta
# para a Cloudflare sem nenhum site ligado; ele só conta quando veio mesmo da Cloudflare.
CLOUDFLARE_FORA_DO_AR = {409: "o endereço não está ligado a nenhum site",
                         521: "servidor da loja desligado", 522: "servidor da loja não responde",
                         523: "servidor da loja inacessível", 525: "servidor da loja com erro de certificado",
                         526: "servidor da loja com certificado inválido", 530: "endereço do servidor não existe"}


def _cloudflare_fora_do_ar(r, html: str) -> bool:
    if r.status_code not in CLOUDFLARE_FORA_DO_AR:
        return False
    return r.status_code != 409 or "cloudflare" in str(r.headers.get("server", "")).lower() or bool(
        re.search(r"error code: 1\d{3}\b", html[:3000]))


def status_do_erro(e: Exception) -> str:
    """fora_do_ar = o endereço não existe (DNS) ou nenhum servidor atende; senão "erro: <tipo>"."""
    if isinstance(e, requests.exceptions.SSLError):
        return "erro: SSLError"
    if isinstance(e, requests.ConnectionError) and not isinstance(e, requests.exceptions.ConnectTimeout):
        msg = repr(e)
        if not _DNS_MOMENTANEO.search(msg) and (_DNS.search(msg) or _SEM_SERVIDOR.search(msg)):
            return "fora_do_ar"
    return f"erro: {type(e).__name__}"


def _e_xml(r: requests.Response, html: str) -> bool:
    """O endereço respondeu um arquivo XML (feed, sitemap, listagem ou erro de CDN), não uma página."""
    inicio = html[:3000].lstrip().lower()
    if re.search(r"<(?:!doctype html|html|head|body)\b", inicio):  # página, inclusive XHTML
        return False
    tipo = r.headers.get("content-type", "").lower()
    return inicio.startswith("<?xml") or ("xml" in tipo and "html" not in tipo)


# alt longo que começa pelo nome do logo: "Mercado Pago logo in blue and white…", "Logo da Cielo em azul…"
_ALT_LOGO = re.compile(
    r"^\s*(?:logo(?:tipo|marca)?|selo|[íi]cone|icon|bandeira)\s+(?:d[aoe]s?\s+|of\s+(?:the\s+)?)?"
    r"(\S+(?:\s+\S+){0,2}?)(?=\s+(?:em|in|com|with|na|no|representando|representing|featuring|para|for|on)\b"
    r"|\s*[,.;:(]|\s*$)"
    r"|^\s*(\S+(?:\s+\S+){0,2}?)\s+(?:logo(?:tipo|marca)?|selo|icon|[íi]cone)\b", re.I)


_ALT_PAG = re.compile(r"pagamento|payment|pague|parcel|bandeiras", re.I)
_MEDIA_SEM_REDE = re.compile("|".join(f"(?:{p})" for gw, sig in S.GATEWAYS.items() if gw != "Rede"
                                      for p in sig["media"]))


def _short(v: str, words: int = 4) -> str:
    """alt/title curto vale inteiro; descrição longa só vale pelo nome do logo, quando começa por ele, ou pelos
    gateways que ela cita quando descreve as formas de pagamento ("Logotipos de meios de pagamento do PagSeguro")."""
    if len(v.split()) <= words:
        return v
    m = _ALT_LOGO.match(v)
    if m:
        return m.group(1) or m.group(2)
    if _ALT_PAG.search(v):
        nomes = [x.group(0) for x in _MEDIA_SEM_REDE.finditer(v.lower())]
        return " ".join(nomes + ["pagamento"]) if nomes else ""
    return ""


def _pay_sections(soup: BeautifulSoup) -> set[int]:
    """Blocos que têm um título curto de pagamento ("FORMAS DE PAGAMENTO", "Pague com"…).

    Marca o elemento do título e até 2 níveis acima: assim os selos ao lado do título
    contam como contexto de pagamento mesmo quando as classes do HTML são genéricas (col-md-3, box…).
    """
    marks: set[int] = set()
    for t in soup.find_all(string=S.PAY_HEADING):
        node = t.parent
        if node is None or node.name in ("script", "style", "title", "option", "noscript") or len(t.strip()) > 60:
            continue
        for _ in range(3):
            if node is None or node.name in ("body", "html", "[document]"):
                break
            marks.add(id(node))
            node = node.parent
    return marks


_IMG_TAGS = ("img", "source", "use", "image")
_HINT_CLASS = re.compile(r"band|flag|pag|pay|card|selo|icon|ico-|logo", re.I)


def _img_contexts(soup: BeautifulSoup):
    """Yield (tokens_da_imagem, contexto_de_pagamento_amplo, contexto_de_pagamento_estrito).

    tokens = nome do arquivo (sem caminho/query) + alt/title/aria-label curtos + classes.
    Assim "rede" só conta como selo se for o nome do arquivo/ícone, não uma frase descritiva.
    Contexto estrito = classes/ids de pagamento nos ancestrais, pasta da imagem (/bandeiras/…)
    ou um título de seção de pagamento logo acima ("FORMAS DE PAGAMENTO").
    """
    secs = _pay_sections(soup)
    for el in soup.find_all(_IMG_TAGS + ("i", "span", "li", "div", "a", "figure", "svg")):
        cls = el.get("class") or []
        cls = " ".join(cls) if isinstance(cls, list) else str(cls)
        is_img = el.name in _IMG_TAGS
        hint = bool(_HINT_CLASS.search(cls))  # classe de ícone: bandeira-rede, ico-rede, logo-cielo…
        if not is_img and not hint and not S.ANY_MEDIA.search(cls.lower()):
            continue
        parts, dirs = [], []
        attrs = ("src", "data-src", "data-lazy-src", "data-original", "href", "xlink:href") if is_img else ()
        for k in attrs:
            v = el.get(k)
            if v and not v.startswith("data:"):
                path = v.split("?")[0].rstrip("/")
                if "#" in path:  # sprite SVG: <use href="/icons.svg#rede">
                    path, frag = path.rsplit("#", 1)
                    parts.append(frag)
                if path:
                    parts.append(path.rsplit("/", 1)[-1])
                    dirs.append(path.rsplit("/", 1)[0] if "/" in path else "")
                    host = urlparse(path if "//" in path else "").netloc.lower()
                    if host and S.ANY_MEDIA.search(host):  # banner hospedado no gateway (assets.pagseguro.com.br)
                        parts.append(host)
        srcset = el.get("srcset") if is_img else None
        if srcset:
            first = srcset.split(",")[0].split()
            if first:
                parts.append(first[0].split("?")[0].rsplit("/", 1)[-1])
        for u in re.findall(r"url\(\s*['\"]?([^'\")]+)", el.get("style") or ""):
            path = u.split("?")[0]
            parts.append(path.rsplit("/", 1)[-1])
            dirs.append(path.rsplit("/", 1)[0] if "/" in path else "")
        for k in ("alt", "title", "aria-label"):
            v = el.get(k)
            if v:
                parts.append(_short(v))
        parts.append(cls)
        own = " ".join(p for p in parts if p).lower()
        if not own.strip() or not S.ANY_MEDIA.search(own):
            continue
        anc, in_sec = [], id(el) in secs
        node = el
        for _ in range(6):
            node = node.parent
            if node is None or not hasattr(node, "get"):
                break
            in_sec = in_sec or id(node) in secs
            for k in ("class", "id"):
                v = node.get(k)
                if v:
                    anc.append(" ".join(v) if isinstance(v, list) else v)
            if node.name == "footer":
                anc.append("footer")
        ctx = own + " " + " ".join(anc).lower()
        strict_attr = bool(PAY_CONTEXT_STRICT.search(ctx))
        if not is_img and not hint and not strict_attr:
            continue  # div/span com nome de gateway na classe (ex.: "contato-rede") só vale em bloco de pagamento
        strict = strict_attr or ((is_img or hint) and (in_sec or any(S.PAY_PATH.search(d) for d in dirs)))
        yield own, strict or bool(PAY_CONTEXT.search(ctx)), strict


def platform_from_dns(session: requests.Session, host: str) -> list[str]:
    """Consulta o CNAME (DNS-over-HTTPS do Google) do domínio e do www. e mapeia para a plataforma."""
    host = host.removeprefix("www.")
    found = []
    for name in ("www." + host, host):
        try:
            r = session.get("https://dns.google/resolve", params={"name": name, "type": "CNAME"}, timeout=8)
            answers = " ".join(a.get("data", "") for a in r.json().get("Answer", []))
        except (requests.RequestException, ValueError):
            continue
        found += [p for p, pat in S.CNAME_PLATFORMS.items() if re.search(pat, answers, re.I)]
        if found:
            break
    return sorted(set(found))


def _quem_recusou(res: Result, r, html: str):
    """Anota na observação quem recusou o robô: o serviço de proteção (Cloudflare, Vercel…) ou, sem ele, a
    plataforma da loja (ex.: Tray, quando o servidor dela recusa)."""
    servico, plataforma = S.protecao(getattr(r, "headers", None), html), res.plataforma.split("; ")[0]
    quem = plataforma if plataforma and servico in S.SO_INTERMEDIARIO else (servico or plataforma)
    if quem and not res.observacao:
        res.observacao = f"recusou o robô ({quem})"


_QUEM = re.compile(r"(?:robô\"?|também) \(([^()]+)\)")


def quem_recusou(r) -> str:
    """De quem é a recusa anotada na observação (do robô ou do navegador); senão, a plataforma da loja."""
    m = _QUEM.search(getattr(r, "observacao", "") or "")
    return m.group(1) if m else (getattr(r, "plataforma", "") or "").split("; ")[0]


def _add(res: Result, field_name: str, values, limit: int = 5):
    cur = [v for v in getattr(res, field_name).split("; ") if v]
    for v in values:
        if v and v not in cur:
            cur.append(v)
    setattr(res, field_name, "; ".join(cur[:limit]))


def _enxuga(html: str, low: str, limite: int = 150_000) -> str:
    """Tira o conteúdo de scripts gigantes (>150 KB) antes do parse: só pesam e não têm selos nem links.
    As assinaturas "fortes" continuam sendo procuradas no HTML completo."""
    if len(html) < 1_000_000:
        return html
    partes, pos = [], 0
    for m in re.finditer(r"<script\b[^>]*>", low):
        if m.start() < pos:
            continue
        fim = low.find("</script>", m.end())
        if fim < 0:
            break
        if fim - m.end() > limite:
            partes.append(html[pos:m.end()])
            pos = fim
    partes.append(html[pos:])
    return "".join(partes)


# ---------------------------------------------------------------------------
# Parte técnica da página, em duas partes (texto visível, imagens e links comuns ficam de fora: citar um gateway
# não é usar):
#   carrega = o que a página CARREGA ou para onde ela manda o pagamento. Uma linha por endereço, com o tipo na
#             frente: "script …", "iframe …", "link …" (folha de estilo, pré-carga), "pagamento …" (formulário ou
#             link de pagamento do gateway), "código …" (endereço de SDK/API que o código chama), "ícone …"
#             (ícones de pagamento que a Tray gera a partir das formas de pagamento ativas).
#   codigo  = o código dos scripts e as configurações (data-*, JSON) sem as frases. O nome do gateway só citado
#             aqui (lista de domínios, rota, tradução) é indício, não prova.
# Avisos ao navegador ("dns-prefetch", "preconnect") não carregam nada: um tema que pré-conecta no Mercado Pago em
# todas as lojas (caso real: Yampi) não diz que a loja usa o Mercado Pago.
# ---------------------------------------------------------------------------
_TEC_BLOCOS = re.compile(r"<!--.*?-->|<style\b[^>]*>.*?</style>|(<script\b[^>]*>)(.*?)</script>", re.S)
_TEC_PARTE = re.compile(r"""<([a-z][a-z0-9-]*)((?:[^>"']|"[^"]*"|'[^']*')*)>|[^<]+""")  # tag (aspas com >) ou texto
_TEC_ATTR = re.compile(r"""([a-z_:][-a-z0-9_:.]*)\s*=\s*("[^"]*"|'[^']*'|[^\s>]+)""")
# JSON dentro de texto de script (Next.js, Shopify): \"nome\":\"Pagarme\", &quot;, <strong>, https:\/\/, -
_TEC_ESCAPES = (("\\\\\"", '"'), ('\\"', '"'), ("&quot;", '"'), ("&amp;", "&"), ("\\\\/", "/"), ("\\/", "/"))
_TEC_UNICODE = re.compile(r"\\{1,2}u00([0-9a-f]{2})")
# texto entre aspas, com os escapes (\" não fecha o texto): "…", '…'
_TEC_TEXTO = re.compile(r""""((?:[^"\\\n]|\\.)*)"|'((?:[^'\\\n]|\\.)*)'""")
_TEC_UM_NIVEL = re.compile(r"\\(.)")  # tira um nível de escape: \" → ", \\\" → \", \/ → /
_TEC_HTML = re.compile(r"<[a-z][a-z0-9-]*[\s/>]")
# campo de configuração vazio ou desligado ("fingerprintSafrapay":"", "useSafrapay":false): não é uso
_TEC_VAZIO = re.compile(r'"[^"\n]{1,80}"\s*:\s*(?:""|null|false|\[\]|\{\})')
# 3 ou mais domínios seguidos ("mercadopago.com","pagar.me","stone.com.br"…): lista de sites a ignorar, permitidos
# ou bloqueados (caso real: um script de estatística de lojas OpenCart lista 20 gateways), não integração
_TEC_LISTA_DOMINIOS = re.compile(r"""(?:["'](?:https?:)?(?://)?[a-z0-9*.-]+\.[a-z]{2,}/?["']\s*,\s*){2,}"""
                                 r"""["'](?:https?:)?(?://)?[a-z0-9*.-]+\.[a-z]{2,}/?["']""")
_TEC_BASE64 = re.compile(r"[a-z0-9+/]{120,}=*")  # imagem/fonte embutida: o nome de um gateway sai ali por acaso
_TEC_URL = re.compile(r"""(?:https?:)?//([a-z0-9][a-z0-9.-]*\.[a-z]{2,})(?::\d+)?(/[^\s"'<>\\`|^{}()\[\],;]*)?""")
# endereço chamado pelo código que é sistema do gateway (SDK, API, script), e não página do site dele
_TEC_HOST_SISTEMA = re.compile(r"^(?:api|sdk|js|secure|static|assets|cdn|checkout|stc|resources|scripts|ws|3ds)"
                               r"[\w-]*\.|^provider-public-assets\.")
_TEC_MIDIA = re.compile(r"\.(?:png|jpe?g|gif|svg|webp|avif|ico|bmp|woff2?|ttf|otf|eot|mp4|webm)(?:[?#]|$)")
# endereço de imagem, fonte ou vídeo dentro da página: fica só o host (para achar a plataforma pelo host, não
# pelo nome da pasta: img.tabsperfumes.com.br/legado-nuvemshop/….jpg é de uma loja que SAIU da Nuvemshop)
_MIDIA_NA_PAGINA = re.compile(r"(//[a-z0-9.-]+)/[^\s\"'<>()\\]*?\.(?:png|jpe?g|gif|svg|webp|avif|ico|bmp|woff2?|ttf|otf|"
                              r"eot|mp4|webm)(?=[?#&\"'\s)\\]|$)")
_TEC_CAMINHO_SISTEMA = re.compile(r"\.(?:m?js|css)(?:[?#]|$)|/(?:js|sdk|api|v\d+|checkout|payments?|widgets?|embed|"
                                  r"static|assets|scripts?|plugins?|modules?|antifraud|security|3ds\w*)(?:[/?#.]|$)")
# link ou formulário que é o próprio pagamento (preferência do Mercado Pago, checkout do PagSeguro…); página de
# documentação ou ajuda do gateway ("/developers/pt/docs/checkout-pro") não é pagamento
_TEC_LINK_PAG = re.compile(r"pref_id=|/checkout(?:[/?#]|$)|/payment\.html")
_TEC_LINK_DOC = re.compile(r"/(?:developers?|docs?|documenta\w*|ajuda|help|blog|suporte|support)(?:[/?#]|$)")
_TEC_TRAY_ICONE = re.compile(r"pag_peq")  # ícones que a Tray gera a partir dos meios de pagamento ativos
_TEC_SRC = ("src", "data-src", "data-lazy-src", "data-rocket-src", "data-original", "action")
_TEC_DICA = re.compile(r"dns-prefetch|preconnect|prefetch|prerender")
_TEC_IMAGEM = re.compile(r"img|image|source|picture|use|amp-img|lazy-image")


def _tira_frases(codigo: str, nivel: int = 0) -> str:
    """Apaga os textos entre aspas que têm espaço (frases); os curtos ficam. Texto com JSON dentro (\"…\", caso
    do Next.js) é lido um nível abaixo, do mesmo jeito; texto com HTML dentro é modelo de página guardado (ex.: uma
    plataforma que traz no código de TODA loja o modelo de pagamento de cada gateway): não carrega nada, sai."""
    def troca(m: re.Match) -> str:
        aspa, dentro = m.group(0)[0], m.group(1) if m.group(1) is not None else m.group(2)
        if "\\" + aspa in dentro or '\\"' in dentro:  # JSON/HTML dentro do texto
            dentro = _TEC_UM_NIVEL.sub(lambda e: {"n": "\n", "t": "\t", "r": "\r"}.get(e.group(1), e.group(1)), dentro)
            if nivel >= 2 or _TEC_HTML.search(dentro):
                return aspa * 2
            return aspa + _tira_frases(dentro, nivel + 1) + aspa
        return aspa * 2 if re.search(r"\s|\\[nrt]", dentro) else m.group(0)
    return _TEC_TEXTO.sub(troca, codigo)


def _sem_frases(codigo: str) -> str:
    """Código/JSON sem as frases: apaga o que está entre aspas e tem espaço ("Dados compartilhados com PagarMe,
    Cielo…"); endereços, chaves e valores curtos ("name":"Pagarme", "sdkUrl":"https://…") ficam. Apaga também
    modelos de HTML guardados em texto, listas de domínios, imagens embutidas (base64) e campos vazios ou
    desligados."""
    codigo = _tira_frases(codigo.replace("&quot;", '"').replace("&amp;", "&"))
    codigo = _TEC_UNICODE.sub(lambda m: chr(int(m.group(1), 16)), codigo)
    for a, b in _TEC_ESCAPES:
        codigo = codigo.replace(a, b)
    codigo = _TEC_BASE64.sub("", _TEC_LISTA_DOMINIOS.sub("", codigo))
    for _ in range(3):  # {"nuvempago":{"enabled":false}} → {"nuvempago":{}} → {}
        codigo, n = _TEC_VAZIO.subn("", codigo)
        if not n:
            break
    return codigo


def _sistemas_no_codigo(codigo: str) -> list[str]:
    """Endereços de SDK/API/script que o código carrega ou chama (ex.: s.src='https://sdk.mercadopago.com/js/v2').
    Domínio solto ("mercadopago.com") e página do site do gateway ("www.cielo.com.br/e-commerce/") não contam."""
    out = []
    for m in _TEC_URL.finditer(codigo):
        host, caminho = m.group(1), m.group(2) or ""
        if _TEC_MIDIA.search(caminho):  # logo/ícone/fonte (ex.: assets.…/infinitepay-logo.png) é selo, não sistema
            continue
        if _TEC_HOST_SISTEMA.search(host) or _TEC_CAMINHO_SISTEMA.search(caminho):
            out.append("código " + m.group(0))
    return out


def _tec_tag(nome: str, atributos: str, carrega: list[str], codigo: list[str]) -> None:
    pares = []
    for a in _TEC_ATTR.finditer(atributos):
        k, v = a.group(1), a.group(2)
        pares.append((k, v[1:-1] if v[:1] in "\"'" else v))
    rel = next((v for k, v in pares if k == "rel"), "")
    imagem = bool(_TEC_IMAGEM.fullmatch(nome))
    for k, v in pares:
        if k in _TEC_SRC:
            if imagem:  # imagem com o logo do gateway é selo, não integração (fora os ícones da Tray)
                if _TEC_TRAY_ICONE.search(v):
                    carrega.append("ícone " + v)
            else:
                carrega.append(("pagamento " if k == "action" else nome + " ") + v)
        elif k == "href" and nome == "link":
            if not _TEC_DICA.search(rel):  # aviso de pré-conexão não carrega nada
                carrega.append("link " + v)
        elif k == "href" and nome == "a":
            caminho = "/" + v.split("//", 1)[-1].partition("/")[2]  # o caminho, não o nome do site
            if _TEC_LINK_PAG.search(caminho) and not _TEC_LINK_DOC.search(caminho):
                carrega.append("pagamento " + v)
        elif k.startswith("data-") or v[:1] in "{[":  # data-* e configurações em JSON (ex.: botões do Shopify)
            cod = _sem_frases(v)
            codigo.append(f"<{nome} {k}={cod}>")
            carrega.extend(_sistemas_no_codigo(cod))


def _tec_trecho(html: str, carrega: list[str], codigo: list[str]) -> None:
    for m in _TEC_PARTE.finditer(html):
        if m.group(1) is not None:  # tag (o texto visível fica de fora)
            _tec_tag(m.group(1), m.group(2), carrega, codigo)


def _tecnico(low: str) -> tuple[str, str]:
    """(carrega, codigo) do HTML em minúsculas: o que a página carrega, uma linha por endereço, e o código dos
    scripts e configurações sem as frases."""
    carrega: list[str] = []
    codigo: list[str] = []
    pos = 0
    for m in _TEC_BLOCOS.finditer(low):
        _tec_trecho(low[pos:m.start()], carrega, codigo)
        if m.group(1):  # <script>: o endereço (src) e o código, sem as frases
            _tec_trecho(m.group(1), carrega, codigo)
            cod = _sem_frases(m.group(2))
            codigo.append(cod)
            carrega.extend(_sistemas_no_codigo(cod))
        pos = m.end()
    _tec_trecho(low[pos:], carrega, codigo)
    return "\n".join(carrega), "\n".join(codigo)


_MAGENTO_SECOES = re.compile(r'"sections"\s*:\s*\{')
_MAGENTO_ROTA = re.compile(r'"([a-z0-9_]+(?:/[a-z0-9_]+)+)"\s*:\s*\[')
# módulos que já vêm com o Magento, usados ou não: PayPal, Braintree e o Adobe Payment Services
# ("paymentservicespaypal", vem no Magento 2.4 e não atende o Brasil)
_MAGENTO_NUCLEO = {"paypal", "braintree", "paymentservicespaypal"}


def _rotas_magento(low: str) -> list[str]:
    """Rotas da configuração de seções do Magento 2 (Magento_Customer/js/section-config): uma por módulo ligado."""
    if "section-config" not in low:
        return []
    out: list[str] = []
    for m in _MAGENTO_SECOES.finditer(low):
        bloco = _valor_json(low, m.end() - 1, limite=60_000).replace("\\/", "/")  # "pagaleve\/checkout\/approve"
        out += [r.group(1) for r in _MAGENTO_ROTA.finditer(bloco)]
    return out


def _linha(texto: str, ini: int, fim: int) -> str:
    """A linha de `texto` que contém o trecho [ini, fim)."""
    a = texto.rfind("\n", 0, ini) + 1
    b = texto.find("\n", fim)
    return texto[a: b if b >= 0 else len(texto)]


def _curto(url: str, n: int = 110) -> str:
    url = re.sub(r"^(?:https?:)?//", "", url)
    return url if len(url) <= n else url[: n - 1] + "…"


# Configuração de pagamento da loja dentro do JSON da página: lista de formas de pagamento do produto (VTEX:
# "PaymentSystemName"; Magento: "payment_methods"; Next.js: "paymentOptions"; Wake: paymentMethodName).
# Vale como forma de pagamento ATIVA quando cita 1 ou 2 gateways; com 3 ou mais é a lista do que a plataforma
# aceita, não do que a loja usa.
_CONFIG_PAG = re.compile(r"""["']?(?:payment_?methods?|payment_?options?|payment_?system_?name|"""
                         r"""payment_?method_?name)["']?\s*(?::|=(?=\s*[\[{]))\s*""")
# lista de ícones/selos para mostrar (ex.: rodapé da VTEX: {"alt":"pagseguro","icon":…}) é selo, não
# configuração
_CONFIG_ICONES = re.compile(r"""["'](?:icon|alt|image|img|logo|src|imagesrc|flag|bandeira)["']\s*:""")
_CONFIG_VALOR = re.compile(r"""["']([^"'\n<>{}\[\]]{2,40})["']""")
_FECHA = {"[": "]", "{": "}"}


def _valor_json(texto: str, i: int, limite: int = 1500) -> str:
    """O valor que começa em texto[i]: a lista/objeto inteiro (até o colchete que fecha) ou o texto entre aspas."""
    abre = texto[i:i + 1]
    if abre in _FECHA:
        prof = 0
        for j in range(i, min(len(texto), i + limite)):
            if texto[j] == abre:
                prof += 1
            elif texto[j] == _FECHA[abre]:
                prof -= 1
                if prof == 0:
                    return texto[i:j + 1]
        return texto[i:i + limite]
    if abre in "\"'":
        fim = texto.find(abre, i + 1)
        return texto[i:fim + 1] if 0 < fim < i + 200 else ""
    return ""


def _config_de_pagamento(low: str) -> dict[str, str]:
    """{gateway: trecho} dos gateways citados nas configurações de pagamento da página."""
    if not re.search(r"payment_?(?:methods?|options?|system_?name|method_?name)", low):
        return {}
    texto = _TEC_UNICODE.sub(lambda m: chr(int(m.group(1), 16)), low)
    for a, b in _TEC_ESCAPES:
        texto = texto.replace(a, b)
    out: dict[str, str] = {}
    for m in _CONFIG_PAG.finditer(texto):
        valor = _valor_json(texto, m.end())
        if valor[:1] == '"' and valor[1:2] in "[{":  # lista dentro de texto JSON ("[{"code":"adyen_cc"…)
            valor = _valor_json(texto, m.end() + 1)
        if _CONFIG_ICONES.search(valor):
            continue
        achados: dict[str, str] = {}
        for v in _CONFIG_VALOR.findall(valor):
            v = v.strip()
            gw = M.gateway_do_id(v) if len(v.split()) <= 3 else None  # nome ou código, não frase
            if gw:
                achados.setdefault(gw, v)
        if 0 < len(achados) <= 2:
            for gw, v in achados.items():
                out.setdefault(gw, f"{m.group(0).strip(' :=' + chr(34) + chr(39))}: {v}")
    return out


def analyze_html(html: str, page_url: str, res: Result, produto: Produto | None = None) -> tuple[str, list[str]]:
    """Analisa uma página (um único parse). Retorna (texto_visível, links_internos_de_pagamento)."""
    html = S.RUIDO_HTML.sub("", html)
    low = html.lower()
    carrega, codigo = _tecnico(low)
    soup = BeautifulSoup(_enxuga(html, low), "lxml")

    # Plataforma (pelo host dos arquivos e pelo código; o caminho de uma imagem da própria loja não conta)
    low_plat = _MIDIA_NA_PAGINA.sub(r"\1", low)
    plats = [name for name, pats in S.PLATFORMS.items() if any(re.search(p, low_plat) for p in pats)]
    if plats:
        _add(res, "plataforma", sorted(plats), limit=10)

    # Gateways na parte técnica da página:
    #   ativo (→ confirmado) = forma de pagamento ativa (ícones da Tray, Shopify Payments ligado, formulário ou link
    #                          de pagamento do gateway, configuração de pagamento da página);
    #   forte (→ instalado)  = a página carrega o sistema do gateway (script, SDK, iframe, plugin);
    #   fraca (→ provável)   = o código só cita o gateway, sem carregar nada dele.
    def _rede_falso(texto: str, m: re.Match) -> bool:
        return S.REDE_FALSE_POSITIVE.search(texto[max(0, m.start() - 40): m.end() + 40]) is not None

    config = _config_de_pagamento(low)
    for gw, sig in S.GATEWAYS.items():
        ev = None
        for pat in sig.get("ativo", []):
            m = re.search(pat, carrega) or re.search(pat, codigo)
            if m:
                ev = ("ativo", f"forma de pagamento ativa na loja ({m.group(0)}) @ {page_url}")
                break
        if ev is None and gw in config:
            ev = ("ativo", f"forma de pagamento ativa na configuração de pagamento da página ({config[gw]}) "
                           f"@ {page_url}")
        for pat in sig["forte"] if ev is None else ():
            m = re.search(pat, carrega)
            if m and not (gw == "Rede" and _rede_falso(carrega, m)):
                tipo, _, url = _linha(carrega, m.start(), m.end()).partition(" ")
                ev = (("ativo", f"link/formulário de pagamento do gateway ({_curto(url)}) @ {page_url}")
                      if tipo == "pagamento" else ("forte", f"o site carrega {_curto(url)} @ {page_url}"))
                break
        for pat in sig["forte"] if ev is None else ():  # nada carregado: citado no código é só indício
            m = re.search(pat, codigo)
            if m and not (gw == "Rede" and _rede_falso(codigo, m)):
                ev = ("fraca", f"o código do site cita '{m.group(0)}', mas não carrega nada do gateway @ {page_url}")
                break
        if ev:
            res._gw.setdefault(gw, []).append(ev)

    # Plugins WordPress carregados na página (wp-content/plugins/<nome>/…)
    slugs = set(re.findall(r"wp-content/plugins/([a-z0-9_.-]+)/", low))
    if slugs:
        for gw, pat in S.WP_NAMESPACES.items():
            hits = sorted(sl for sl in slugs if re.search(pat, sl)
                          and not (gw == "Rede" and S.REDE_FALSE_POSITIVE.search(sl.replace("-", " "))))
            if hits:
                res._gw.setdefault(gw, []).append(("forte", f"plugin WordPress no site ({', '.join(hits[:3])}) @ {page_url}"))

    # Módulos Magento: cada módulo ligado põe as rotas dele na configuração da página
    # ("pagaleve/checkout/approve")
    rotas = _rotas_magento(low)
    for gw, pat in S.WP_NAMESPACES.items() if rotas else ():
        hits = [r for r in rotas if re.search(pat, r.split("/")[0]) and r.split("/")[0] not in _MAGENTO_NUCLEO
                and not (gw == "Rede" and S.REDE_FALSE_POSITIVE.search(r.replace("_", " ")))]
        if hits:
            res._gw.setdefault(gw, []).append(("forte", f"módulo Magento do gateway no site (rota {hits[0]}) "
                                                        f"@ {page_url}"))

    # Gateways — nível médio (selos/imagens em contexto de pagamento)
    for own, pay_ctx, strict_ctx in _img_contexts(soup):
        if not pay_ctx:
            continue
        for gw, sig in S.GATEWAYS.items():
            for pat in sig["media"]:
                if re.search(pat, own):
                    # "rede" é palavra comum (redes sociais): exige contexto explícito de pagamento
                    if gw == "Rede" and (not strict_ctx or S.REDE_FALSE_POSITIVE.search(own)
                                         or S.REDE_FP_ARQUIVO.search(own)):
                        continue
                    res._gw.setdefault(gw, []).append(("media", f"selo/imagem '{own[:90]}' @ {page_url}"))
                    break

    # Qual gateway faz cada meio (selos "Pix - Vindi", janela de parcelas da Nuvemshop)
    achados, direto = M.selos(soup)
    for meio, gw, nivel in achados:
        M.adiciona(res, meio, gw, nivel)
    res._cartao_direto = res._cartao_direto or direto
    # ícones de pagamento da Tray com o gateway no nome ("Pix - Vindi"): a Tray gera das formas de pagamento ativas
    for gw, alts in M.tray_icones(soup).items():
        if gw in S.GATEWAYS:
            res._gw.setdefault(gw, []).append(("ativo", "forma de pagamento ativa na loja (ícone de pagamento da "
                                                        f"Tray: {', '.join(alts[:3])}) @ {page_url}"))
    nuvem = M.nuvemshop(soup, html)
    if nuvem:
        lista, parcelas, por_aba = nuvem
        for meio, gw, nivel in lista:
            M.adiciona(res, meio, gw, nivel)
        for gw, ms in por_aba.items():
            res._nuvem.setdefault(gw, [])
            res._nuvem[gw] += [m for m in ms if m not in res._nuvem[gw]]
        res._completo = res._completo or bool(lista)
        for gw, (mx, sj) in parcelas.items():
            a, b = res._parcelas.get(gw, (0, 0))
            res._parcelas[gw] = (max(a, mx), max(b, sj))

    # Irroba: o simulador "Mais formas de pagamento" do produto tem uma aba por forma de pagamento ATIVA
    # (#pagarmehub_pix, #pagarmehub_card…): o gateway delas está em uso
    ids = [a["href"][1:] for a in soup.select('[data-parent="#simulator_payments_board"][href^="#"]')]
    if ids:
        ativos: dict[str, list[str]] = {}
        for i in ids:
            for meio, gw, nivel in M.meios_do_id(i):
                M.adiciona(res, meio, gw, nivel)
                if gw in S.GATEWAYS and i not in ativos.setdefault(gw, []):
                    ativos[gw].append(i)
        for gw, v in ativos.items():
            res._gw.setdefault(gw, []).insert(0, ("ativo", "forma de pagamento ativa na loja (simulador de "
                                                           f"pagamento do produto: {', '.join(v[:4])}) @ {page_url}"))

    # Metadados e links (antes de remover scripts)
    if not res.titulo and soup.title:
        res.titulo = soup.title.get_text(strip=True)[:120]
    if not res.descricao:
        for sel in ('meta[name="description"]', 'meta[property="og:description"]'):
            m = soup.select_one(sel)
            if m and m.get("content"):
                res.descricao = m["content"].strip()[:200]
                break
    tel_links = [a.get("href", "")[4:].strip() for a in soup.select('a[href^="tel:"]')]
    links = _payment_links(soup, page_url)
    if produto:
        P.nas_paginas(soup, page_url, produto, res)

    # Gateways — nível fraco (texto perto de palavras de pagamento)
    for t in soup(["script", "style", "noscript", "svg"]):
        t.decompose()
    text = re.sub(r"\s+", " ", soup.get_text(" "))
    for gw, sig in S.GATEWAYS.items():
        for pat in sig.get("texto_forte", []):
            hit = None
            for m in re.finditer(pat, text, re.I):
                near = text[max(0, m.start() - 60): m.end() + 60]
                if gw == "Rede" and (S.REDE_FALSE_POSITIVE.search(near) or _lista_generica(near)):
                    continue
                hit = m
                break
            if hit:
                win = text[max(0, hit.start() - 80): hit.end() + 80]
                res._gw.setdefault(gw, []).append(("media", f"texto '…{win.strip()[:140]}…' @ {page_url}"))
                break
        for pat in sig["texto"]:
            for m in re.finditer(pat, text):
                win = text[max(0, m.start() - 120): m.end() + 120]
                near = text[max(0, m.start() - 60): m.end() + 60]
                if not TEXT_PAY_WINDOW.search(near):
                    continue
                if gw == "Rede" and (S.REDE_FALSE_POSITIVE.search(win) or _lista_generica(near)):
                    continue
                res._gw.setdefault(gw, []).append(("fraca", f"texto '…{win.strip()[:140]}…' @ {page_url}"))
                break

    # Parcelas anunciadas ("12x de R$ 9,90 sem juros") e frases "Pix via Mercado Pago"
    if produto:
        P.no_texto(text, produto, res)
    mx, sj = M.parcelas_texto(text)
    res._parc_txt = (max(res._parc_txt[0], mx), max(res._parc_txt[1], sj))
    res._txt_meios += [p for p in M.frases(text) if p not in res._txt_meios]

    # Contatos (regex em texto + atributos href; evita data-URIs gigantes)
    hrefs = " ".join(a.get("href", "") for a in soup.find_all("a", href=True))
    mails = [m for m in S.EMAIL_RE.findall(text + " " + hrefs)
             if not re.search(r"\.(png|jpe?g|gif|webp|svg)$|sentry|wixpress|example|@2x|domain\.com", m, re.I)]
    _add(res, "emails", [m.lower() for m in mails])
    _add(res, "whatsapp", S.WHATSAPP_RE.findall(hrefs))
    _add(res, "instagram", [i for i in S.INSTAGRAM_RE.findall(hrefs) if i.lower() not in ("p", "explore", "reel", "accounts")])
    _add(res, "cnpj", S.CNPJ_RE.findall(text))
    _add(res, "telefones", [t for t in tel_links if t] or S.PHONE_RE.findall(text)[:3])
    return text, links


def _lista_generica(trecho: str) -> bool:
    """'Rede' citada numa lista de adquirentes ("Cielo, Stone, Rede"): texto genérico, não prova de uso."""
    return len({m.group(0).lower().replace(" ", "") for m in S.OUTRAS_ADQUIRENTES.finditer(trecho)}) >= 2


def _mesmo_site(netloc: str, host: str) -> bool:
    return netloc.lower().removeprefix("www.") == host


def _payment_links(soup: BeautifulSoup, base_url: str) -> list[str]:
    host = urlparse(base_url).netloc.lower().removeprefix("www.")
    out: list[str] = []
    for a in soup.find_all("a", href=True):
        href = urljoin(base_url, a["href"])
        p = urlparse(href)
        if not _mesmo_site(p.netloc, host) or p.scheme not in ("http", "https"):
            continue
        label = (a.get_text(" ", strip=True) + " " + p.path).lower()
        if S.PAYMENT_PAGE_HINTS.search(label) and not re.search(r"\.(pdf|jpg|png)$|carrinho|cart|login|conta", p.path, re.I):
            clean = href.split("#")[0]
            if clean not in out and clean.rstrip("/") != base_url.rstrip("/"):
                if re.search(r"pag", label):  # prioriza páginas que falam de pagamento
                    out.insert(0, clean)
                else:
                    out.append(clean)
    out = out[:MAX_EXTRA_PAGES]
    # + uma página de produto: widgets de parcelamento costumam revelar o gateway
    prod = None
    for rx in (PRODUCT_URL_CERTA, PRODUCT_URL):  # /produtos/… antes dos padrões genéricos (…-1234)
        for a in soup.find_all("a", href=True):
            href = urljoin(base_url, a["href"]).split("#")[0]
            p = urlparse(href)
            if (_mesmo_site(p.netloc, host) and rx.search(p.path) and not ANO_NO_FIM.search(p.path)
                    and href not in out):
                prod = href
                break
        if prod:
            break
    if not prod:  # fallback: link dentro de um card de produto (Tray, temas próprios…)
        for card in soup.select('[class*="product"], [class*="produto"], [itemtype*="Product"]'):
            a = card.find("a", href=True)
            if not a:
                continue
            href = urljoin(base_url, a["href"]).split("#")[0]
            p = urlparse(href)
            if (_mesmo_site(p.netloc, host) and p.path.strip("/") and href not in out
                    and not re.search(r"carrinho|cart|login|conta|categoria", p.path, re.I)):
                prod = href
                break
    if prod:
        out.append(prod)
    return out


def _check_wp_json(f: Fetcher, page_url: str, res: Result):
    """Lojas WordPress/WooCommerce: duas leituras de APIs públicas que o próprio site usa.

    1) /wp-json/ — índice da API: os "namespaces" revelam plugins de pagamento INSTALADOS;
    2) /wp-json/wc/store/v1/cart — carrinho (vazio): "payment_methods" lista as formas de pagamento
       ATIVAS no checkout (ex.: rede_credit, woo-mercado-pago-pix). É a evidência mais precisa.
    """
    p = urlparse(page_url)
    base = f"{p.scheme}://{p.netloc}"
    url = base + "/wp-json/"
    namespaces: list[str] = []
    try:
        r = f.get(url, max_bytes=400_000)  # o índice pode ter MBs; os namespaces vêm no começo
        if r.status_code == 200:
            m = re.search(r'"namespaces"\s*:\s*\[([^\]]*)\]', r.text or "")
            if m:
                namespaces = [ns.replace("\\/", "/") for ns in re.findall(r'"([^"]+)"', m.group(1))]
    except (PermissionError, requests.RequestException):
        pass
    for gw, pat in S.WP_NAMESPACES.items():
        hits = [ns for ns in namespaces if re.search(pat, ns, re.I)]
        if hits:
            res._gw.setdefault(gw, []).append(("forte", f"plugin WordPress ({', '.join(hits[:3])}) @ {url}"))
    if "WooCommerce" not in res.plataforma and any(ns.startswith("wc/") for ns in namespaces):
        _add(res, "plataforma", ["WooCommerce"], limit=10)
    if namespaces and not any(ns.startswith("wc/store") for ns in namespaces):
        return  # sem a API do carrinho
    res._wc_store = any(ns.startswith("wc/store") for ns in namespaces)
    if not namespaces and "WooCommerce" not in res.plataforma:
        return
    for path in ("/wp-json/wc/store/v1/cart", "/wp-json/wc/store/cart"):
        try:
            r = f.get(base + path, max_bytes=300_000)
            d = r.json() if r.status_code == 200 else None
        except (PermissionError, requests.RequestException, ValueError):
            continue
        if isinstance(d, dict) and isinstance(d.get("payment_methods"), list):
            res._wc = [str(m) for m in d["payment_methods"]][:40]
            res._wc_store = True
            return


# Quatro níveis de certeza do gateway (coluna "gateways"):
#   confirmado = o gateway está ATIVO: aparece na lista de formas de pagamento que a própria plataforma monta a partir
#                da configuração da loja (checkout do WooCommerce, janela de parcelas e produtos da Nuvemshop, tabela e
#                ícones de pagamento da Tray, simulador da Irroba, Shopify Payments ligado), ou a página traz o
#                formulário/link de pagamento dele;
#   instalado  = o site carrega o sistema do gateway (script, SDK, plugin), mas não deu para ver a lista de pagamentos
#                ativos: costuma estar em uso, mas pode estar desligado (caso real: app do Asaas instalado em lojas
#                Nuvemshop em que quem cobra é o Mercado Pago);
#   selo       = a loja mostra o logo/selo do gateway na área de pagamento ou escreve "processado pela X": é o que
#                ela diz, mas não comprova a integração (o logo pode estar lá sem o gateway em uso);
#   provável   = só o nome citado perto de "pagamento"/"cartão" ou no código, ou instalado mas fora da lista ativa.
ROTULO = {"ativo": "confirmado", "forte": "instalado", "media": "selo", "fraca": "provável"}
USO = {"ativo": "sim", "forte": "instalado", "media": "selo", "fraca": "provavel"}  # usa_alvo do gateway-alvo
NIVEL = {"ativo": 0, "forte": 1, "media": 2, "fraca": 3}
ORDEM_USO = {"sim": 0, "instalado": 1, "selo": 2, "provavel": 3, "nao": 4}
COM_ALVO = ("sim", "instalado", "selo", "provavel")  # usa_alvo de quem usa o gateway-alvo (em qualquer nível)
ACHOU = {"sim": "CONFIRMADA", "instalado": "instalada (sem ver o checkout)", "selo": "só selo",
         "provavel": "provável"}


def nivel_de(ev: list) -> str:
    """Melhor nível de uma lista de evidências [(nível, texto)]."""
    return min((lvl for lvl, _ in ev), key=NIVEL.get, default="fraca")


def tem_gateway(r) -> bool:
    """Loja com algum gateway confirmado, instalado ou com selo (o "provável" sozinho não conta)."""
    return any(f"({n})" in r.gateways for n in ("confirmado", "instalado", "selo"))


def _aplica_checkout(res: Result):
    """Usa a lista oficial de meios de pagamento da loja como palavra final.

    Fontes: formas ATIVAS no checkout do WooCommerce, ou os meios de pagamento da Nuvemshop (janela de parcelas do
    produto e a configuração de pagamento que vem junto de cada produto da vitrine).
    Gateway na lista → "confirmado". Gateway que só aparece no site (plugin instalado, selo, script),
    mas NÃO está na lista → rebaixado para "provável" (pode estar desativado).
    Lista vazia = inconclusivo (alguns gateways só aparecem com produto no carrinho): nada muda.
    """
    cedidos: dict[str, list[str]] = {}
    if res._wc:
        ids = {gw: [m for m in res._wc if re.search(pat, m, re.I)] for gw, pat in S.WC_PAYMENT_IDS.items()}
        ativos = {gw: f"forma de pagamento ativa no checkout ({', '.join(v[:4])})" for gw, v in ids.items() if v}
        sujeitos = set(S.WC_PAYMENT_IDS)
        aviso = ("aparece no site (plugin/selo), mas não está entre as formas de pagamento ativas do checkout: "
                 + (", ".join(res._wc[:6]) or "nenhuma"))
    elif res._nuvem:
        cedidos = M.nuvem_pago_primeiro(res)  # um meio por forma de pagamento: o Nuvem Pago fica com as dele
        ativos = {}
        for gw, meios in res._nuvem.items():
            if gw not in S.GATEWAYS or (gw in cedidos and not meios):  # perdeu tudo para o Nuvem Pago: abaixo
                continue
            ativos[gw] = f"meio de pagamento ativo na loja (Nuvemshop{': ' + M.formas(meios) if meios else ''}"
            if gw in cedidos:
                ativos[gw] += (f"; {M.formas(cedidos[gw])} ficam com o Nuvem Pago" if gw in M.SO_TRANSPARENTE else
                               f"; em {M.formas(cedidos[gw])}, só como opção externa: o Nuvem Pago fica com o "
                               "checkout transparente")
            ativos[gw] += ")"
        sujeitos = set(S.GATEWAYS)
        aviso = ("aparece no site, mas não está entre os meios de pagamento da loja (Nuvemshop): "
                 + ", ".join(res._nuvem))
    else:
        return
    for gw, ev in ativos.items():
        res._gw.setdefault(gw, []).insert(0, ("ativo", ev))
    # app instalado que ficou sem nenhuma forma de pagamento no checkout (ex.: Asaas com o Nuvem Pago fazendo cartão
    # e Pix): a loja mostra a aba dele na janela de parcelas, mas quem cobra é o Nuvem Pago → só "instalado"
    so_aba = [gw for gw in cedidos if gw in S.GATEWAYS and gw not in ativos]
    for gw in so_aba:
        ev = res._gw.setdefault(gw, [])
        ev[:] = [("forte", f"instalado e ligado na loja, mas no checkout {M.formas(cedidos[gw])} "
                           "ficam com o Nuvem Pago: a Nuvemshop aceita um meio só por forma de pagamento")
                 ] + [("fraca", e) for _, e in ev]
    for gw, ev in res._gw.items():
        if gw in ativos or gw in so_aba or gw not in sujeitos or all(lvl == "fraca" for lvl, _ in ev):
            continue
        ev[:] = [("fraca", aviso)] + [("fraca", e) for _, e in ev]


def classify(res: Result, alvo: str):
    _aplica_checkout(res)
    rotula(res, alvo)


def aplica_tela(res: Result, tela: dict, alvo: str) -> bool:
    """A tela de pagamento que você abriu na loja (no navegador) é a palavra final: o gateway que aparece nas
    opções dela está ATIVO ("confirmado"), em cada meio que a opção diz ("Cartão de Crédito - Via PayPal").

    Se TODAS as opções da tela dizem o seu gateway (tela "completa"), quem só aparecia no site (selo, código) e
    não está nela fica "provável": pode estar desligado. Se alguma opção não diz quem cobra (ex.: só "Pix"),
    nada é rebaixado. tela = navegador.ler_tela(...). False = a tela não mostrou o nome de nenhum gateway."""
    gws = tela.get("gateways") or {}
    if not gws:
        return False
    for gw in gws:
        vistos = "; ".join(tela.get("rotulos", {}).get(gw, [])[:3]) or "formulário do gateway na tela"
        res._gw.setdefault(gw, []).insert(0, ("ativo", f"na tela de pagamento (aberta por você): {vistos}"))
    if tela.get("completa"):
        aviso = ("aparece no site, mas não está entre as opções da tela de pagamento: "
                 + "; ".join(tela.get("todos", [])[:6]))
        for gw, ev in res._gw.items():
            if gw in gws or all(lvl == "fraca" for lvl, _ in ev):
                continue
            ev[:] = [("fraca", aviso)] + [("fraca", e) for _, e in ev]
        res._completo = True
    res._tela = {gw: list(dict.fromkeys(m for m in meios if m)) for gw, meios in gws.items()}
    rotula(res, alvo)
    return True


def rotula(res: Result, alvo: str):
    """Nível de cada gateway pelas evidências, colunas de meio de pagamento e uso do gateway-alvo."""
    levels = {gw: nivel_de(ev) for gw, ev in res._gw.items()}
    res.gateways = "; ".join(f"{gw} ({ROTULO[lvl]})" for gw, lvl in sorted(levels.items(), key=lambda x: (NIVEL[x[1]], x[0])))
    res.alvo = alvo
    # a evidência mais forte primeiro: é ela que explica o nível. Fica guardada a de todos os gateways: uma
    # varredura futura procurando outro gateway usa esta leitura sem ler o site de novo
    res._evidencias = {gw: " | ".join(dict.fromkeys(e for _, e in sorted(ev, key=lambda x: NIVEL[x[0]])[:3]))
                       for gw, ev in res._gw.items()}
    if alvo in levels:
        res.usa_alvo = USO[levels[alvo]]
        res.evidencia_alvo = res._evidencias[alvo]
    M.preencher(res)


def scan_site(site: str, alvo: str = "Rede", so_lojas: bool = False, nicho: NichoMatcher | None = None,
              timeout: int = TIMEOUT, proxy: str | None = None, produto: Produto | None = None,
              produto_quando: str = "alvo") -> Result:
    f = Fetcher(timeout, proxy)
    try:
        return _scan_site(f, site, alvo, so_lojas, nicho, produto, produto_quando)
    finally:
        f.close()


def _confere_produto(f, res: Result, produto: Produto | None, quando: str):
    """Busca por produto: só nas lojas que usam o gateway-alvo (quando="alvo") ou em todas (quando="todos")."""
    if produto is None or (quando == "alvo" and res.usa_alvo == "nao"):
        return
    try:
        P.verificar(f, res, produto, profundo=quando == "alvo")
    except Exception as e:  # nunca perde a loja por causa da busca do produto
        res.vende_produto = "nao_verificado"
        res.produtos_achados = f"erro ao conferir: {type(e).__name__}"
    if res.vende_produto in ("sim", "provavel", "nao"):  # uma busca futura do mesmo produto usa esta resposta
        res._produtos[produto.texto] = [res.vende_produto, res.produtos_achados, time.strftime("%Y-%m-%d")]


def _scan_site(f: Fetcher, site: str, alvo: str, so_lojas: bool, nicho: NichoMatcher | None,
               produto: Produto | None = None, produto_quando: str = "alvo") -> Result:
    url = normalize(site)
    res = Result(site=url, alvo=alvo, _lido_em=time.strftime("%Y-%m-%d"))
    r = None
    candidates = [url]
    if not urlparse(url).netloc.startswith("www."):
        candidates.append(url.replace("://", "://www.", 1))
    reserva: list[str] = []
    for cand in candidates:
        try:
            r = f.get_pagina(cand)
            break
        except PermissionError:
            res.status = "bloqueado_robots"
            return res
        except requests.RequestException as e:
            st = status_do_erro(e)
            # vale o motivo da 1ª tentativa; "fora do ar" (ex.: o endereço sem www não existe) só dá lugar a um
            # sinal de que o servidor existe (certificado, resposta lenta). O endereço sem https não muda o motivo.
            if cand not in reserva and (not res.status or (res.status == "fora_do_ar" and st in (
                    "erro: SSLError", "erro: ReadTimeout"))):
                res.status = st
            if st == "erro: SSLError" and cand.startswith("https://") and not reserva:
                # certificado com problema: o navegador também tentaria o endereço sem https
                reserva.append(cand.replace("https://", "http://", 1))
                candidates.append(reserva[-1])
    if r is None and res.status == "fora_do_ar":  # endereço que não existe: nem consulta a plataforma
        return res
    _add(res, "plataforma", platform_from_dns(f.s, urlparse(url).netloc), limit=10)
    if r is None:
        return res
    if urlparse(r.url).scheme == "http" and url.startswith("https://"):
        res.observacao = "lido sem https: o certificado de segurança do site tem problema"
    res.url_final = r.url
    html = _texto(r)
    antibot = S.tela_de_verificacao(html)
    if not antibot and _cloudflare_fora_do_ar(r, html):
        res.status = "fora_do_ar"
        res.observacao = f"Cloudflare {r.status_code}: {CLOUDFLARE_FORA_DO_AR[r.status_code]}"
        return res
    if r.status_code >= 400 and not antibot:
        res.status = f"http_{r.status_code}"
        if r.status_code in (401, 403, 429):
            _quem_recusou(res, r, html)
        return res
    if not antibot and _e_xml(r, html):
        res.status, res.loja_virtual, res.paginas_lidas = "ok", "nao", 1
        res.observacao = "o endereço responde um arquivo XML, não uma página"
        res._leitura = "completa"  # não há mais o que ler
        classify(res, alvo)
        return res
    text, links = analyze_html(html, r.url, res, produto)
    if nicho:
        res.nicho = nicho.match(url, res.titulo, res.descricao, text)
    if antibot:
        res.status = "bloqueado_antibot"
        _quem_recusou(res, r, html)
        # título da tela de verificação: "WIN DISTRIBUIDORA - Verificando acesso..." → "WIN DISTRIBUIDORA"
        res.titulo = re.sub(r"(?i)\s*[-|–:]?\s*(?:verificando acesso|just a moment|attention required).*$", "",
                            res.titulo).strip()
        classify(res, alvo)
        return res
    res.status = "ok"
    res.paginas_lidas = 1
    is_store = bool(res.plataforma) or bool(ECOMMERCE_HINTS.search(html)) or len(re.findall(r"R\$\s?\d", html)) >= 5
    res.loja_virtual = "sim" if is_store else "nao"
    if is_store:  # os nichos em que a loja entra: uma varredura futura de outro nicho não precisa ler de novo
        res._nichos, res._nichos_v = N.da_pagina(url, res.titulo, res.descricao, text), N.VERSAO
        if nicho is not None and nicho.nome == "personalizado":
            res._nichos[nicho.chave] = res.nicho
    if so_lojas and not is_store:
        res._leitura = "inicial"
        classify(res, alvo)
        return res
    # WordPress/WooCommerce: 2 leituras rápidas e muito precisas — vale para toda loja, do nicho ou não
    if "WooCommerce" in res.plataforma or "wp-content" in html:
        _check_wp_json(f, r.url, res)
    # páginas extras (pagamento, institucional, produto): só para lojas do nicho
    res._leitura = "completa" if nicho is None or res.nicho else "inicial"
    if nicho is None or res.nicho:
        for extra in links:
            time.sleep(DELAY_SAME_SITE)
            try:
                rr = f.get_pagina(extra)
            except (PermissionError, requests.RequestException):
                continue
            extra_html = _texto(rr)
            if rr.status_code >= 400 or S.tela_de_verificacao(extra_html):
                continue
            analyze_html(extra_html, rr.url, res, produto)
            res.paginas_lidas += 1
            _tray_formas(f, extra_html, rr.url, res)
    classify(res, alvo)
    _confere_produto(f, res, produto, produto_quando)
    return res


def _tray_formas(f: Fetcher, html: str, page_url: str, res: Result):
    """Tray: a página de produto indica onde está a tabela "Formas de pagamento" (data-url); uma leitura
    dela mostra cada meio com o gateway ("Pix - Vindi", "Cartão Visa") e as parcelas.

    A tabela sai da configuração de pagamento da loja (a mesma do checkout), então o gateway que aparece nela
    está ATIVO: vale como "confirmado". O carrinho e o checkout da Tray são proibidos para robôs (robots.txt),
    e esta tabela é o que dá para ler. Ela pode não ter todos os meios (depende do preço do produto): o que
    não aparece nela não é rebaixado."""
    m = M.TRAY_FORMAS_URL.search(html)
    if not m or res._tray is not None:
        return
    url = urljoin(page_url, m.group(1).replace("&amp;", "&").replace("%s", ""))
    time.sleep(DELAY_SAME_SITE)
    try:
        r = f.get(url, max_bytes=400_000)
    except (PermissionError, requests.RequestException):
        return
    if r.status_code >= 400:
        return
    achados, direto, parcelas = M.tray_formas(BeautifulSoup(_texto(r), "lxml"))
    res._tray = {}
    for meio, gw, nivel in achados:
        M.adiciona(res, meio, gw, nivel)
        if gw in S.GATEWAYS:
            res._tray.setdefault(gw, [])
            if meio not in res._tray[gw]:
                res._tray[gw].append(meio)
    for gw, meios in res._tray.items():
        quais = ", ".join(NOMES_MEIOS.get(x, x) for x in meios)
        res._gw.setdefault(gw, []).insert(0, ("ativo", f"forma de pagamento ativa na loja (Tray, tabela "
                                                       f"\"Formas de pagamento\" do produto: {quais}) @ {url}"))
    res._cartao_direto = res._cartao_direto or direto
    res._parcelas.update(parcelas)
    res.paginas_lidas += 1


FIELDS = [k for k in Result.__dataclass_fields__ if not k.startswith("_")]

# Uma gravação do .json por vez. RLock: no Linux o aviso de "janela fechada" roda no mesmo fio que pode estar
# no meio de uma gravação, e precisa conseguir gravar também (com Lock comum travaria).
_TRAVA_JSON = threading.RLock()


def grava_json(caminho: str | Path, dados) -> None:
    """Grava o .json sem nunca deixar o arquivo pela metade: escreve num arquivo ao lado e troca no fim.
    Se a janela fechar no meio, fica o .json anterior inteiro (e não um arquivo quebrado que perderia tudo)."""
    caminho = Path(caminho)
    tmp = caminho.with_name(f"{caminho.name}.{os.getpid()}.{threading.get_ident()}.tmp")
    texto = json.dumps(dados, ensure_ascii=False, indent=1)
    with open(tmp, "w", encoding="utf-8") as fh:
        fh.write(texto)
    for tentativa in range(5):
        try:
            os.replace(tmp, caminho)
            break
        except PermissionError:  # Windows: antivírus ou outro programa lendo o arquivo naquele instante
            if tentativa == 4:
                with open(caminho, "w", encoding="utf-8") as fh:
                    fh.write(texto)
                tmp.unlink(missing_ok=True)
                break
            time.sleep(0.2)
    for velho in caminho.parent.glob(caminho.name + ".*.tmp"):  # sobra de uma gravação cortada no meio
        try:
            velho.unlink()
        except OSError:
            pass


_INVISIVEIS = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f]")  # caracteres de controle: a planilha não aceita


def linha_json(r: Result) -> dict:
    """A linha do .json: as colunas e, por último, o que uma varredura futura precisa para reaproveitar a
    leitura (data, se leu o site inteiro, nichos, a evidência de cada gateway, a busca por produto)."""
    row = {k: getattr(r, k) for k in FIELDS}
    extras = (("lido_em", r._lido_em), ("leitura", r._leitura), ("nichos", r._nichos), ("nichos_v", r._nichos_v),
              ("evidencias", r._evidencias), ("produtos_conferidos", r._produtos))
    row.update((k, v) for k, v in extras if v)
    return row


def write_outputs(results: list[Result], prefix: str, formatos: tuple[str, ...] = ("csv", "xlsx", "json"),
                  filtro=None):
    """filtro: quais resultados gravar (ex.: só os reaproveitados que entram na planilha)."""
    Path(prefix).parent.mkdir(parents=True, exist_ok=True)
    with _TRAVA_JSON:  # a foto da lista e a gravação juntas: a última gravação é sempre a mais nova
        rows = [linha_json(r) for r in list(results) if filtro is None or filtro(r)]
        rows.sort(key=lambda x: (ORDEM_USO.get(x["usa_alvo"], 4), not x["nicho"], x["status"] != "ok", x["site"]))
        if "json" in formatos:
            grava_json(prefix + ".json", rows)
    if "csv" not in formatos:
        return
    with open(prefix + ".csv", "w", newline="", encoding="utf-8-sig") as fh:
        w = csv.DictWriter(fh, fieldnames=FIELDS, extrasaction="ignore")
        w.writeheader()
        w.writerows(rows)
    try:
        from openpyxl import Workbook
        from openpyxl.styles import Font, PatternFill
        from openpyxl.utils import get_column_letter

        wb = Workbook()
        ws = wb.active
        ws.title = "Prospecção"
        ws.append(FIELDS)
        for c in ws[1]:
            c.font = Font(bold=True, color="FFFFFF")
            c.fill = PatternFill("solid", fgColor="1F3A5F")
        fills = {"sim": "D9F2E3", "instalado": "EDF7E1", "selo": "DDEBF7", "provavel": "FFF4CE"}
        for row in rows:
            ws.append([_INVISIVEIS.sub(" ", v) if isinstance(v, str) else v for v in (row[k] for k in FIELDS)])
            if row["usa_alvo"] in fills:
                for c in ws[ws.max_row]:
                    c.fill = PatternFill("solid", fgColor=fills[row["usa_alvo"]])
        widths = {"site": 34, "url_final": 34, "titulo": 40, "descricao": 40, "evidencia_alvo": 60,
                  "gateways": 40, "plataforma": 20, "emails": 34, "cartao_parcelado": 34, "outros_meios": 26}
        for i, k in enumerate(FIELDS, 1):
            ws.column_dimensions[get_column_letter(i)].width = widths.get(k, 16)
        ws.freeze_panes = "B2"
        ws.auto_filter.ref = ws.dimensions
        wb.save(prefix + ".xlsx")
    except (ImportError, PermissionError):  # PermissionError: planilha aberta no Excel
        pass


def read_sites(entradas: list[str]) -> list[str]:
    sites: list[str] = []
    for e in entradas:
        p = Path(e)
        if p.is_file():
            sites += [l.split("#")[0].strip() for l in p.read_text(encoding="utf-8").splitlines()]
        else:
            sites.append(e)
    seen, uniq = set(), []
    for s in sites:
        n = normalize(s)
        host = urlparse(n).netloc.removeprefix("www.") if n else ""
        if host and host not in seen:
            seen.add(host)
            uniq.append(n)
    return uniq


NOMES_MEIOS = {"pix": "Pix", "cartao_credito": "cartão", "cartao_debito": "débito", "boleto": "boleto",
               "parcelado_sem_cartao": "parcelado sem cartão", "outros_meios": "outros"}
TODOS = ("todos", "qualquer")  # --alvo todos: sem gateway-alvo (busca por produto mostrando o gateway de cada loja)
# Falhas que valem uma 2ª tentativa mais devagar (limite de velocidade, bloqueio momentâneo, site lento).
# fora_do_ar falha na hora (DNS, conexão recusada): repetir custa pouco e pega falhas momentâneas da internet.
REPETIR = ("bloqueado_antibot", "http_403", "http_429", "http_5", "erro: ReadTimeout", "erro: ConnectTimeout",
           "erro: ConnectionError", "erro: ChunkedEncodingError", "erro: ProxyError", "fora_do_ar")
RECUSOU = ("bloqueado_antibot", "http_403")  # recusou o robô: com --navegador vai direto para o navegador
# O que o navegador consegue ler quando o robô não conseguiu: verificação "não sou robô", recusa e site lento
PARA_O_NAVEGADOR = ("bloqueado_antibot", "http_403", "http_429", "http_503", "erro: ReadTimeout")


# "Resultados" que só aparecem porque a varredura foi interrompida (janela fechada / Ctrl+C): o site nem foi
# lido. Não vão para o .json salvo na parada (senão a próxima varredura acharia que já leu esses sites).
ARTEFATOS_DE_PARADA = ("erro: BrokenProcessPool", "erro: CancelledError")


def vale_repetir(r: Result, navegador: bool = False) -> bool:
    """Falhas que podem ter sido momentâneas. Fica de fora o site que a Cloudflare respondeu que está fora do ar
    (já é a resposta definitiva) e, com o navegador ligado, quem recusou o robô (vai direto para o navegador)."""
    if r.status == "fora_do_ar" and r.observacao.startswith("Cloudflare "):
        return False
    if navegador and r.status.startswith(RECUSOU):
        return False
    return r.status.startswith(REPETIR)


MOTIVOS = (  # resumo das falhas na tela: (rótulo, começo do status)
    ("recusaram o robô (verificação \"não sou robô\" ou erro 401/403/429)",
     ("bloqueado_antibot", "http_401", "http_403", "http_429")),
    ("estão fora do ar (endereço não existe, servidor desligado ou sem página inicial)",
     ("fora_do_ar", "http_404", "http_410")),
    ("não responderam a tempo", ("erro: ReadTimeout", "erro: ConnectTimeout")),
    ("deram erro no servidor (500, 502, 503…)", ("http_5",)),
    ("têm certificado de segurança com problema", ("erro: SSLError",)),
    ("não permitem robôs (robots.txt)", ("bloqueado_robots",)),
)


def _de_quem(grupo: list, mostrar: int = 4) -> str:
    """'Cloudflare 700 · Tray 400 · Vercel 120 · outros 30 · sem identificar 421'."""
    from collections import Counter

    conta = Counter(quem_recusou(r) or "" for r in grupo)
    sem = conta.pop("", 0)
    partes = [f"{q} {n}" for q, n in conta.most_common(mostrar)]
    outros = sum(n for _, n in conta.most_common()[mostrar:])
    if outros:
        partes.append(f"outros {outros}")
    if sem:
        partes.append(f"sem identificar {sem}")
    return " · ".join(partes)


def resumo_falhas(results: list) -> list[str]:
    """Linhas para a tela: quantos sites não foram lidos e por quê."""
    falhas = [r for r in results if r.status != "ok"]
    if not falhas:
        return []
    linhas, resto = [], len(falhas)
    for rotulo, comeco in MOTIVOS:
        grupo = [r for r in falhas if r.status.startswith(comeco)]
        if grupo:
            linhas.append(f"  {len(grupo):>7} {rotulo}")
            resto -= len(grupo)
        if grupo and comeco == MOTIVOS[0][1] and any(quem_recusou(r) for r in grupo):
            linhas.append(" " * 10 + _de_quem(grupo))  # de quem são as recusas (proteção do site ou plataforma)
    if resto:
        linhas.append(f"  {resto:>7} outros erros de conexão")
    return [f"  Não lidos: {len(falhas)} de {len(results)} sites"] + linhas


def _onde_o_alvo(r: Result, alvo: str) -> str:
    """Ex.: '  (cartão, débito)' — em quais meios de pagamento o gateway-alvo aparece."""
    ms = [nome for col, nome in NOMES_MEIOS.items()
          if any(re.sub(r" \((?:provável|checkout)\)$", "", v) == alvo for v in getattr(r, col).split("; "))]
    return f"  ({', '.join(ms)})" if ms else ""


def _ignora_ctrl_c():
    """Nos processos auxiliares da varredura: o Ctrl+C é com o processo principal (ele para, salva e monta a
    planilha). Sem isso cada processo auxiliar imprimiria um erro na tela."""
    try:
        signal.signal(signal.SIGINT, signal.SIG_IGN)
    except (ValueError, OSError):
        pass


def _melhor(novo: Result, velho: Result) -> Result:
    return novo if novo.status == "ok" or velho.status != "ok" else velho


# ---------- leituras de varreduras anteriores: entram na lista sem ler o site de novo ----------

_NIVEL_DA_LINHA = re.compile(r"^(.+?) \((confirmado|instalado|selo|provável|forte|media|fraca)\)$")
# rótulo da coluna gateways → usa_alvo (forte/media/fraca: leituras de antes dos níveis de hoje)
_USO_DO_ROTULO = {"confirmado": "sim", "instalado": "instalado", "selo": "selo", "provável": "provavel",
                  "forte": "sim", "media": "selo", "fraca": "provavel"}
_ROTULO_DO_USO = {"sim": "confirmado", "instalado": "instalado", "selo": "selo", "provavel": "provável"}
# notas que o reaproveitamento põe na observação (uma varredura seguinte troca pelas dela)
_NOTA_ANTERIOR = re.compile(r"(?:^|; )(?:lido em \d{2}/\d{2}/\d{4} \(varredura anterior\)|"
                            r"(?:produto|nicho) conferido em \d{2}/\d{2}/\d{4}|não deu para conferir agora: [^;]*)")


def data_br(iso: str) -> str:
    """2026-12-15 → 15/12/2026."""
    return "/".join(reversed(iso.split("-"))) if re.fullmatch(r"\d{4}-\d{2}-\d{2}", iso or "") else iso or ""


def _da_linha(linha: dict) -> Result:
    """Result a partir de uma linha do .json, com o que foi guardado para reaproveitar a leitura."""
    kw = {}
    for k in FIELDS:
        v = linha.get(k)
        if v is None:
            continue
        if k == "paginas_lidas":
            try:
                v = int(v)
            except (TypeError, ValueError):
                v = 0
        kw[k] = v if k == "paginas_lidas" else str(v)
    r = Result(**kw)
    r._lido_em = str(linha.get("lido_em") or "")
    r._leitura = str(linha.get("leitura") or "")
    r._nichos = dict(linha.get("nichos") or {})
    r._nichos_v = str(linha.get("nichos_v") or "")
    r._evidencias = dict(linha.get("evidencias") or {})
    r._produtos = D.produtos_conferidos(linha)
    return r


_COM_NIVEL = re.compile(r"\((?:confirmado|instalado|selo|provável|forte|media|fraca)\)")


def vai_para_a_planilha(r: Result, todos: bool) -> bool:
    """Entra nas abas principais da planilha: usa o gateway-alvo (com todos: tem algum gateway, ou vende o
    produto). Os reaproveitados que não entram não são gravados de novo: continuam no arquivo da varredura em que
    foram lidos (assim cada varredura de uma lista enorme não copia a lista inteira)."""
    if not todos:
        return r.usa_alvo != "nao"
    return bool(_COM_NIVEL.search(r.gateways)) or r.vende_produto in ("sim", "provavel")


def guarda_anterior(json_saida: Path) -> bool:
    """Antes de uma varredura que reaproveita leituras gravar na mesma pasta (a mesma busca no mesmo dia): o
    arquivo da varredura anterior fica guardado ao lado (varredura_20261222_101500.json), porque as leituras dele
    que não entram na planilha não são copiadas para o arquivo novo. False se não deu para guardar."""
    if not json_saida.exists():
        return True
    try:
        quando = time.strftime("%Y%m%d_%H%M%S", time.localtime(json_saida.stat().st_mtime))
    except OSError:
        return False
    destino = json_saida.with_name(f"{json_saida.stem}_{quando}.json")
    n = 2
    while destino.exists():
        destino = json_saida.with_name(f"{json_saida.stem}_{quando}_{n}.json")
        n += 1
    try:
        os.replace(json_saida, destino)
        return True
    except OSError:  # Windows: arquivo aberto em outro programa (antivírus): copia
        try:
            shutil.copy2(json_saida, destino)
            return True
        except OSError:
            return False


def _nota(r: Result, texto: str):
    r.observacao = "; ".join(x for x in (r.observacao, texto) if x)


def _anterior(r: Result) -> Result:
    r._reaproveitado = True
    r.observacao = _NOTA_ANTERIOR.sub("", r.observacao).strip("; ")
    _nota(r, f"lido em {data_br(r._lido_em)} (varredura anterior)")
    return r


def reaproveitar(linha: dict, alvo: str, nicho: NichoMatcher | None = None, produto: Produto | None = None,
                 quando: str = "alvo", so_lojas: bool = True) -> Result | None:
    """A leitura de uma varredura anterior (linha do .json, ver discover.classificados) valendo para esta
    varredura, sem ler o site de novo. O gateway procurado pode ser outro: o nível e a evidência dele saem do
    que a leitura guardou de cada gateway. Fora do ar, sem página inicial e "não permite robôs" valem como estão.

    None quando a leitura anterior não basta para o que esta varredura procura (aí o site é lido de novo):
    - falhou (lento, recusou o robô, erro): não chegou a classificar o site;
    - leu só a página inicial (a loja estava fora do nicho daquela varredura) e esta leria as páginas extras
      (sem nicho, ou a loja é do nicho desta), ou não dá para saber se ela é do nicho desta;
    - leitura de uma versão antiga do programa, feita procurando outro gateway, sem a evidência do gateway
      desta (poucos sites: os que têm esse gateway).

    Quando falta só conferir se a loja vende o produto desta busca, ou se ela é do nicho (nicho com as suas
    palavras), a leitura volta com _conferir: a varredura lê só a página inicial e a busca da loja para isso
    (conferir_site), e os gateways ficam como na leitura anterior."""
    status = str(linha.get("status") or "")
    if (status != "ok" and status not in D.SEM_VOLTA) or not linha.get("lido_em"):
        return None
    todos = alvo.lower() in TODOS
    r = _da_linha(linha)
    r.alvo = alvo
    niveis: dict[str, str] = {}
    for parte in r.gateways.split("; "):
        m = _NIVEL_DA_LINHA.match(parte.strip())
        if m:
            niveis[m.group(1)] = _USO_DO_ROTULO[m.group(2)]
    r.usa_alvo, r.evidencia_alvo = "nao", ""
    if not todos and alvo in niveis:
        ev = r._evidencias.get(alvo)
        if not ev:
            return None
        uso = niveis[alvo]
        # leituras antigas chamavam de "confirmado" o que hoje é selo ou instalado (o mesmo ajuste da planilha)
        if uso == "sim" and C._so_selo(ev):
            uso = "selo"
        elif uso == "sim" and C._so_instalado(ev):
            uso = "instalado"
        if uso != niveis[alvo]:
            partes = r.gateways.split("; ")
            for i, parte in enumerate(partes):
                m = _NIVEL_DA_LINHA.match(parte.strip())
                if m and m.group(1) == alvo:
                    partes[i] = f"{alvo} ({_ROTULO_DO_USO[uso]})"
            r.gateways = "; ".join(partes)
        r.usa_alvo, r.evidencia_alvo = uso, ev
    if status != "ok":  # fora do ar, sem página inicial, não permite robôs
        r.nicho = r.vende_produto = r.produtos_achados = ""
        return _anterior(r)
    loja = r.loja_virtual == "sim"
    completa = r._leitura == "completa"
    relevante = bool(niveis) if todos else r.usa_alvo != "nao"  # entra na planilha
    if not loja and not (so_lojas or completa):
        return None  # esta varredura também aprofunda os sites que não parecem loja
    falta: list[str] = []  # o que conferir na página inicial
    if nicho is None:
        r.nicho = ""
        if loja and not completa:
            return None  # esta varredura lê as páginas extras de toda loja; a anterior leu só a página inicial
    else:
        sabe = N.conhecido(r._nichos, r._nichos_v, nicho.chave)
        if sabe is None:  # pelo endereço, título e descrição (o texto da página não fica guardado)
            sabe = nicho.match(r.site, r.titulo, r.descricao, "") or None
        if sabe is None:
            if loja and not completa:
                return None  # se for do nicho, esta varredura leria as páginas extras
            if relevante:  # entra na planilha: a página inicial diz se é do nicho
                falta.append("nicho")
            sabe = ""
        r.nicho = sabe
        if loja and sabe and not completa:
            return None  # é do nicho: esta varredura leria as páginas extras
    resposta = r._produtos.get(produto.texto) if produto is not None else None
    r.vende_produto = r.produtos_achados = ""
    if resposta:  # uma varredura anterior já conferiu este produto nesta loja
        r.vende_produto, r.produtos_achados = resposta[0], resposta[1]
    elif produto is not None and (loja or not so_lojas) and (quando == "todos" or r.usa_alvo != "nao"):
        falta.append("produto")  # esta varredura confere o produto nessa loja
    r._conferir = tuple(falta)
    _anterior(r)
    if resposta and len(resposta) > 2 and resposta[2] and resposta[2] != r._lido_em:
        _nota(r, f"produto conferido em {data_br(resposta[2])}")
    return r


def o_que_conferir(lidos, produto: Produto | None) -> str:
    """Ex.: 'se vendem monitor', 'se são do nicho', 'se vendem monitor ou se são do nicho'."""
    faltas = {o for r in lidos for o in r._conferir}
    partes = ([f"se vendem {produto.nome}"] if "produto" in faltas and produto is not None else []) + (
        ["se são do nicho"] if "nicho" in faltas else [])
    return " ou ".join(partes) or "a página inicial"


def conferir_site(anterior: Result, alvo: str, nicho: NichoMatcher | None = None, timeout: int = TIMEOUT,
                  proxy: str | None = None, produto: Produto | None = None, produto_quando: str = "alvo") -> Result:
    """Uma leitura de varredura anterior em que falta só conferir o produto desta busca ou o nicho (ver
    reaproveitar): lê a página inicial e, para o produto, a busca da loja, sem ler a loja inteira de novo. Os
    gateways e os meios de pagamento ficam como na leitura anterior."""
    f = Fetcher(timeout, proxy)
    try:
        return _conferir(f, anterior, alvo, nicho, produto, produto_quando)
    finally:
        f.close()


def _nao_conferiu(res: Result, motivo: str) -> Result:
    """Não deu para ler a página inicial agora: a leitura anterior continua valendo, sem o que faltava."""
    if "produto" in res._conferir:
        res.vende_produto = "nao_verificado"
        res.produtos_achados = f"não deu para conferir agora: {motivo}"
    else:
        _nota(res, f"não deu para conferir agora: {motivo}")
    return res


def _conferir(f: Fetcher, res: Result, alvo: str, nicho: NichoMatcher | None, produto: Produto | None,
              quando: str) -> Result:
    res._conferido = True
    hoje = time.strftime("%Y-%m-%d")
    try:
        r = f.get_pagina(res.url_final or res.site)
    except PermissionError:
        return _nao_conferiu(res, "o robots.txt da loja não deixa mais ler o site")
    except requests.RequestException as e:
        st = status_do_erro(e)
        return _nao_conferiu(res, "a loja está fora do ar" if st == "fora_do_ar" else
                             "a loja não respondeu a tempo" if "Timeout" in st else f"a loja não respondeu ({st[6:]})")
    html = _texto(r)
    if S.tela_de_verificacao(html):
        return _nao_conferiu(res, "a loja pediu verificação \"não sou robô\"")
    if r.status_code >= 400:
        return _nao_conferiu(res, f"a loja respondeu erro {r.status_code}")
    tmp = Result(site=res.site, alvo=alvo)
    text, _ = analyze_html(html, r.url, tmp, produto)
    titulo, descricao = tmp.titulo or res.titulo, tmp.descricao or res.descricao
    if "nicho" in res._conferir and nicho is not None:
        res.nicho = nicho.match(res.site, titulo, descricao, text)
        if res._nichos_v != N.VERSAO:  # já que leu a página: os nichos de hoje, para as próximas varreduras
            proprios = {k: v for k, v in res._nichos.items() if k not in N.NICHOS}
            res._nichos, res._nichos_v = {**proprios, **N.da_pagina(res.site, titulo, descricao, text)}, N.VERSAO
        res._nichos[nicho.chave] = res.nicho
        _nota(res, f"nicho conferido em {data_br(hoje)}")
    if "produto" in res._conferir and produto is not None:
        if "WooCommerce" in res.plataforma or "wp-content" in html:
            _check_wp_json(f, r.url, tmp)  # a busca da própria loja (API do WooCommerce)
        res._prod_links, res._prod_txt = tmp._prod_links, tmp._prod_txt
        res._busca_form, res._wc_store = tmp._busca_form, tmp._wc_store
        _confere_produto(f, res, produto, quando)
        if res.vende_produto:
            _nota(res, f"produto conferido em {data_br(hoje)}")
    return res


def _largura_tela() -> int:
    """Largura da janela (colunas). Serve para não deixar a linha de progresso
    passar do fim da janela e quebrar em duas, o que apagaria os sites da tela."""
    try:
        c = shutil.get_terminal_size().columns
    except Exception:
        c = 0
    return c if c and c >= 40 else 100


class _CoordConsole(ctypes.Structure):
    _fields_ = [("X", ctypes.c_short), ("Y", ctypes.c_short)]


class _RetanguloConsole(ctypes.Structure):
    _fields_ = [("Left", ctypes.c_short), ("Top", ctypes.c_short), ("Right", ctypes.c_short),
                ("Bottom", ctypes.c_short)]


class _InfoConsole(ctypes.Structure):  # CONSOLE_SCREEN_BUFFER_INFO do Windows
    _fields_ = [("dwSize", _CoordConsole), ("dwCursorPosition", _CoordConsole), ("wAttributes", ctypes.c_ushort),
                ("srWindow", _RetanguloConsole), ("dwMaximumWindowSize", _CoordConsole)]


def _kernel32():
    """kernel32 do Windows (None fora dele)."""
    if os.name != "nt":
        return None
    try:
        k32 = ctypes.windll.kernel32
        k32.GetStdHandle.restype = ctypes.c_void_p
        return k32
    except Exception:
        return None


def _console_rolado_para_cima() -> bool:
    """Windows: True quando a última linha da janela está fora de vista (você rolou para cima).
    No Windows Terminal dá sempre False: lá a janela já não pula sozinha."""
    k32 = _kernel32()
    if k32 is None:
        return False
    try:
        info = _InfoConsole()
        h = k32.GetStdHandle(-12)  # STD_ERROR_HANDLE: a tela da varredura sai pelo stderr
        if not h or not k32.GetConsoleScreenBufferInfo(ctypes.c_void_p(h), ctypes.byref(info)):
            return False
        return info.dwCursorPosition.Y > info.srWindow.Bottom
    except Exception:
        return False


def _titulo_da_janela(texto: str | None = None) -> str:
    """Windows: troca o título da janela (com texto) ou devolve o atual (sem texto)."""
    k32 = _kernel32()
    if k32 is None:
        return ""
    try:
        if texto is not None:
            k32.SetConsoleTitleW(ctypes.c_wchar_p(texto))
            return texto
        buf = ctypes.create_unicode_buffer(512)
        k32.GetConsoleTitleW(buf, 512)
        return buf.value
    except Exception:
        return ""


class _Console:
    """Escreve a tela da varredura sem roubar a barra de rolagem.

    No console do Windows, cada escrita puxa a janela de volta para a última linha. Então, enquanto a última
    linha estiver fora de vista (você rolou para cima para ver os sites já achados), as linhas novas esperam
    e entram assim que você volta ao fim; a contagem continua na barra de título, que não mexe na rolagem.
    A varredura não para. No Windows Terminal e fora do Windows a janela não pula: sai tudo na hora."""

    SEP = "  —  "
    MAX_PENDENTES = 5000

    def __init__(self, rolada=None, titulo=None, saida=None):
        self._rolada = rolada or _console_rolado_para_cima
        self._titulo = titulo or _titulo_da_janela
        self._saida = saida  # None = o stderr da hora
        self.pendentes: deque[str] = deque(maxlen=self.MAX_PENDENTES)
        self.descartadas = 0
        self._ultimo = 0.0          # quando a linha de progresso foi escrita
        self._progresso = ""        # o progresso mais novo (escrito ou não)
        # o título de antes (sem um progresso que tenha ficado de uma varredura interrompida)
        self._titulo_original = (self._titulo(None) or "").rsplit(self.SEP, 1)[-1]

    def _out(self):
        return self._saida or sys.stderr

    def _escreve(self, texto: str):
        # a linha fica fixa (com \n); completo com espaços até a largura da janela para apagar o que a
        # linha de progresso tinha deixado ali
        print("\r" + texto.ljust(_largura_tela() - 1), file=self._out(), flush=True)

    def despejar(self):
        """Mostra as linhas que esperavam."""
        if self.descartadas:
            self._escreve(f"  (… e mais {self.descartadas} linhas de antes, que não couberam aqui: estão no arquivo)")
            self.descartadas = 0
        while self.pendentes:
            self._escreve(self.pendentes.popleft())

    def linha(self, texto: str):
        """Linha fixa: um site achado, um aviso."""
        if self._rolada():
            if len(self.pendentes) == self.pendentes.maxlen:
                self.descartadas += 1
            self.pendentes.append(texto)
            return
        self.despejar()
        self._escreve(texto)
        self._ultimo = 0.0  # a linha de progresso volta logo embaixo

    def progresso(self, texto: str, forcar: bool = False):
        """Linha de progresso: reescrita no mesmo lugar (até 4 vezes por segundo) e na barra de título."""
        self._progresso = texto
        agora = time.monotonic()
        if not forcar and agora - self._ultimo < 0.25:
            return
        self._ultimo = agora
        resumo = " ".join(texto.split())
        self._titulo(resumo + self.SEP + self._titulo_original if self._titulo_original else resumo)
        if self._rolada():
            return
        self.despejar()
        # se passar da largura da janela ela quebra em duas e começa a rolar, escondendo os sites:
        # corto no tamanho da janela para caber sempre em 1 linha
        larg = _largura_tela() - 1
        print("\r" + texto[:larg].ljust(larg), end="", file=self._out(), flush=True)

    def separa(self):
        """Fim de uma etapa: mostra o que esperava e deixa a última linha de progresso fixa na tela."""
        self.despejar()
        if self._progresso:
            self._escreve(self._progresso[:_largura_tela() - 1])
            self._progresso = ""

    def fim(self):
        self.separa()
        if self._titulo_original:
            self._titulo(self._titulo_original)


class Tela:
    """Progresso na tela no modo --tela-so-alvo (só as lojas que interessam)."""

    # tempo sem loja nova na lista (em segundos): uma linha conta o que foi lido nesse tempo. No fim de uma lista
    # enorme, quase tudo o que sobra não é loja, e a lista podia ficar horas parada sem dizer nada
    PULSO = 30 * 60

    def __init__(self, a, nicho, produto, console: _Console | None = None):
        self.a, self.nicho, self.produto = a, nicho, produto
        self.todos = a.alvo.lower() in TODOS
        self.console = console or _Console()
        # contagem feita na chegada de cada loja (somar a lista inteira a cada site ficava lento nas
        # varreduras de centenas de milhares de sites)
        self._n: Counter[str] = Counter()
        self._n_interessa = 0
        self._n_novas = 0  # das que interessam, as lidas nesta varredura (não vieram de uma anterior)
        # desde a última linha da lista: sites lidos, lojas, lojas com o gateway (com "todos": com gateway)
        self._desde = time.monotonic()
        self._lido = [0, 0, 0]

    def conta(self, r: Result, sinal: int = 1):
        """Soma a loja na contagem (sinal=-1 tira: a 2ª tentativa troca o resultado de antes)."""
        self._n[r.usa_alvo] += sinal
        interessa = self.interessa(r)
        self._n_interessa += sinal * interessa
        if not r._reaproveitado:
            self._n_novas += sinal * interessa

    def interessa(self, r: Result) -> bool:
        if self.produto is not None:
            return r.vende_produto in ("sim", "provavel") and (self.todos or r.usa_alvo != "nao")
        if self.todos:  # todos os gateways: lojas com gateway confirmado ou com selo (no nicho, se houver)
            return tem_gateway(r) and (self.nicho is None or bool(r.nicho))
        return r.usa_alvo != "nao"

    def mostra(self, r: Result) -> bool:
        """Entra na lista da tela: as que interessam e, na busca por produto com um gateway, também as outras lojas
        com o gateway (sem o >> na frente): o produto é a prioridade, mas elas também são prospects."""
        return self.interessa(r) or (self.produto is not None and not self.todos and r.usa_alvo != "nao")

    def linha(self, r: Result):
        a = self.a
        if not self.mostra(r):
            if not r._reaproveitado or r._conferido:  # lido agora: entra na conta da linha de 30 em 30 min
                self._lido[0] += 1
                if r.loja_virtual == "sim":
                    self._lido[1] += 1
                    self._lido[2] += tem_gateway(r) if self.todos else r.usa_alvo != "nao"
            return
        marca = "  >>" if self.interessa(r) else "    "
        prod = ""
        if self.produto is not None:
            nome = self.produto.nome
            prod = {"sim": f"  — vende {nome}", "provavel": f"  — talvez venda {nome}", "nao": f"  — sem {nome}",
                    "nao_verificado": f"  — não deu para conferir se vende {nome}"}.get(r.vende_produto, "")
        if self.todos:
            texto = f"{marca} {r.site}{prod}  | {r.gateways or 'gateway não identificado'}"
        else:
            achou = ACHOU.get(r.usa_alvo, "")
            onde = "" if self.nicho is None else ("  [nicho]" if r.nicho else "  [outro nicho]")
            texto = f"{marca} {a.alvo.upper()} {achou}: {r.site}{onde}{_onde_o_alvo(r, a.alvo)}{prod}"
        if r._reaproveitado:  # de uma varredura anterior: não foi lido agora (ou só a página inicial)
            agora = ""
            if r._conferido and r._conferir:
                agora = f"; {' e '.join(r._conferir)} conferido{'s' if len(r._conferir) > 1 else ''} agora"
            texto += f"  [lido em {data_br(r._lido_em)}{agora}]"
        self.console.linha(texto)
        self._desde, self._lido = time.monotonic(), [0, 0, 0]

    def anteriores(self, reuso: list[Result]):
        """As lojas de varreduras anteriores, no começo: as que interessam, uma por linha; as outras lojas com o
        gateway (busca por produto) numa linha só, para não esconder as do produto. Todas vão para a planilha."""
        outras = 0
        for r in reuso:
            if self.interessa(r):
                self.linha(r)
            elif self.mostra(r):
                outras += 1
        if outras:
            from .compilar import _nome_aba
            self.console.linha(f"  … e mais {outras} com {self.a.alvo} de varreduras anteriores, sem "
                               f"{self.produto.nome}: estão na planilha (aba \"{_nome_aba(self.a.alvo)}\")")

    def _pulso(self, segundos: float) -> str:
        """Ex.: '  … 21:40  30 min sem loja nova para a lista: 6010 sites lidos, 2150 lojas (nenhuma com Getnet)'."""
        sites, lojas, com = self._lido
        alvo = "gateway identificado" if self.todos else self.a.alvo
        if self.produto is not None and not self.todos:
            detalhe = f"{com} com {alvo}, nenhuma vende {self.produto.nome}" if com else f"nenhuma com {alvo}"
        elif self.produto is not None:
            detalhe = f"nenhuma vende {self.produto.nome}"
        else:
            detalhe = f"nenhuma com {alvo}" + (" no nicho" if self.todos and self.nicho is not None else "")
        return (f"  … {time.strftime('%H:%M')}  {round(segundos / 60)} min sem loja nova para a lista: "
                f"{sites} {'site lido' if sites == 1 else 'sites lidos'}, {lojas} loja{'' if lojas == 1 else 's'} "
                f"({detalhe})")

    def _novas(self) -> str:
        """' (1 nova)': quantas das que interessam foram achadas agora (quando há outras de antes)."""
        n = self._n_novas
        return f" ({n} nova{'s' if n != 1 else ''})" if self._n_interessa != n else ""

    def contador(self, rotulo: str, i: int, n: int, results: list[Result] | None = None, extra: str = ""):
        a = self.a
        agora = time.monotonic()
        if self._lido[0] and agora - self._desde >= self.PULSO:
            self.console.linha(self._pulso(agora - self._desde))
            self._desde, self._lido = agora, [0, 0, 0]
        partes = [extra] if extra else []
        if not self.todos:
            partes.append(f"{a.alvo} conf.: {self._n['sim']}  inst.: {self._n['instalado']}  "
                          f"selo: {self._n['selo']}  prov.: {self._n['provavel']}")
            if self.produto is None and self._novas():
                partes.append(f"novas: {self._n_novas}")
        elif self.produto is None:
            partes.append("lojas com gateway identificado" + (" no nicho" if self.nicho is not None else "")
                          + f": {self._n_interessa}{self._novas()}")
        if self.produto is not None:
            partes.append(f"com {self.produto.nome}"
                          + ("" if self.todos else f" e {a.alvo}")
                          + f": {self._n_interessa}{self._novas()}")
        texto = f"  {rotulo} {i}/{n}  |  " + "  |  ".join(partes)
        if len(texto) >= _largura_tela():  # não cabe na janela: sem os espaços duplos, antes de cortar o fim
            texto = f"  {rotulo} {i}/{n} | " + " | ".join(" ".join(p.split()) for p in partes)
        self.console.progresso(texto, forcar=i >= n)


def main(argv=None, ao_salvar=None, anteriores: list[Result] | None = None):
    """ao_salvar: função chamada a cada salvamento parcial (o assistente usa para atualizar a planilha).
    anteriores: leituras de varreduras anteriores que entram na lista sem ler o site de novo (ver reaproveitar;
    o assistente separa elas antes de perguntar quantos sites verificar). Dessas, a saída grava só as que entram
    na planilha (ver vai_para_a_planilha)."""
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("entradas", nargs="+", help="URLs/domínios ou arquivos .txt com um site por linha")
    ap.add_argument("-o", "--saida", default="resultados/prospeccao", help="prefixo dos arquivos de saída")
    ap.add_argument("-w", "--workers", type=int, default=16, help="processos em paralelo")
    ap.add_argument("--alvo", default="todos",
                    help=f"gateway procurado: {', '.join(S.GATEWAYS)} ou todos (padrão: mostra o gateway de cada loja)")
    ap.add_argument("--nicho", help="nicho pré-definido (ex.: suplementos, cosmeticos, moda, pet) ou "
                                   "palavras separadas por vírgula (ex.: 'whey,creatina,vitamina')")
    ap.add_argument("--produto", help="palavra-chave do produto que a loja vende (ex.: 'monitor' ou "
                                     "'monitor, cadeira gamer')")
    ap.add_argument("--produto-quando", choices=("alvo", "todos"), default=None,
                    help="conferir o produto só nas lojas com o gateway-alvo (padrão) ou em todas")
    ap.add_argument("--so-lojas", action="store_true", help="só aprofunda sites que parecem loja virtual")
    ap.add_argument("--so-alvo", action="store_true",
                    help="na saída, manter só quem usa o gateway-alvo (sim/instalado/selo/provavel)")
    ap.add_argument("--tela-so-alvo", action="store_true",
                    help="na tela, mostra só o progresso e as lojas que usam o gateway-alvo")
    ap.add_argument("--so-nicho", action="store_true", help="na saída, manter só sites do nicho")
    ap.add_argument("--timeout", type=int, default=TIMEOUT)
    ap.add_argument("--proxy", help="proxy próprio, ex.: http://usuario:senha@host:porta (também lê HTTPS_PROXY)")
    ap.add_argument("--formatos", default="csv,xlsx,json", help="arquivos gerados (ex.: json)")
    ap.add_argument("--sem-repetir", action="store_true",
                    help="não faz a 2ª tentativa (mais devagar) nos sites que falharam ou recusaram")
    ap.add_argument("--navegador", action="store_true",
                    help="no fim, abre no Edge/Chrome os sites que continuaram recusando (precisa de Playwright)")
    ap.add_argument("--navegador-oculto", action="store_true", help="navegador sem janela (não pede sua ajuda)")
    ap.add_argument("--navegador-abas", type=int, default=4,
                    help="quantos sites o navegador abre ao mesmo tempo, cada um numa aba (padrão 4)")
    ap.add_argument("--navegador-espera", type=int, default=90,
                    help="segundos esperando você clicar numa verificação \"não sou robô\" (0 = não pedir)")
    ap.add_argument("--reaproveitar", type=int, nargs="?", const=180, default=None, metavar="DIAS",
                    help="sites já classificados nas varreduras dos últimos DIAS dias (padrão 180, pastas de "
                         "resultados/) entram na saída sem ler de novo")
    a = ap.parse_args(argv)
    formatos = tuple(x.strip() for x in a.formatos.split(",") if x.strip())
    todos = a.alvo.lower() in TODOS
    if todos:
        a.alvo = "todos"
    elif a.alvo not in S.GATEWAYS:
        ap.error(f"--alvo deve ser um de: {', '.join(S.GATEWAYS)} ou todos")
    nicho = NichoMatcher.from_arg(a.nicho) if a.nicho else None
    produto = Produto(a.produto) if a.produto else None
    quando = a.produto_quando or ("todos" if todos else "alvo")
    tela = Tela(a, nicho, produto)

    uniq = read_sites(a.entradas)
    reuso = list(anteriores or [])
    if a.reaproveitar:
        linhas = D.classificados({D.host(s) for s in uniq}, dias=a.reaproveitar)
        for s in uniq:
            linha = linhas.get(D.host(s))
            r = reaproveitar(linha, a.alvo, nicho, produto, quando, a.so_lojas) if linha else None
            if r is not None:
                reuso.append(r)
        del linhas
    # leituras em que falta só conferir o produto ou o nicho: o site fica na fila, mas a varredura lê só a
    # página inicial e a busca da loja (conferir_site)
    conferir = {D.host(r.site): r for r in reuso if r._conferir}
    reuso = [r for r in reuso if not r._conferir]
    if reuso:
        ja = {D.host(r.site) for r in reuso}
        uniq = [s for s in uniq if D.host(s) not in ja]
    extra = (f", nicho: {a.nicho}" if a.nicho else "") + (f", produto: {produto.texto}" if produto else "")
    print(f"Verificando {len(uniq)} sites (gateway: {a.alvo}{extra})…", file=sys.stderr)
    if conferir:
        n_conf = sum(D.host(s) in conferir for s in uniq)
        print(f"  Desses, {n_conf} já classificados em que falta só conferir {o_que_conferir(conferir.values(), produto)}"
              " (só a página inicial e a busca da loja)", file=sys.stderr)
    results: list[Result] = []
    pos: dict[str, int] = {}
    if reuso:
        print(f"Já classificados em varreduras anteriores (entram na lista sem ler de novo): {len(reuso)}",
              file=sys.stderr)
        for r in reuso:
            pos[r.site] = len(results)
            results.append(r)
            tela.conta(r)
        if a.tela_so_alvo:
            tela.anteriores(reuso)
        tela.contador("Verificados", 0, len(uniq))

    # Assistente: dos reaproveitados, só os que entram na planilha são gravados de novo; os outros continuam no
    # arquivo da varredura em que foram lidos (cada varredura de uma lista enorme não copia a lista inteira). Se a
    # varredura anterior está na mesma pasta (a mesma busca no mesmo dia), o arquivo dela fica guardado ao lado.
    # Na linha de comando (--reaproveitar) a saída tem todos.
    # (os conferidos agora são gravados sempre: o produto ou o nicho conferido serve para a próxima varredura)
    gravar = None
    if anteriores and guarda_anterior(Path(a.saida + ".json")):
        gravar = lambda r: not r._reaproveitado or r._conferido or vai_para_a_planilha(r, todos)  # noqa: E731

    def salva_ja():
        # chamado se você fechar a janela (X) ou apertar Ctrl+C: grava o que já foi lido até este instante.
        # Fora os sites que nem chegaram a ser lidos (os processos da varredura morrem junto com a janela).
        lidos = [r for r in list(results) if not r.status.startswith(ARTEFATOS_DE_PARADA)]
        if lidos:
            write_outputs(lidos, a.saida, ("json",), gravar)

    AF.guardar("varredura", salva_ja)

    def substitui(novos: list[Result]):
        for r in novos:
            k = pos.get(r.site)
            if k is not None:
                tela.conta(results[k], -1)
                results[k] = _melhor(r, results[k])
                tela.conta(results[k])

    def recebe(r: Result, i: int, n: int, rotulo: str = "Verificados", extra: str = ""):
        if a.tela_so_alvo:
            tela.linha(r)
            tela.contador(rotulo, i, n, results, extra)
        else:
            flag = {"sim": f"{a.alvo} ✔", "instalado": f"{a.alvo} inst.", "selo": f"{a.alvo} selo",
                    "provavel": f"{a.alvo} ?"}.get(r.usa_alvo, "")
            nflag = "[nicho]" if r.nicho else ("[produto]" if r.vende_produto in ("sim", "provavel") else "")
            tela.console.linha(f"[{i}/{n}] {r.status:<18} {flag:<10} {nflag:<9} {r.site}  {r.gateways}")

    def varre(sites: list[str], workers: int, timeout: int, rotulo: str) -> list[Result]:
        ex = ProcessPoolExecutor(max_workers=workers, initializer=_ignora_ctrl_c)
        try:
            novos = _varre(ex, sites, timeout, rotulo)
        except BaseException:  # Ctrl+C ou janela fechando: não espera os sites que faltam
            ex.shutdown(wait=False, cancel_futures=True)
            for proc in list((getattr(ex, "_processes", None) or {}).values()):
                try:
                    proc.terminate()
                except Exception:
                    pass
            raise
        ex.shutdown(wait=True)
        return novos

    def _varre(ex, sites: list[str], timeout: int, rotulo: str) -> list[Result]:
        novos: list[Result] = []
        lidos = 0
        salvo_em, pode_salvar = 0, 0.0  # último salvamento parcial (nº do site) e quando pode salvar de novo
        def tarefa(s: str):
            anterior = conferir.get(D.host(s)) if conferir and rotulo == "Verificados" else None
            if anterior is not None:  # já classificado: só confere o produto ou o nicho na página inicial
                return ex.submit(conferir_site, anterior, a.alvo, nicho, timeout, a.proxy, produto, quando)
            return ex.submit(scan_site, s, a.alvo, a.so_lojas, nicho, timeout, a.proxy, produto, quando)

        futs = {tarefa(s): s for s in sites}
        for i, fut in enumerate(as_completed(futs), 1):
            try:
                r = fut.result()
            except Exception as e:  # nunca derruba a varredura por causa de um site
                anterior = conferir.get(D.host(futs[fut])) if conferir and rotulo == "Verificados" else None
                if anterior is not None:  # a leitura anterior continua valendo
                    anterior._conferido = True
                    r = _nao_conferiu(anterior, f"erro {type(e).__name__}")
                else:
                    r = Result(site=futs[fut], status=f"erro: {type(e).__name__}", alvo=a.alvo)
            novos.append(r)
            if rotulo == "Verificados":
                pos[r.site] = len(results)
                results.append(r)
                tela.conta(r)
            else:
                if r.status == "ok":
                    r.observacao = r.observacao or "lido na 2ª tentativa"
                    lidos += 1
                substitui([r])
            recebe(r, i, len(sites), rotulo, "" if rotulo == "Verificados" else f"lidos agora: {lidos}")
            # salva parcial em varreduras longas: a cada 500 sites, mas sem gastar mais de ~5% do tempo salvando
            # (numa lista de centenas de milhares de sites, cada gravação demora)
            if rotulo == "Verificados" and i - salvo_em >= 500 and time.monotonic() >= pode_salvar:
                t0 = time.monotonic()
                write_outputs(results, a.saida, formatos, gravar)
                if ao_salvar:
                    ao_salvar()
                salvo_em, pode_salvar = i, time.monotonic() + 19 * (time.monotonic() - t0)
        return novos

    varre(uniq, a.workers, a.timeout, "Verificados")

    # 2ª tentativa: mais devagar (bloqueio por excesso de velocidade, site lento, limite momentâneo).
    # Com o navegador ligado, quem recusou o robô vai direto para ele: insistir com o robô quase nunca adianta.
    lidos_agora = [r for r in results if not r._reaproveitado]  # as leituras de antes não se repetem
    falhas = [r.site for r in lidos_agora if vale_repetir(r, a.navegador)]
    if (falhas and not a.sem_repetir) or (a.navegador and any(r.status.startswith(PARA_O_NAVEGADOR)
                                                                for r in lidos_agora)):
        tela.console.separa()
        for linha in [""] + resumo_falhas(lidos_agora):  # o motivo de cada falha, antes de tentar de novo
            print(linha, file=sys.stderr)
    if falhas and not a.sem_repetir:
        quem = "que falharam" if a.navegador else "que falharam ou recusaram"
        print(f"\n2ª tentativa, mais devagar, para {len(falhas)} sites {quem}…", file=sys.stderr, flush=True)
        novos = varre(falhas, max(2, min(12, a.workers // 2)), max(a.timeout, 25), "2ª tentativa")
        tela.console.separa()
        print(f"\n  2ª tentativa: {sum(r.status == 'ok' for r in novos)} de {len(falhas)} lidos.", file=sys.stderr)
        write_outputs(results, a.saida, formatos, gravar)
        if ao_salvar:
            ao_salvar()

    # Navegador: os que continuam recusando abrem no Edge/Chrome (você clica se o site pedir)
    ordem = {normalize(s): i for i, s in enumerate(uniq)}  # os mais acessados primeiro, como na lista
    bloqueados = sorted((r.site for r in results if r.status.startswith(PARA_O_NAVEGADOR) and not r._reaproveitado),
                        key=lambda s: ordem.get(s, len(ordem)))
    if a.navegador and bloqueados:
        from . import navegador as NV

        tela.console.separa()
        minutos = max(1, round(len(bloqueados) / (3 * max(1, a.navegador_abas))))  # ~3 sites/min por aba
        tempo = f"{minutos} min" if minutos < 60 else f"{minutos // 60} h {minutos % 60:02d} min"
        print(f"\n\nAbrindo no navegador {len(bloqueados)} sites que recusaram o robô ou demoraram demais "
              f"({a.navegador_abas} por vez, ~{tempo}). Pode fechar a janela do navegador para parar: o que já "
              "foi lido fica salvo.", file=sys.stderr, flush=True)
        if not a.navegador_oculto and a.navegador_espera > 0:
            print("  Se um site pedir \"Confirme que é humano\", clique na caixa na janela do navegador.\n"
                  "  Para pular um site, aperte Enter aqui.", file=sys.stderr, flush=True)
        elif not a.navegador_oculto:
            print("  O navegador trabalha sozinho: não precisa clicar em nada. Os sites que pedirem a verificação\n"
                  "  \"não sou robô\" ficam separados (dá para clicar neles depois, se quiser).",
                  file=sys.stderr, flush=True)
        if not NV.instalar():
            print("  Não consegui instalar o componente do navegador (Playwright). Esses sites ficam em "
                  "\"Verificar manualmente\".", file=sys.stderr)
        else:
            def pelo_navegador(i, n, r):
                substitui([r])
                recebe(r, i, n, "Navegador")

            try:
                novos = NV.reler(bloqueados, a.alvo, nicho, produto, quando, visivel=not a.navegador_oculto,
                                 espera_humano=a.navegador_espera, so_lojas=a.so_lojas, ao_resultado=pelo_navegador,
                                 abas=a.navegador_abas)
                tela.console.separa()
                print(f"\n  Navegador: {sum(r.status == 'ok' for r in novos)} de {len(bloqueados)} lidos.",
                      file=sys.stderr)
            except NV.SemNavegador as e:
                print(f"  Navegador indisponível: {e}. Esses sites ficam em \"Verificar manualmente\".",
                      file=sys.stderr)
            except KeyboardInterrupt:
                tela.console.separa()
                print("\n  Navegador interrompido; salvando o que já foi lido.", file=sys.stderr)

    tela.console.fim()
    falhas_txt = resumo_falhas([r for r in results if not r._reaproveitado])
    if a.so_alvo and not todos:
        results = [r for r in results if r.usa_alvo != "nao" or r.status.startswith(REPETIR)]
    if a.so_nicho:
        results = [r for r in results if r.nicho]
    write_outputs(results, a.saida, formatos, gravar)
    AF.soltar("varredura")  # gravado de vez
    n = sum(r.usa_alvo == "sim" for r in results)
    n_inst = sum(r.usa_alvo == "instalado" for r in results)
    n_selo = sum(r.usa_alvo == "selo" for r in results)
    so_inst = sum("(instalado)" in r.gateways and "(confirmado)" not in r.gateways for r in results)
    so_selo = sum(tem_gateway(r) and "(confirmado)" not in r.gateways and "(instalado)" not in r.gateways
                  for r in results)
    resumo = (f"{n} lojas com {a.alvo} confirmada"
              + (f", {n_inst} com {a.alvo} instalada (sem ver o checkout)" if n_inst else "")
              + (f", {n_selo} só com o selo" if n_selo else "") if not todos else
              f"{len(results)} sites, {sum('(confirmado)' in r.gateways for r in results)} com gateway confirmado"
              + (f", {so_inst} com gateway só instalado" if so_inst else "")
              + (f", {so_selo} só com selo" if so_selo else ""))
    if produto is not None:
        resumo += f"; {sum(tela.interessa(r) for r in results)} vendem {produto.nome}"
    if reuso:
        resumo += f"; reaproveitados de varreduras anteriores, sem ler de novo: {len(reuso)}"
    conferidos = sum(r._conferido for r in results)
    if conferidos:
        resumo += f"; já classificados, conferidos só na página inicial: {conferidos}"
    if a.tela_so_alvo:
        print(f"\n\nConcluído: {resumo}.", file=sys.stderr)
    else:
        arquivos = " / ".join(f"{a.saida}.{ext}" for ext in formatos)
        print(f"\nPronto: {resumo}. Arquivos: {arquivos}", file=sys.stderr)
    for linha in falhas_txt:
        print(linha, file=sys.stderr)


if __name__ == "__main__":
    main()
