"""Scraper de prospecção: detecta adquirente/gateway (ex.: Rede), plataforma, nicho e contatos de lojas virtuais.

Uso:
    python -m prospector.scraper sites.txt -o resultados/prospeccao
    python -m prospector.scraper sites.txt --nicho suplementos --alvo Rede --so-lojas
    python -m prospector.scraper https://loja1.com.br https://loja2.com.br

Regras de boa conduta embutidas:
  - respeita robots.txt;
  - no máximo 4 páginas por site (home + páginas de pagamento/institucional);
  - pausa entre requisições ao mesmo site;
  - NÃO contorna proteções anti-bot (Cloudflare/Turnstile etc.): o site é só marcado como "bloqueado_antibot".
"""
from __future__ import annotations

import argparse
import csv
import json
import re
import sys
import time
import urllib.robotparser
from concurrent.futures import ProcessPoolExecutor, as_completed
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import urljoin, urlparse

import requests
from bs4 import BeautifulSoup

from . import signatures as S
from .nichos import NichoMatcher

UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/131.0 Safari/537.36"
)
ROBOTS_UA = "*"
TIMEOUT = 12
MAX_EXTRA_PAGES = 3
DELAY_SAME_SITE = 1.0
MAX_BYTES = 2_500_000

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
PRODUCT_URL = re.compile(r"/produtos?/[^/]+|/products?/[^/]+|/p/[^/]+|-p\d+(?:\.html)?$|/\d+-[a-z0-9-]+\.html$|/[a-z0-9-]+-\d{3,}/?$", re.I)
TEXT_PAY_WINDOW = re.compile(r"pagamento|parcelamento|maquininha|credenciad|portal|cart[aã]o|cart[õo]es|adquirente|processad|cr[eé]dito|d[eé]bito", re.I)


@dataclass
class Result:
    site: str
    url_final: str = ""
    status: str = ""
    titulo: str = ""
    descricao: str = ""
    nicho: str = ""  # termos do nicho encontrados (vazio = sem filtro / não bateu)
    loja_virtual: str = ""
    alvo: str = ""  # gateway procurado (ex.: Rede)
    usa_alvo: str = "nao"  # sim / provavel / nao
    evidencia_alvo: str = ""
    gateways: str = ""
    plataforma: str = ""
    emails: str = ""
    telefones: str = ""
    whatsapp: str = ""
    instagram: str = ""
    cnpj: str = ""
    paginas_lidas: int = 0
    _gw: dict = field(default_factory=dict, repr=False)


def normalize(site: str) -> str:
    site = site.strip()
    if not site:
        return ""
    if not re.match(r"^https?://", site):
        site = "https://" + site
    p = urlparse(site)
    return f"{p.scheme}://{p.netloc}/"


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
            except requests.RequestException:
                self.robots[base] = None
        rp = self.robots[base]
        return True if rp is None else rp.can_fetch(ROBOTS_UA, url)

    def _raw_get(self, url: str, max_bytes: int = MAX_BYTES) -> requests.Response:
        """GET com limite de tamanho e de tempo total (2x timeout)."""
        deadline = time.monotonic() + 2 * self.timeout
        r = self.s.get(url, timeout=self.timeout, allow_redirects=True, stream=True)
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

    def get(self, url: str) -> requests.Response:
        if not self.allowed(url):
            raise PermissionError("robots.txt")
        return self._raw_get(url)

    def close(self):
        self.s.close()


def _short(v: str, words: int = 4) -> str:
    return v if len(v.split()) <= words else ""


def _img_contexts(soup: BeautifulSoup):
    """Yield (tokens_da_imagem, contexto_de_pagamento_amplo, contexto_de_pagamento_estrito).

    tokens = nome do arquivo (sem caminho/query) + alt/title/aria-label curtos + classes.
    Assim "rede" só conta como selo se for o nome do arquivo/ícone, não uma frase descritiva.
    """
    for img in soup.find_all(["img", "source", "i", "span", "li"]):
        cls = " ".join(img.get("class") or [])
        if img.name in ("span", "li", "i") and not re.search(r"band|flag|pag|pay|card|selo|icon|logo", cls, re.I):
            continue
        parts = []
        for k in ("src", "data-src", "data-lazy-src"):
            v = img.get(k)
            if v and not v.startswith("data:"):
                parts.append(v.split("?")[0].rstrip("/").rsplit("/", 1)[-1])
        srcset = img.get("srcset")
        if srcset:
            parts.append(srcset.split(",")[0].split()[0].split("?")[0].rsplit("/", 1)[-1])
        for k in ("alt", "title", "aria-label"):
            v = img.get(k)
            if v:
                parts.append(_short(v))
        parts.append(cls)
        own = " ".join(p for p in parts if p).lower()
        if not own.strip():
            continue
        anc = []
        node = img
        for _ in range(6):
            node = node.parent
            if node is None or not hasattr(node, "get"):
                break
            for k in ("class", "id"):
                v = node.get(k)
                if v:
                    anc.append(" ".join(v) if isinstance(v, list) else v)
            if node.name == "footer":
                anc.append("footer")
        ctx = own + " " + " ".join(anc).lower()
        yield own, bool(PAY_CONTEXT.search(ctx)), bool(PAY_CONTEXT_STRICT.search(ctx))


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


def _add(res: Result, field_name: str, values, limit: int = 5):
    cur = [v for v in getattr(res, field_name).split("; ") if v]
    for v in values:
        if v and v not in cur:
            cur.append(v)
    setattr(res, field_name, "; ".join(cur[:limit]))


def analyze_html(html: str, page_url: str, res: Result) -> tuple[str, list[str]]:
    """Analisa uma página (um único parse). Retorna (texto_visível, links_internos_de_pagamento)."""
    low = html.lower()
    soup = BeautifulSoup(html, "lxml")

    # Plataforma
    plats = [name for name, pats in S.PLATFORMS.items() if any(re.search(p, low) for p in pats)]
    if plats:
        _add(res, "plataforma", sorted(plats), limit=10)

    # Gateways — nível forte (scripts, plugins, domínios de API)
    for gw, sig in S.GATEWAYS.items():
        for pat in sig["forte"]:
            m = re.search(pat, low)
            if m:
                ctx = low[max(0, m.start() - 40): m.end() + 40]
                if gw == "Rede" and S.REDE_FALSE_POSITIVE.search(ctx):
                    continue
                res._gw.setdefault(gw, []).append(("forte", f"{m.group(0)} @ {page_url}"))
                break

    # Gateways — nível médio (selos/imagens em contexto de pagamento)
    for own, pay_ctx, strict_ctx in _img_contexts(soup):
        if not pay_ctx:
            continue
        for gw, sig in S.GATEWAYS.items():
            for pat in sig["media"]:
                if re.search(pat, own):
                    # "rede" é palavra comum (redes sociais): exige contexto explícito de pagamento
                    if gw == "Rede" and (not strict_ctx or S.REDE_FALSE_POSITIVE.search(own)):
                        continue
                    res._gw.setdefault(gw, []).append(("media", f"selo/imagem '{own[:90]}' @ {page_url}"))
                    break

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

    # Gateways — nível fraco (texto perto de palavras de pagamento)
    for t in soup(["script", "style", "noscript", "svg"]):
        t.decompose()
    text = re.sub(r"\s+", " ", soup.get_text(" "))
    for gw, sig in S.GATEWAYS.items():
        for pat in sig.get("texto_forte", []):
            m = re.search(pat, text, re.I)
            if m:
                win = text[max(0, m.start() - 80): m.end() + 80]
                res._gw.setdefault(gw, []).append(("media", f"texto '…{win.strip()[:140]}…' @ {page_url}"))
                break
        for pat in sig["texto"]:
            for m in re.finditer(pat, text):
                win = text[max(0, m.start() - 120): m.end() + 120]
                near = text[max(0, m.start() - 60): m.end() + 60]
                if not TEXT_PAY_WINDOW.search(near):
                    continue
                if gw == "Rede" and S.REDE_FALSE_POSITIVE.search(win):
                    continue
                res._gw.setdefault(gw, []).append(("fraca", f"texto '…{win.strip()[:140]}…' @ {page_url}"))
                break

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


def _payment_links(soup: BeautifulSoup, base_url: str) -> list[str]:
    host = urlparse(base_url).netloc
    out: list[str] = []
    for a in soup.find_all("a", href=True):
        href = urljoin(base_url, a["href"])
        p = urlparse(href)
        if p.netloc != host or p.scheme not in ("http", "https"):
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
    for a in soup.find_all("a", href=True):
        href = urljoin(base_url, a["href"]).split("#")[0]
        p = urlparse(href)
        if p.netloc == host and PRODUCT_URL.search(p.path) and href not in out:
            prod = href
            break
    if not prod:  # fallback: link dentro de um card de produto (Tray, temas próprios…)
        for card in soup.select('[class*="product"], [class*="produto"], [itemtype*="Product"]'):
            a = card.find("a", href=True)
            if not a:
                continue
            href = urljoin(base_url, a["href"]).split("#")[0]
            p = urlparse(href)
            if p.netloc == host and p.path.strip("/") and href not in out and not re.search(r"carrinho|cart|login|conta|categoria", p.path, re.I):
                prod = href
                break
    if prod:
        out.append(prod)
    return out


def _check_wp_json(f: Fetcher, page_url: str, res: Result):
    """Lê /wp-json/ (índice público da API do WordPress) e procura plugins de pagamento nos namespaces."""
    p = urlparse(page_url)
    url = f"{p.scheme}://{p.netloc}/wp-json/"
    try:
        r = f.get(url)
        if r.status_code != 200:
            return
        namespaces = r.json().get("namespaces") or []
    except (PermissionError, requests.RequestException, ValueError, AttributeError):
        return
    for gw, pat in S.WP_NAMESPACES.items():
        hits = [ns for ns in namespaces if re.search(pat, ns, re.I)]
        if hits:
            res._gw.setdefault(gw, []).append(("forte", f"plugin WordPress ({', '.join(hits[:3])}) @ {url}"))
    if "WooCommerce" not in res.plataforma and any(ns.startswith("wc/") for ns in namespaces):
        _add(res, "plataforma", ["WooCommerce"], limit=10)


def classify(res: Result, alvo: str):
    levels = {}
    for gw, ev in res._gw.items():
        levels[gw] = "forte" if any(l == "forte" for l, _ in ev) else "media" if any(l == "media" for l, _ in ev) else "fraca"
    res.gateways = "; ".join(f"{gw} ({lvl})" for gw, lvl in sorted(levels.items()))
    res.alvo = alvo
    if alvo in levels:
        res.usa_alvo = "sim" if levels[alvo] in ("forte", "media") else "provavel"
        res.evidencia_alvo = " | ".join(e for _, e in res._gw[alvo][:3])


def scan_site(site: str, alvo: str = "Rede", so_lojas: bool = False, nicho: NichoMatcher | None = None,
              timeout: int = TIMEOUT, proxy: str | None = None) -> Result:
    f = Fetcher(timeout, proxy)
    try:
        return _scan_site(f, site, alvo, so_lojas, nicho)
    finally:
        f.close()


def _scan_site(f: Fetcher, site: str, alvo: str, so_lojas: bool, nicho: NichoMatcher | None) -> Result:
    url = normalize(site)
    res = Result(site=url, alvo=alvo)
    r = None
    candidates = [url]
    if not urlparse(url).netloc.startswith("www."):
        candidates.append(url.replace("://", "://www.", 1))
    for cand in candidates:
        try:
            r = f.get(cand)
            break
        except PermissionError:
            res.status = "bloqueado_robots"
            return res
        except requests.RequestException as e:
            res.status = f"erro: {type(e).__name__}"
    _add(res, "plataforma", platform_from_dns(f.s, urlparse(url).netloc), limit=10)
    if r is None:
        return res
    res.url_final = r.url
    html = r.text or ""
    antibot = bool(S.ANTIBOT.search(html))
    if r.status_code >= 400 and not antibot:
        res.status = f"http_{r.status_code}"
        return res
    text, links = analyze_html(html, r.url, res)
    if nicho:
        res.nicho = nicho.match(url, res.titulo, res.descricao, text)
    if antibot:
        res.status = "bloqueado_antibot"
        classify(res, alvo)
        return res
    res.status = "ok"
    res.paginas_lidas = 1
    is_store = bool(res.plataforma) or bool(ECOMMERCE_HINTS.search(html)) or len(re.findall(r"R\$\s?\d", html)) >= 5
    res.loja_virtual = "sim" if is_store else "nao"
    skip_deep = (so_lojas and not is_store) or (nicho is not None and not res.nicho)
    if not skip_deep and ("WooCommerce" in res.plataforma or "wp-content" in html):
        _check_wp_json(f, r.url, res)
    if not skip_deep:
        for extra in links:
            time.sleep(DELAY_SAME_SITE)
            try:
                rr = f.get(extra)
            except (PermissionError, requests.RequestException):
                continue
            if rr.status_code >= 400 or S.ANTIBOT.search(rr.text or ""):
                continue
            analyze_html(rr.text or "", rr.url, res)
            res.paginas_lidas += 1
    classify(res, alvo)
    return res


FIELDS = [k for k in Result.__dataclass_fields__ if not k.startswith("_")]


def write_outputs(results: list[Result], prefix: str):
    rows = [{k: getattr(r, k) for k in FIELDS} for r in results]
    order = {"sim": 0, "provavel": 1, "nao": 2}
    rows.sort(key=lambda x: (order.get(x["usa_alvo"], 3), not x["nicho"], x["status"] != "ok", x["site"]))
    Path(prefix).parent.mkdir(parents=True, exist_ok=True)
    with open(prefix + ".csv", "w", newline="", encoding="utf-8-sig") as fh:
        w = csv.DictWriter(fh, fieldnames=FIELDS)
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
        fills = {"sim": "D9F2E3", "provavel": "FFF4CE"}
        for row in rows:
            ws.append([row[k] for k in FIELDS])
            if row["usa_alvo"] in fills:
                for c in ws[ws.max_row]:
                    c.fill = PatternFill("solid", fgColor=fills[row["usa_alvo"]])
        widths = {"site": 34, "url_final": 34, "titulo": 40, "descricao": 40, "evidencia_alvo": 60,
                  "gateways": 40, "plataforma": 20, "emails": 34}
        for i, k in enumerate(FIELDS, 1):
            ws.column_dimensions[get_column_letter(i)].width = widths.get(k, 16)
        ws.freeze_panes = "B2"
        ws.auto_filter.ref = ws.dimensions
        wb.save(prefix + ".xlsx")
    except ImportError:
        pass
    with open(prefix + ".json", "w", encoding="utf-8") as fh:
        json.dump(rows, fh, ensure_ascii=False, indent=1)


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


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("entradas", nargs="+", help="URLs/domínios ou arquivos .txt com um site por linha")
    ap.add_argument("-o", "--saida", default="resultados/prospeccao", help="prefixo dos arquivos de saída")
    ap.add_argument("-w", "--workers", type=int, default=16, help="processos em paralelo")
    ap.add_argument("--alvo", default="Rede", help=f"gateway procurado: {', '.join(S.GATEWAYS)}")
    ap.add_argument("--nicho", help="nicho pré-definido (ex.: suplementos, cosmeticos, moda, pet) ou "
                                   "palavras separadas por vírgula (ex.: 'whey,creatina,vitamina')")
    ap.add_argument("--so-lojas", action="store_true", help="só aprofunda sites que parecem loja virtual")
    ap.add_argument("--so-alvo", action="store_true", help="na saída, manter só quem usa o gateway-alvo (sim/provavel)")
    ap.add_argument("--tela-so-alvo", action="store_true",
                    help="na tela, mostra só o progresso e as lojas que usam o gateway-alvo")
    ap.add_argument("--so-nicho", action="store_true", help="na saída, manter só sites do nicho")
    ap.add_argument("--timeout", type=int, default=TIMEOUT)
    ap.add_argument("--proxy", help="proxy próprio, ex.: http://usuario:senha@host:porta (também lê HTTPS_PROXY)")
    a = ap.parse_args(argv)
    if a.alvo not in S.GATEWAYS:
        ap.error(f"--alvo deve ser um de: {', '.join(S.GATEWAYS)}")
    nicho = NichoMatcher.from_arg(a.nicho) if a.nicho else None

    uniq = read_sites(a.entradas)
    print(f"Verificando {len(uniq)} sites (alvo: {a.alvo}{', nicho: ' + a.nicho if a.nicho else ''})…", file=sys.stderr)
    results = []
    with ProcessPoolExecutor(max_workers=a.workers) as ex:
        futs = {ex.submit(scan_site, s, a.alvo, a.so_lojas, nicho, a.timeout, a.proxy): s for s in uniq}
        for i, fut in enumerate(as_completed(futs), 1):
            try:
                r = fut.result()
            except Exception as e:  # nunca derruba a varredura por causa de um site
                r = Result(site=futs[fut], status=f"erro: {type(e).__name__}", alvo=a.alvo)
            results.append(r)
            if a.tela_so_alvo:
                if r.usa_alvo != "nao":
                    achou = "CONFIRMADA" if r.usa_alvo == "sim" else "provável"
                    print(f"\r  >> {a.alvo.upper()} {achou}: {r.site}" + " " * 20, file=sys.stderr, flush=True)
                n_sim = sum(x.usa_alvo == "sim" for x in results)
                n_prov = sum(x.usa_alvo == "provavel" for x in results)
                print(f"\r  Verificados {i}/{len(uniq)}  |  {a.alvo} confirmada: {n_sim}  provável: {n_prov}   ",
                      end="", file=sys.stderr, flush=True)
            else:
                flag = {"sim": f"{a.alvo} ✔", "provavel": f"{a.alvo} ?"}.get(r.usa_alvo, "")
                nflag = "[nicho]" if r.nicho else ""
                print(f"[{i}/{len(uniq)}] {r.status:<18} {flag:<10} {nflag:<7} {r.site}  {r.gateways}", file=sys.stderr, flush=True)
            if i % 500 == 0:  # salva parcial em varreduras longas
                write_outputs(results, a.saida)
    if a.so_alvo:
        results = [r for r in results if r.usa_alvo != "nao"]
    if a.so_nicho:
        results = [r for r in results if r.nicho]
    write_outputs(results, a.saida)
    n = sum(r.usa_alvo == "sim" for r in results)
    if a.tela_so_alvo:
        print(f"\n\nConcluído: {n} lojas com {a.alvo} confirmada.", file=sys.stderr)
    else:
        print(f"\nPronto: {n} com {a.alvo} confirmada. Arquivos: {a.saida}.csv / .xlsx / .json", file=sys.stderr)


if __name__ == "__main__":
    main()
