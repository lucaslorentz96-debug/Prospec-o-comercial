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

Com várias palavras ("filamento PLA 1,75mm 1kg"): a vírgula entre números é decimal (não separa produtos); as
palavras principais valem em qualquer ordem e com até 3 palavras no meio ("Filamento 3D PLA", "PLA Filamento");
"de/para/com" não são exigidos ("cama de casal" acha "Cama Box Casal"); e medidas (1,75mm, 1kg, 500ml, 110v, 24")
não são exigidas, porque cada loja escreve de um jeito ("1.75mm", "1,75 mm") ou nem põe a medida no nome.
"""
from __future__ import annotations

import gzip
import html as htmlmod
import itertools
import re
import unicodedata
import zlib
from urllib.parse import quote, quote_plus, unquote, urlencode, urljoin, urlparse

import requests

SEP = r"[^a-z0-9]{1,3}"  # entre palavras: espaço, hífen, sublinhado, barra…
ENTRE = r"(?:[^a-z0-9]{1,3}[a-z0-9]+){0,3}[^a-z0-9]{1,3}"  # entre as palavras principais: até 3 outras palavras

# Vírgula separa produtos ("monitor, notebook"), menos entre números ("1,75mm"); ponto e vírgula sempre separa.
_SEPARA_ITENS = re.compile(r";|,(?!\d)|(?<!\d),")
# Medidas: ajudam a descrever, mas não são exigidas no nome do produto.
_UNIDADES = (r"mm|cm|m|km|metros?|mg|g|kg|gramas?|quilos?|kilos?|ml|l|lt|lts|litros?|w|kw|v|mah|gb|tb|mb|hz|"
             r"pol|polegadas?|pcs?|pe[cç]as?|un|und|unid|unidades?|cx|caixas?")
_MEDIDA = re.compile(rf"(?<![a-z0-9])\d+(?:[.,]\d+)?(?:\s?(?:{_UNIDADES})(?![a-z0-9])|\s?(?:\"|''|”))", re.I)
# Palavras que só ligam as outras: "cama de casal" também é "Cama Box Casal", "capa para celular" é "Capa Celular".
_LIGACAO = {"de", "da", "do", "das", "dos", "para", "pra", "com", "e", "ou", "em", "no", "na", "nos", "nas", "um",
            "uma", "as", "os", "the", "of", "for", "and", "with"}
# Comuns demais para escolher sites pelo nome do domínio (continuam valendo no nome do produto).
_GENERICAS = {"original", "originais", "barato", "barata", "baratos", "baratas", "promocao", "promocoes", "oferta",
              "ofertas", "online", "lojas", "comprar", "atacado", "varejo", "preco", "precos", "novos", "novas",
              "usado", "usada", "usados", "usadas", "premium", "profissional", "qualidade", "melhor", "melhores",
              "preto", "preta", "pretos", "pretas", "branco", "branca", "brancos", "brancas", "colorido", "colorida",
              "importado", "importada", "nacional", "grande", "pequeno", "pequena", "unidade", "unidades", "pacote",
              "modelo", "tamanho"}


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
    if w.endswith("mento") and len(w) >= 8:  # nome em inglês na loja: filamento → "PLA Filament", instrumento
        pats.add(re.escape(w[:-1]) + "s?")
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


def _blocos(palavras: list[str]) -> list[list[str]]:
    """Agrupa número solto e letra solta com a palavra de antes: "iphone 15" e "vitamina c" ficam juntos."""
    blocos: list[list[str]] = []
    for w in palavras:
        curta = w.isdigit() or len(w) == 1
        if blocos and (curta or all(x.isdigit() or len(x) == 1 for x in blocos[-1])):
            blocos[-1].append(w)
        else:
            blocos.append([w])
    return blocos


def _padrao_item(palavras: list[str]) -> str:
    """As palavras principais de um produto, em qualquer ordem (até 4 blocos) e com até 3 palavras no meio."""
    pats = [SEP.join(_variantes(p) for p in b) for b in _blocos(palavras)]
    if len(pats) == 1:
        return pats[0]
    ordens = itertools.permutations(pats) if len(pats) <= 4 else [pats]
    return "(?:" + "|".join(ENTRE.join(o) for o in ordens) + ")"


def _raizes_dominio(w: str) -> set[str]:
    """Como a palavra aparece no nome de um site: no plural (colchao → colcho, de colchoes; animal → animai) e
    nas palavras derivadas dela (perfume → perfum, de perfumaria e perfumista; sapato → sapat, de sapataria)."""
    out = {w}
    if w.endswith("ao"):
        out.add(w[:-2] + "o")
    elif w[-2:] in ("al", "el", "ol", "ul"):
        out.add(w[:-1] + "i")
    elif w.endswith("m"):
        out.add(w[:-1] + "n")
    elif w[-1] in "aeo":
        out.add(w[:-1])
    return {r for r in out if len(r) >= 5}


class Produto:
    """Palavras-chave do produto. Ex.: Produto("monitor, cadeira gamer") ou Produto("monitor -pressao")."""

    def __init__(self, termos: str):
        termos = re.sub(r"(^|\s)-\s+(?=\w)", r"\1-", termos or "")  # "monitor - pressao" = "monitor -pressao"
        itens = [re.sub(r"\s+", " ", t).strip() for t in _SEPARA_ITENS.split(termos)]
        itens = [t for t in itens if t]
        self.texto = ", ".join(itens)  # o que foi digitado (volta igual: Produto(p.texto) é o mesmo produto)
        self.termos: list[str] = []  # cada produto, como digitado, sem as palavras com "-"
        self.buscas: list[str] = []  # o que digitar na busca da loja: só as palavras principais ("filamento PLA")
        self.medidas: list[str] = []  # medidas que não são exigidas no nome do produto ("1,75mm", "1kg")
        nomes, partes, fora, dom, legiveis = [], [], [], set(), []
        for t in itens:
            positivas = [w for w in t.split() if not w.startswith("-")]
            fora += [w[1:] for w in t.split() if w.startswith("-") and len(w) > 1]
            if not positivas:
                continue
            termo = " ".join(positivas)
            self.termos.append(termo)
            medidas = [re.sub(r"\s+", " ", m.group(0)) for m in _MEDIDA.finditer(termo)]
            nome = re.sub(r"\s+", " ", _MEDIDA.sub(" ", termo)).strip(" ,.-/") if medidas else termo
            if not re.search(r"[a-z0-9]", fold(nome)):
                nome, medidas = termo, []  # só medidas ("1kg"): valem como palavras
            self.medidas += [m for m in medidas if m not in self.medidas]
            nomes.append(nome)
            principais = [w for w in nome.split() if fold(w).strip(".,;:/") not in _LIGACAO] or nome.split()
            self.buscas.append(" ".join(principais))
            palavras = [p for w in principais for p in re.findall(r"[a-z0-9]+", fold(w))]
            if not palavras:
                continue
            partes.append(_padrao_item(palavras))
            # sites com o produto no nome do domínio vêm primeiro: "filamentos3d…" para "filamento PLA"
            junto = "".join(palavras)
            soltas = [w for w in palavras if len(w) >= 5 and w.isalpha() and w not in _GENERICAS]
            if len(junto) >= 4:
                dom.add(junto)
            for w in soltas:
                dom |= _raizes_dominio(w)
            legiveis += soltas or ([junto] if len(junto) >= 4 else [])
        if not partes:
            raise ValueError("palavra-chave vazia")
        self.nome = ", ".join(nomes)  # para abas e mensagens: "filamento PLA" (sem medidas e palavras com "-")
        self.rx = re.compile(r"(?<![a-z0-9])(?:" + "|".join(partes) + r")(?![a-z0-9])")
        palavras_fora = sorted({w for f in fora for w in re.findall(r"[a-z0-9]+", fold(f))})
        self.fora = palavras_fora
        self.rx_fora = (re.compile(r"(?<![a-z0-9])(?:" + "|".join(_variantes_fora(w) for w in palavras_fora)
                                   + r")(?![a-z0-9])") if palavras_fora else None)
        # "perfum" já acha "perfume" e "perfumaria": as formas mais longas não acrescentam nada
        self.dom_termos = sorted(t for t in dom if not any(o != t and o in t for o in dom))
        # para as mensagens: 'sites com "filamento" no nome'
        self.no_dominio = list(dict.fromkeys(legiveis))
        self.nomes_site: list[str] = []  # outras palavras do nome dos sites (ex.: "3d"): só ordenam a lista

    def usar_nomes_de_site(self, texto: str) -> "Produto":
        """Palavras que costumam estar no nome dos sites que vendem o produto ("3d", "maker" para filamento).

        Só mudam a ordem da lista de sites (esses vêm primeiro); o produto continua conferido em cada loja.
        """
        palavras = ("".join(re.findall(r"[a-z0-9]+", fold(w))) for w in re.split(r"[\s,;]+", texto or ""))
        self.nomes_site = list(dict.fromkeys(w for w in palavras if len(w) >= 2))
        return self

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

    def match_domain(self, dominio: str, so_produto: bool = False) -> list[str]:
        """Para ordenar a lista de sites: 'lojademonitores.com.br' vem antes."""
        d = fold(dominio).replace("-", "")
        achados = [t for t in self.dom_termos if len(t) >= 4 and t in d]
        if self.nomes_site and not so_produto:
            rotulos = [r for r in d.split(".")[:-1] if r != "www"]
            achados += [w for w in self.nomes_site
                        if (w in d if len(w) >= 4 else any(_curta_no_nome(w, r) for r in rotulos))]
        return achados


def _curta_no_nome(w: str, rotulo: str) -> bool:
    """Palavra curta no nome do site, sem pegar pedaço de outra palavra ou de letras aleatórias.

    Com número ("3d"): encostada só em letras — '3dlab', 'maker3dshop', 'voolt3d', mas não 'x83dk9'.
    Só letras ("pet"): no começo ou no fim — 'petshop', 'lojapet'.
    """
    if w not in rotulo:
        return False
    if any(c.isdigit() for c in w):
        resto = rotulo.replace(w, "", 1)
        return len(resto) >= 2 and resto.isalpha()
    return rotulo.isalpha() and len(rotulo) >= len(w) + 3 and (rotulo.startswith(w) or rotulo.endswith(w))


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
    respondeu = veio_produto = False
    for termo in prod.buscas[:3]:  # só as palavras principais: "filamento PLA" (a medida varia de loja para loja)
        dados = _woo_produtos(f, f"{base}/wp-json/wc/store/v1/products?search={quote(termo)}&per_page=20")
        if dados is None:
            continue
        respondeu = True
        veio_produto = veio_produto or bool(dados)
        for p in dados:
            if not isinstance(p, dict):
                continue
            nome = htmlmod.unescape(re.sub(r"<[^>]+>", "", str(p.get("name") or "")))
            link = str(p.get("permalink") or "")
            if prod.principal(f"{nome} {unquote(urlparse(link).path)}") and link not in {u for _, u in achados}:
                achados.append((nome[:80] or nome_do_endereco(link), link))
    if respondeu and not veio_produto and not _woo_produtos(f, f"{base}/wp-json/wc/store/v1/products?per_page=1"):
        return None  # a loja não tem produto nenhum no WooCommerce (catálogo numa página comum): não dá para dizer
    return achados if respondeu else None


def _woo_produtos(f, url: str) -> list | None:
    try:
        r = f.get(url, max_bytes=2_000_000)
        dados = r.json() if r.status_code == 200 else None
    except (PermissionError, requests.RequestException, ValueError):
        return None
    return dados if isinstance(dados, list) else None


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
    for termo in prod.buscas[:2]:
        params = dict(extras)
        params[campo] = termo
        url = acao + ("&" if "?" in acao else "?") + urlencode(params)
        try:
            r = f.get(url, max_bytes=3_000_000)
        except (PermissionError, requests.RequestException):
            return None
        if r.status_code >= 400:
            continue
        corpo = _decodifica(r)
        if not _repete_a_busca(corpo, termo):
            continue  # não é página de resultado (formulário de contato, busca feita por JavaScript): não conta
        respondeu = True
        achados += _links(BeautifulSoup(corpo, "lxml"), getattr(r, "url", url) or url, prod, achados, 10)
    return achados if respondeu else None


def _repete_a_busca(corpo: str, termo: str) -> bool:
    """A página de resultado repete o que foi buscado: "Resultados para filamento PLA", no campo ou nos links."""
    t = fold(termo)
    c = fold(htmlmod.unescape(corpo))
    return t in c or quote_plus(t) in c or quote(t) in c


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
    pequeno = sm is not None and sm[1] < 10  # mapa do site com meia dúzia de páginas: não é o catálogo da loja
    busca = None
    if res._busca_form and (sm is None or not sm[2] or pequeno):  # sem mapa do site, ou mapa conferido só em parte
        busca = na_busca(f, res._busca_form, prod)
        if busca:
            res.vende_produto = "sim"
            res.produtos_achados = _formata(busca, "na busca da loja")
            return
    if (sm is not None and sm[2] and not pequeno) or busca == []:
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
                                + ("(o mapa tem poucas páginas)" if pequeno else
                                   "(catálogo grande: só parte foi conferida)"))
        return
    res.vende_produto = "nao_verificado"
    res.produtos_achados = "a loja não tem mapa do site legível nem busca liberada para robôs"
