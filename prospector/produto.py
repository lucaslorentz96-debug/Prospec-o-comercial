"""Busca por produto: confere se a loja vende um produto (ex.: "monitor") sem baixar o catálogo inteiro.

Ordem (para na primeira prova):
  1) links e textos das páginas que o robô já leu (vitrine, menu "Monitores", página de produto);
  2) lojas WooCommerce: a busca da API pública da própria loja (/wp-json/wc/store/v1/products?search=…);
  3) o mapa do site (sitemap.xml indicado no robots.txt): categorias e endereços/nomes dos produtos;
  4) sem mapa do site (ou mapa grande demais): a caixa de busca da loja, se o robots.txt permitir.

Respeita o robots.txt. A página de busca de muitas lojas é proibida para robôs (Nuvemshop, Magazord, Magento),
por isso o caminho principal é o sitemap, que existe justamente para robôs.

Palavras: "monitor" também acha "monitores", "Monitor Gamer", "/monitor-lg-24-ips"; várias palavras-chave
separadas por vírgula ("monitor, cadeira gamer") valem qualquer uma delas. Itens PARA o produto não contam
("suporte para monitor", "bicicleta com monitor"), e palavras com "-" na frente tiram outros sentidos da palavra
("monitor -pressao -cardiaco" ignora "Monitor de Pressão" e "Monitor Cardíaco").
"""
from __future__ import annotations

import gzip
import html as htmlmod
import re
import unicodedata
import zlib
from urllib.parse import quote, unquote, urlencode, urljoin, urlparse

import requests

SEP = r"[^a-z0-9]{1,3}"  # entre palavras: espaço, hífen, sublinhado, barra…


def fold(s: str) -> str:
    """minúsculas e sem acento: 'Pré-Treino' → 'pre-treino'."""
    s = unicodedata.normalize("NFKD", (s or "").lower())
    return "".join(c for c in s if not unicodedata.combining(c))


def _variantes(w: str) -> str:
    """Singular e plural em português: monitor/monitores, cadeira/cadeiras, colchão/colchões, anel/anéis."""
    bases = {w}
    if w.endswith(("oes", "aes")) and len(w) > 4:
        bases.add(w[:-3] + "ao")
    elif w.endswith("ais") and len(w) > 4:
        bases.add(w[:-3] + "al")
    elif w.endswith("eis") and len(w) > 4:
        bases.add(w[:-3] + "el")
    elif w.endswith("ns") and len(w) > 3:
        bases.add(w[:-2] + "m")
    elif w.endswith(("res", "zes")) and len(w) > 4:
        bases.add(w[:-2])
    elif w.endswith("s") and len(w) > 3:
        bases.add(w[:-1])
    pats = set()
    for b in bases:
        if b.endswith("ao") and len(b) >= 3:
            pats.add(re.escape(b[:-2]) + "(?:ao|oes|aes|aos)")
        elif b.endswith("al") and len(b) >= 3:
            pats.add(re.escape(b[:-2]) + "(?:al|ais)")
        elif b.endswith("el") and len(b) >= 3:
            pats.add(re.escape(b[:-2]) + "(?:el|eis)")
        elif b.endswith("m") and len(b) > 2:
            pats.add(re.escape(b[:-1]) + "(?:m|ns)")
        elif b[-1] == "r":  # monitor/monitores, gamer/gamers
            pats.add(re.escape(b) + "(?:es|s)?")
        elif b[-1] in "zs":
            pats.add(re.escape(b) + "(?:es)?")
        elif b[-1].isdigit():
            pats.add(re.escape(b))
        else:
            pats.add(re.escape(b) + "s?")
    return "(?:" + "|".join(sorted(pats)) + ")"


def _variantes_fora(w: str) -> str:
    """Palavra a excluir: também no feminino/masculino (cardiaco → cardiaca), para tirar o sentido todo."""
    pats = [_variantes(w)]
    if len(w) > 3 and w[-1] in "oa":
        pats.append(_variantes(w[:-1] + ("a" if w[-1] == "o" else "o")))
    return "(?:" + "|".join(pats) + ")"


# Item PARA o produto, não o produto: "suporte para monitor", "luminária p/ monitor", "bicicleta com monitor",
# "fone de ouvido monitor", "suporte para TV e monitor". Vale a palavra logo antes do produto ou a anterior a
# ela (pulando um "e"/"ou").
_PREPOSICOES = r"para|pra|p|com|de|do|da|dos|das|no|na|nos|nas|em"  # "p" = "p/" num endereço (suporte-p-monitor)
_ACESSORIOS = (r"suportes?|bases?|bracos?|luminarias?|cabos?|capas?|peliculas?|adaptador(?:es)?|protetor(?:es)?|"
               r"cases?|organizador(?:es)?|limpador(?:es)?")
_ANTES = re.compile(rf"(?:(?<![a-z0-9])(?:{_PREPOSICOES}|{_ACESSORIOS})(?:[^a-z0-9]{{1,3}}[a-z0-9]+)?"
                    rf"(?:[^a-z0-9]{{1,3}}(?:e|ou))?[^a-z0-9]{{1,3}}|(?<![a-z0-9])[cp]/[^a-z0-9]{{0,2}})$")


class Produto:
    """Palavras-chave do produto. Ex.: Produto("monitor, cadeira gamer") ou Produto("monitor -pressao")."""

    def __init__(self, termos: str):
        termos = re.sub(r"(^|\s)-\s+(?=\w)", r"\1-", termos or "")  # "monitor - pressao" = "monitor -pressao"
        self.texto = ", ".join(re.sub(r"\s+", " ", t).strip() for t in re.split(r"[,;]", termos) if t.strip())
        self.termos, fora = [], []
        for t in self.texto.split(","):
            positivas = [w for w in t.split() if not w.startswith("-")]
            fora += [w[1:] for w in t.split() if w.startswith("-") and len(w) > 1]
            if positivas:
                self.termos.append(" ".join(positivas))
        self.nome = ", ".join(self.termos)  # para abas e mensagens: "monitor" (sem as palavras com "-")
        partes = []
        for t in self.termos:
            palavras = re.findall(r"[a-z0-9]+", fold(t))
            if palavras:
                partes.append(SEP.join(_variantes(p) for p in palavras))
        if not partes:
            raise ValueError("palavra-chave vazia")
        self.rx = re.compile(r"(?<![a-z0-9])(?:" + "|".join(partes) + r")(?![a-z0-9])")
        palavras_fora = sorted({w for f in fora for w in re.findall(r"[a-z0-9]+", fold(f))})
        self.fora = palavras_fora
        self.rx_fora = (re.compile(r"(?<![a-z0-9])(?:" + "|".join(_variantes_fora(w) for w in palavras_fora)
                                   + r")(?![a-z0-9])") if palavras_fora else None)
        self.dom_termos = sorted({"".join(re.findall(r"[a-z0-9]+", fold(t))) for t in self.termos} - {""})

    def __repr__(self) -> str:
        return f"Produto({self.texto!r})"

    def acha(self, s: str) -> bool:
        """A palavra aparece (e nenhuma das palavras com "-" na frente)."""
        if not s:
            return False
        s = fold(s)
        return bool(self.rx.search(s)) and not (self.rx_fora and self.rx_fora.search(s))

    def principal(self, s: str) -> bool:
        """Nome/endereço de um produto: ele é o produto procurado, não um item para ele."""
        if not self.acha(s):
            return False
        s = fold(s)
        return any(not _ANTES.search(s[max(0, m.start() - 40):m.start()]) for m in self.rx.finditer(s))

    def conta(self, s: str) -> int:
        return len(self.rx.findall(fold(s))) if s else 0

    def match_domain(self, dominio: str) -> list[str]:
        """Para ordenar a lista de sites: 'lojademonitores.com.br' vem antes."""
        d = fold(dominio).replace("-", "")
        return [t for t in self.dom_termos if len(t) >= 4 and t in d]


def nome_do_endereco(url: str) -> str:
    """'/produtos/monitor-gamer-lg-24-1827/' → 'monitor gamer lg 24'."""
    caminho = unquote(urlparse(url).path).rstrip("/")
    partes = [p for p in caminho.split("/") if p and p not in ("p", "produto", "produtos", "product", "products",
                                                                "product-page", "item")]
    ultimo = partes[-1] if partes else caminho
    ultimo = re.sub(r"\.(html?|php|aspx?)$", "", ultimo)
    ultimo = re.sub(r"(?:[-_](?:\d{3,}|p\d+))+$", "", ultimo)  # -1827, -p123
    return re.sub(r"[-_+]+", " ", ultimo).strip()[:80]


def _nome_curto(texto: str, url: str) -> str:
    t = re.sub(r"\s+", " ", texto or "").strip()
    t = re.split(r"\s(?:R\$|por\s+R\$|\d+\s?x\s)", t)[0].strip(" -|")
    if not t or len(t) > 90:
        t = nome_do_endereco(url)
    return t[:80]


# ---------------------------------------------------------------- 1) páginas já lidas

_NAO_PRODUTO = re.compile(r"busca|search|[?&](?:q|s|ft|palavra\w*|buscapor|termo|query)=|/blog/|/tag/|/noticias?/",
                          re.I)


def _links(soup, page_url: str, prod: Produto, ja: list[tuple[str, str]], maximo: int = 8) -> list[tuple[str, str]]:
    """Links do próprio site cujo texto ou endereço tem o produto (vitrine, menu, categoria, resultado de busca)."""
    host = urlparse(page_url).netloc.lower().removeprefix("www.")
    vistos = {u for _, u in ja}
    novos: list[tuple[str, str]] = []
    for a in soup.find_all("a", href=True):
        if len(ja) + len(novos) >= maximo:
            break
        href = urljoin(page_url, a["href"]).split("#")[0]
        p = urlparse(href)
        if p.scheme not in ("http", "https") or p.netloc.lower().removeprefix("www.") != host or href in vistos:
            continue
        if _NAO_PRODUTO.search(href):
            continue
        texto = a.get_text(" ", strip=True)[:200] or a.get("title") or ""
        if prod.principal(f"{texto} {unquote(p.path)}"):
            novos.append((_nome_curto(texto, href), href))
            vistos.add(href)
    return novos


_CAMPO_BUSCA = re.compile(r"^(?:q|s|busca|buscapor|search|query|palavra|palavra_busca|palavras?chave|ft|term|termo|"
                          r"keyword|keywords|k|pesquisa|pesquisar|search_query|text|texto|nome|produto)$", re.I)


def formulario_busca(soup, page_url: str):
    """(endereço, campo, outros campos) da caixa de busca da loja, se ela funcionar sem JavaScript (GET)."""
    host = urlparse(page_url).netloc.lower().removeprefix("www.")
    for form in soup.find_all("form"):
        if (form.get("method") or "get").lower() != "get":
            continue
        campo = None
        extras = []
        for i in form.find_all("input"):
            nome, tipo = i.get("name"), (i.get("type") or "text").lower()
            if not nome:
                continue
            if tipo == "hidden":
                extras.append((nome, i.get("value") or ""))
            elif campo is None and tipo in ("text", "search") and (tipo == "search" or _CAMPO_BUSCA.match(nome)):
                campo = nome
        if not campo:
            continue
        acao = urljoin(page_url, form.get("action") or page_url)
        if urlparse(acao).netloc.lower().removeprefix("www.") != host:
            continue
        return acao.split("#")[0], campo, extras[:6]
    return None


def nas_paginas(soup, page_url: str, prod: Produto, res) -> None:
    res._prod_links += _links(soup, page_url, prod, res._prod_links)
    if res._busca_form is None:
        res._busca_form = formulario_busca(soup, page_url) or ()


def no_texto(texto: str, prod: Produto, res) -> None:
    res._prod_txt += prod.conta(texto[:200_000])


# ---------------------------------------------------------------- 2) busca da API do WooCommerce


def busca_woocommerce(f, base: str, prod: Produto) -> list[tuple[str, str]] | None:
    """None = a API não respondeu; [] = respondeu e nenhum produto tem a palavra no nome."""
    achados: list[tuple[str, str]] = []
    respondeu = False
    for termo in prod.termos[:3]:
        url = f"{base}/wp-json/wc/store/v1/products?search={quote(termo)}&per_page=20"
        try:
            r = f.get(url, max_bytes=2_000_000)
            dados = r.json() if r.status_code == 200 else None
        except (PermissionError, requests.RequestException, ValueError):
            continue
        if not isinstance(dados, list):
            continue
        respondeu = True
        for p in dados:
            if not isinstance(p, dict):
                continue
            nome = htmlmod.unescape(re.sub(r"<[^>]+>", "", str(p.get("name") or "")))
            link = str(p.get("permalink") or "")
            if prod.principal(f"{nome} {unquote(urlparse(link).path)}") and link not in {u for _, u in achados}:
                achados.append((nome[:80] or nome_do_endereco(link), link))
    return achados if respondeu else None


# ---------------------------------------------------------------- 3) mapa do site (sitemap)

_PULA = re.compile(r"blog|post|/page|pages?[-_]|pagina|[-_/]tags?[-_.]|product_tag|brand|marca|image|video|author|"
                   r"autor|user|institucional|landing|agentic|noticia|news|faq|lojas?-fisica", re.I)
_PRODUTOS = re.compile(r"produ|product|[-_/]prod[-_.]|[-_/]items?[-_.]|sku", re.I)
_CATEGORIAS = re.compile(r"categor|collection|cole[cç]|depart|[-_/]cat[-_.]|segment|secao|taxonom|product_cat", re.I)
_LOC = re.compile(r"<(?:\w+:)?loc>\s*(?:<!\[CDATA\[)?\s*([^<\s\]]+)", re.I)
_URL = re.compile(r"<(?:\w+:)?url\b[^>]*>(.*?)</(?:\w+:)?url>", re.I | re.S)
_IMG_TITULO = re.compile(r"<image:title>\s*(?:<!\[CDATA\[)?([^<\]]{1,200})", re.I)


def _corpo(r) -> str:
    raw = r.content or b""
    if raw[:2] == b"\x1f\x8b":  # sitemap.xml.gz
        try:
            raw = zlib.decompressobj(16 + zlib.MAX_WBITS).decompress(raw, 40_000_000)
        except (zlib.error, OSError, EOFError):
            try:
                raw = gzip.decompress(raw)
            except (OSError, EOFError):
                return ""
    return raw.decode("utf-8", errors="replace")


def sitemaps_iniciais(f, base: str) -> list[str]:
    rp = getattr(f, "robots", {}).get(base)
    lista = []
    try:
        lista = list(rp.site_maps() or []) if rp is not None else []
    except AttributeError:
        lista = []
    lista = [htmlmod.unescape(u.strip()) for u in lista if u.strip().startswith("http")]
    return lista[:6] or [base + "/sitemap.xml"]


def no_sitemap(f, base: str, prod: Produto, max_arquivos: int = 8,
               max_bytes: int = 15_000_000) -> tuple[list[tuple[str, str]], int, bool] | None:
    """Procura o produto nas categorias e nos produtos do mapa do site.

    Retorna (achados, endereços conferidos, conferiu_tudo) ou None se não há sitemap legível.
    """
    fila = sitemaps_iniciais(f, base)
    vistos: set[str] = set()
    achados: list[tuple[str, str]] = []
    conferidos = arquivos = lidos = 0
    algum = False
    while fila and arquivos < max_arquivos and lidos < max_bytes and len(achados) < 10:
        u = fila.pop(0)
        if u in vistos:
            continue
        vistos.add(u)
        try:
            r = f.get(u, max_bytes=6_000_000)
        except (PermissionError, requests.RequestException):
            continue
        if r.status_code >= 400:
            continue
        t = _corpo(r)
        arquivos += 1
        lidos += len(r.content or b"")
        cabeca = t[:3000].lower()
        if "<sitemapindex" in cabeca or ("<sitemap>" in cabeca and "<url>" not in cabeca):
            filhos = [htmlmod.unescape(x) for x in _LOC.findall(t)]
            filhos = [urljoin(u, x) for x in filhos if x not in vistos]
            cats = [x for x in filhos if _CATEGORIAS.search(x)]
            prods = [x for x in filhos if _PRODUTOS.search(x) and x not in cats and not _PULA.search(x)]
            outros = [x for x in filhos if x not in cats and x not in prods and not _PULA.search(x)]
            fila = cats + prods + (outros if not prods else []) + fila
            continue
        if "<urlset" not in cabeca and "<url" not in cabeca:
            continue
        algum = True
        blocos = _URL.findall(t) or _LOC.findall(t)
        for b in blocos:
            m = _LOC.search(b) if "<" in b else None
            loc = htmlmod.unescape(m.group(1) if m else b.strip())
            titulo = ""
            if "<image:title" in b:
                mt = _IMG_TITULO.search(b)
                titulo = htmlmod.unescape(mt.group(1)) if mt else ""
            conferidos += 1
            if prod.principal(f"{unquote(urlparse(loc).path)} {titulo}"):
                if loc not in {x for _, x in achados}:
                    achados.append((titulo[:80] or nome_do_endereco(loc), loc))
                if len(achados) >= 10:
                    break
    if not algum and not achados:
        return None
    tudo = not fila and lidos < max_bytes
    return achados, conferidos, tudo


# ---------------------------------------------------------------- 4) caixa de busca da loja


def _decodifica(r) -> str:
    raw = r.content or b""
    for enc in ("utf-8", "cp1252"):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            continue
    return raw.decode("utf-8", errors="replace")


def na_busca(f, form, prod: Produto) -> list[tuple[str, str]] | None:
    """Resultados da busca da loja. None = proibida no robots.txt ou não respondeu; [] = nada encontrado."""
    from bs4 import BeautifulSoup

    acao, campo, extras = form
    achados: list[tuple[str, str]] = []
    respondeu = False
    for termo in prod.termos[:2]:
        params = dict(extras)
        params[campo] = termo
        url = acao + ("&" if "?" in acao else "?") + urlencode(params)
        try:
            r = f.get(url, max_bytes=3_000_000)
        except (PermissionError, requests.RequestException):
            return None
        if r.status_code >= 400:
            continue
        respondeu = True
        achados += _links(BeautifulSoup(_decodifica(r), "lxml"), getattr(r, "url", url) or url, prod, achados, 10)
    return achados if respondeu else None


# ---------------------------------------------------------------- decisão


def _formata(achados: list[tuple[str, str]], fonte: str, mais: bool = False) -> str:
    n = f"{len(achados)}{'+' if mais or len(achados) >= 10 else ''}"
    ex = " | ".join(f"{nome}: {url}" for nome, url in achados[:3])
    return f"{n} encontrado(s) {fonte} — {ex}"[:600]


def verificar(f, res, prod: Produto, profundo: bool = False) -> None:
    """Preenche res.vende_produto (sim / provavel / nao / nao_verificado) e res.produtos_achados."""
    base = re.match(r"https?://[^/]+", res.url_final or res.site)
    if not base:
        return
    base = base.group(0)
    if res._prod_links:
        res.vende_produto = "sim"
        res.produtos_achados = _formata(res._prod_links, "nas páginas da loja")
        return
    if res._wc_store:
        woo = busca_woocommerce(f, base, prod)
        if woo:
            res.vende_produto = "sim"
            res.produtos_achados = _formata(woo, "na busca da loja")
            return
        if woo == []:
            res.vende_produto = "nao"
            res.produtos_achados = "a busca da loja não achou produto com esse nome"
            return
    sm = no_sitemap(f, base, prod, max_arquivos=25 if profundo else 8, max_bytes=40_000_000 if profundo else 15_000_000)
    if sm and sm[0]:
        res.vende_produto = "sim"
        res.produtos_achados = _formata(sm[0], "no mapa do site")
        return
    busca = None
    if res._busca_form and (sm is None or not sm[2]):  # sem mapa do site, ou mapa conferido só em parte
        busca = na_busca(f, res._busca_form, prod)
        if busca:
            res.vende_produto = "sim"
            res.produtos_achados = _formata(busca, "na busca da loja")
            return
    if (sm is not None and sm[2]) or busca == []:
        res.vende_produto = "nao"
        res.produtos_achados = ("a busca da loja não achou" if busca == [] else
                                f"não está entre os {sm[1]} endereços do mapa do site")
        return
    if res._prod_txt:
        res.vende_produto = "provavel"
        res.produtos_achados = f"a palavra aparece {res._prod_txt}x no texto da loja, sem link de produto"
        return
    if sm is not None:
        res.vende_produto = "nao"
        res.produtos_achados = (f"não está entre os {sm[1]} endereços conferidos do mapa do site "
                                "(catálogo grande: só parte foi conferida)")
        return
    res.vende_produto = "nao_verificado"
    res.produtos_achados = "a loja não tem mapa do site legível nem busca liberada para robôs"
