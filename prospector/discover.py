"""Descoberta de domínios candidatos (por nicho ou em massa) para a varredura.

Fontes:
  crux     — (RECOMENDADA) CrUX Top Lists: até 1 milhão de sites mais acessados por usuários do Chrome
             em um país (padrão: Brasil). Junta os 2 meses mais recentes e devolve, nesta ordem:
               1º sites com o nicho no nome (ex.: gsuplementos.com.br);
               2º lojas/distribuidoras em geral (loja, store, shop, distribuidora, atacado… no nome, não só
                  no final .shop/.store) — o nicho delas é confirmado pelo conteúdo do site na varredura;
               3º (só com --amplo) todos os demais sites (primeiro os .shop/.store).
             Grátis, sem chave, inclui lojas pequenas. Fonte: github.com/zakird/crux-top-lists
  tranco   — lista pública Tranco (top 1M de domínios), filtrada por sufixo (.com.br) e,
             opcionalmente, por palavras do nicho no próprio domínio. Grátis, sem chave.
  busca    — busca na web por consultas do nicho ("loja de suplementos", "comprar whey online"…),
             via API de buscador. Configure UMA destas variáveis de ambiente:
               BRAVE_API_KEY          (Brave Search API — tem plano gratuito)
               SERPAPI_KEY            (SerpAPI — resultados do Google)
               GOOGLE_API_KEY + GOOGLE_CSE_ID  (Google Programmable Search)
  urlscan  — páginas que carregaram um domínio (ex.: assets da plataforma). Use URLSCAN_API_KEY.

Exemplos:
    python -m prospector.discover crux --nicho suplementos -o suplementos.txt
    python -m prospector.discover crux --nicho suplementos --amplo --limite 50000 -o suplementos_amplo.txt
    python -m prospector.discover crux -o todas_as_lojas.txt          (qualquer nicho)
    python -m prospector.discover crux --nicho "pet,racao,petshop" -o pet.txt
    python -m prospector.discover tranco --nicho suplementos -o suplementos.txt
    python -m prospector.discover busca --nicho suplementos --cidades -o suplementos_busca.txt
    python -m prospector.discover busca --consulta "loja de whey protein" --consulta "comprar creatina online"
    python -m prospector.discover urlscan "domain:assets.sistemawbuy.com.br" -o wbuy.txt
"""
from __future__ import annotations

import argparse
import io
import os
import re
import sys
import time
import zipfile
from pathlib import Path
from urllib.parse import urlparse

import requests

from .nichos import NICHOS, NichoMatcher

TRANCO_URL = "https://tranco-list.eu/top-1m.csv.zip"
CRUX_URL = "https://raw.githubusercontent.com/zakird/crux-top-lists/main/data/country/{pais}/{mes}.csv.gz"
SUFIXOS = re.compile(r"\.(com\.br|net\.br|ind\.br|com|store|shop|net|online|site)$")
SUBDOMINIOS_OK = {"", "www", "loja", "shop", "store", "lojavirtual"}
NAO_LOJA_NOME = re.compile(r"porn|sex|xxx|fandom|software|cursos?\b|faculdade|clinica|clínica|vagas", re.I)
# Nomes de domínio com cara de loja/comércio (qualquer nicho): o nicho é confirmado depois, pelo conteúdo.
LOJA_NOME = re.compile(
    r"loja|store|shop|distribuidor|atacad|atacarejo|comerci|outlet|emporio|magazine|boutique|importad|imports|"
    r"varejo|vendas|mercado|megastore|ecommerce|e-commerce",
    re.I,
)
CACHE = Path(__file__).resolve().parent.parent / "dados"  # listas baixadas ficam aqui (não baixa de novo)

# Domínios que aparecem em buscas mas não são lojas independentes (marketplaces, blogs, redes sociais…)
NAO_LOJAS = re.compile(
    r"(^|\.)(mercadolivre|mercadolibre|amazon|shopee|magazineluiza|magalu|americanas|submarino|shoptime|casasbahia|"
    r"pontofrio|extra|carrefour|aliexpress|shein|olx|enjoei|netshoes|centauro|dafiti|kabum|google|youtube|facebook|"
    r"instagram|tiktok|linkedin|twitter|x|pinterest|reddit|wikipedia|reclameaqui|jusbrasil|globo|uol|terra|ig|"
    r"estadao|folha|abril|shopify|nuvemshop|tray|lojaintegrada|wix|wordpress|blogspot|medium|zoom|buscape|"
    r"jacotei|bondfaro|promobit|pelando|cuponomia|meliuz|tudocelular|tecmundo|canaltech|gov|jivochat|loggi|"
    r"ecommercenapratica|sebrae|yampi|bling|hostgator|locaweb|lojasvirtuais-br|loja5|userede|cielo|getnet|stone|pagseguro|pagar|"
    r"mercadopago|pagbank|picpay|infinitepay|asaas|iugu|vindi|appmax|paypal|ebanx|adyen|stripe|safrapay|sumup|"
    r"lojavirtualtim)\.",
    re.I,
)

CIDADES = [
    "São Paulo", "Rio de Janeiro", "Belo Horizonte", "Curitiba", "Porto Alegre", "Salvador", "Recife",
    "Fortaleza", "Goiânia", "Brasília", "Campinas", "Florianópolis", "Manaus", "Belém", "Vitória",
]
MODELOS_CONSULTA = ["loja de {t} online", "comprar {t} online", "loja virtual {t}", "{t} atacado loja online"]


def tranco(sufixo: str, limite: int | None, nicho: NichoMatcher | None) -> list[str]:
    r = requests.get(TRANCO_URL, timeout=120)
    r.raise_for_status()
    z = zipfile.ZipFile(io.BytesIO(r.content))
    out = []
    for line in z.read(z.namelist()[0]).decode().split():
        dom = line.split(",", 1)[1]
        if not dom.endswith(sufixo):
            continue
        if nicho and not nicho.match_domain(dom):
            continue
        out.append(dom)
        if limite and len(out) >= limite:
            break
    return out


def _base(host: str) -> str | None:
    """Domínio registrável de um host de loja (descarta subdomínios de sistema: app., admin., blog.…)."""
    host = host.lower().split(":")[0]
    m = SUFIXOS.search(host)
    if not m:
        return None
    n = 3 if m.group(1).endswith(".br") else 2
    labels = host.split(".")
    if ".".join(labels[:-n]) not in SUBDOMINIOS_OK:
        return None
    return ".".join(labels[-n:])


def _baixar_crux(pais: str, mes: str) -> bytes | None:
    arq = CACHE / f"crux_{pais}_{mes}.csv.gz"
    if arq.is_file() and arq.stat().st_size > 100_000:
        return arq.read_bytes()
    try:
        r = requests.get(CRUX_URL.format(pais=pais, mes=mes), timeout=180)
    except requests.RequestException as e:
        print(f"  não consegui baixar a lista {mes}: {type(e).__name__}", file=sys.stderr)
        return None
    if r.status_code != 200:
        return None
    try:
        CACHE.mkdir(exist_ok=True)
        arq.write_bytes(r.content)
    except OSError:
        pass
    return r.content


def host(site) -> str:
    """Domínio do site, sem www (aceita "https://www.loja.com.br/" e "loja.com.br")."""
    s = str(site or "").strip().lower()
    return urlparse(s if "//" in s else "//" + s).netloc.removeprefix("www.")


def _recentes(pasta: Path, padrao: str, dias: int | None = None) -> list[Path]:
    """Arquivos salvos nos últimos `dias` dias (todos, sem `dias`), os mais recentes primeiro."""
    desde = time.time() - dias * 86400 if dias else 0
    achados = []
    for arq in pasta.glob(padrao):
        try:
            quando = arq.stat().st_mtime
        except OSError:
            continue
        if quando >= desde:
            achados.append((-quando, arq))
    return [arq for _, arq in sorted(achados)]


def _anteriores(pasta: Path, abas: tuple[str, ...], dias: int | None = None, jsons: bool = True):
    """Linhas (dict) das varreduras anteriores em resultados/: os .json de cada varredura (mais recentes
    primeiro; jsons=False pula, quando já foram lidos por classificados), os .csv e as abas `abas` das
    planilhas .xlsx. dias: só arquivos salvos nesse período."""
    import csv
    import json

    def arquivos(padrao):
        return _recentes(pasta, padrao, dias)

    for arq in arquivos("*/*.json") if jsons else []:
        try:
            linhas = json.loads(arq.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if isinstance(linhas, list):
            yield from (r for r in linhas if isinstance(r, dict))
    for arq in arquivos("*.csv"):
        try:
            with open(arq, encoding="utf-8-sig") as fh:
                linhas = list(csv.DictReader(fh))
        except (OSError, ValueError, csv.Error):
            continue
        yield from linhas
    for arq in arquivos("*.xlsx") if abas else []:
        linhas = []
        try:
            from openpyxl import load_workbook

            wb = load_workbook(arq, read_only=True)
            for aba in dict.fromkeys(a for a in abas if a):
                if aba in wb.sheetnames:
                    it = wb[aba].iter_rows(values_only=True)
                    cab = [str(c or "") for c in next(it, [])]
                    linhas += [dict(zip(cab, linha)) for linha in it]
            wb.close()
        except Exception:  # planilha aberta/corrompida: ignora
            continue
        yield from linhas


def _usa(alvo: str | None):
    """Diz se uma linha de varredura anterior usa o gateway-alvo (alvo=None: qualquer gateway confirmado,
    instalado ou com selo)."""
    padrao = (re.compile(r"(?:^|; )" + re.escape(alvo) + r" \(") if alvo
              else re.compile(r"\((?:confirmado|instalado|selo)\)"))

    def usa(r: dict) -> bool:
        if alvo and r.get("usa_alvo") in ("sim", "instalado", "selo", "provavel") and (r.get("alvo") or alvo) == alvo:
            return True
        return bool(padrao.search(str(r.get("gateways") or "")))

    return usa


def lojas_conhecidas(alvo: str | None = None, pasta: Path | None = None) -> list[str]:
    """Lojas de varreduras anteriores (planilhas e .json em resultados/) que usam o gateway-alvo
    (alvo=None: qualquer gateway confirmado, instalado ou com selo). Na busca por produto elas são verificadas
    primeiro."""
    pasta = pasta or CACHE.parent / "resultados"
    usa = _usa(alvo)
    nome_aba = re.sub(r"[\[\]:*?/\\]", " ", alvo or "").strip()[:31]  # aba "PagSeguro PagBank"
    vistos, out = set(), []
    for r in _anteriores(pasta, ("Gateway identificado", alvo or "", nome_aba)):
        site = str(r.get("site") or "")
        h = host(site)
        if h and h not in vistos and usa(r):
            vistos.add(h)
            out.append(site)
    return out


# Falhas que não mudam de uma semana para outra: o endereço não existe, não tem página inicial ou não permite robôs
SEM_VOLTA = ("fora_do_ar", "http_404", "http_410", "bloqueado_robots")


def ja_lidos(alvo: str | None = None, pasta: Path | None = None, dias: int = 180, jsons: bool = True) -> set[str]:
    """Sites das varreduras dos últimos `dias` dias que não interessam de novo: lidos sem o gateway-alvo
    (sem alvo: lidos e que não são loja virtual), fora do ar ou que não permitem robôs. O assistente deixa
    esses sites para o fim da fila, para o tempo da varredura ir para sites ainda não lidos.
    Um site com uma leitura que interessa (em qualquer arquivo) não entra. jsons=False: só as planilhas e os
    .csv (os .json já passaram por classificados)."""
    pasta = pasta or CACHE.parent / "resultados"
    usa = _usa(alvo)
    fora, dentro = set(), set()
    # as planilhas não dizem se o site é loja: sem alvo, só os .json/.csv contam
    for r in _anteriores(pasta, ("Todos",) if alvo else (), dias, jsons):
        h = host(r.get("site"))
        status = str(r.get("status") or "")
        if not h:
            continue
        if status in SEM_VOLTA:
            fora.add(h)
        elif status != "ok":
            continue
        elif usa(r) if alvo else r.get("loja_virtual") != "nao":
            dentro.add(h)
        else:
            fora.add(h)
    return fora - dentro


def _classificou(r: dict) -> bool:
    """A leitura disse o que o site é (lido, fora do ar, sem página inicial, não permite robôs), e não falhou."""
    status = str(r.get("status") or "")
    return status == "ok" or status in SEM_VOLTA


def _vale(r: dict) -> tuple:
    """Para escolher entre duas leituras do mesmo site: a que classificou, depois a mais nova. Na mesma data
    (a mesma leitura, gravada de novo por uma varredura que a reaproveitou), fica a do arquivo mais novo."""
    return _classificou(r), str(r["lido_em"])


def produtos_conferidos(r: dict) -> dict:
    """Os produtos conferidos numa leitura: busca → [vende_produto, achados, data]. Inclui o formato de antes
    (uma busca só, em produto_busca)."""
    d = r.get("produtos_conferidos")
    out = {}
    for k, v in (d.items() if isinstance(d, dict) else ()):
        if isinstance(v, (list, tuple)) and v and v[0] in ("sim", "provavel", "nao"):
            out[str(k)] = [v[0], str(v[1] if len(v) > 1 and v[1] else ""), str(v[2] if len(v) > 2 and v[2] else "")]
    busca, vende = r.get("produto_busca"), r.get("vende_produto")
    if busca and vende in ("sim", "provavel", "nao") and str(busca) not in out:
        out[str(busca)] = [vende, str(r.get("produtos_achados") or ""), str(r.get("lido_em") or "")]
    return out


def _junta_produtos(fica: dict, outra: dict):
    """Os produtos conferidos nas duas leituras do mesmo site ficam na que vale (de cada produto, a resposta
    mais nova): nenhuma busca já feita se perde."""
    a, b = produtos_conferidos(fica), produtos_conferidos(outra)
    for k, v in b.items():
        if k not in a or v[2] > a[k][2]:
            a[k] = v
    if a:
        fica["produtos_conferidos"] = a


def _contexto(arq: Path, linhas: list) -> dict:
    """O que a pasta e o arquivo de uma varredura de versão antiga dizem dela (a pasta é
    <nicho ou produto>_<gateway>_<data>): se tinha nicho, e qual, ou se lia todas as lojas por inteiro."""
    nome = re.sub(r"_(?:todos_gateways|[a-z0-9]+)_\d{8}$", "", arq.parent.name)
    com_produto = any(isinstance(r, dict) and r.get("vende_produto") for r in linhas)
    com_nicho = any(isinstance(r, dict) and r.get("nicho") for r in linhas)
    return {"nicho": nome if nome in NICHOS and not com_produto else None,
            # sem nicho (todas as lojas ou busca por produto): toda loja foi lida por inteiro
            "sem_filtro": nome == "todas_lojas" or (com_produto and not com_nicho)}


def _completa_antiga(r: dict, ctx: dict, data: str):
    """Leitura de uma versão antiga, sem os dados para reaproveitar: deduz o que dá (data do arquivo, se a loja
    foi lida por inteiro, o nicho daquela varredura, a evidência do gateway procurado)."""
    r["lido_em"] = data
    if r.get("status") != "ok":
        return
    loja = r.get("loja_virtual") == "sim"
    try:
        paginas = int(r.get("paginas_lidas") or 0)
    except (TypeError, ValueError):
        paginas = 0
    # leu as páginas extras: passou de 1 página, ou a loja era do nicho, ou a varredura não tinha nicho
    completa = loja and (paginas >= 2 or bool(r.get("nicho")) or ctx["sem_filtro"])
    r["leitura"] = "completa" if completa else "inicial"
    if ctx["nicho"] and loja:
        r["nichos"] = {ctx["nicho"]: r.get("nicho") or ""}
    alvo = str(r.get("alvo") or "")
    if alvo and alvo.lower() not in ("todos", "qualquer") and r.get("evidencia_alvo"):
        r["evidencias"] = {alvo: r["evidencia_alvo"]}


def classificados(hosts: set[str] | None = None, pasta: Path | None = None, dias: int = 180) -> dict[str, dict]:
    """A leitura mais recente de cada site nas varreduras dos últimos `dias` dias (os .json das pastas de
    resultados/), para a varredura nova reaproveitar sem ler o site de novo (ver scraper.reaproveitar).
    hosts: só esses sites (economiza memória). Uma leitura que classificou o site (lido, fora do ar, sem página
    inicial, não permite robôs) vale mais que uma falha (lento, recusou o robô); entre duas, a mais nova.
    A data é a da leitura: um site reaproveitado não fica "novo" de novo ao ser gravado na varredura seguinte."""
    import json

    pasta = pasta or CACHE.parent / "resultados"
    limite = time.strftime("%Y-%m-%d", time.localtime(time.time() - dias * 86400))
    melhor: dict[str, dict] = {}
    for arq in _recentes(pasta, "*/*.json", dias):
        try:
            data = time.strftime("%Y-%m-%d", time.localtime(arq.stat().st_mtime))
            linhas = json.loads(arq.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if not isinstance(linhas, list):
            continue
        ctx = None
        for r in linhas:
            if not isinstance(r, dict):
                continue
            h = host(r.get("site"))
            if not h or (hosts is not None and h not in hosts):
                continue
            if not r.get("lido_em"):  # leitura de uma versão antiga do programa
                if ctx is None:
                    ctx = _contexto(arq, linhas)
                _completa_antiga(r, ctx, data)
            if str(r["lido_em"]) < limite:
                continue
            atual = melhor.get(h)
            if atual is None:
                melhor[h] = r
                continue
            if _vale(r) > _vale(atual):
                melhor[h], r, atual = r, atual, r
            if _classificou(r) and r.get("status") == "ok":
                _junta_produtos(atual, r)
        del linhas
    return melhor


def crux_camadas(pais: str = "br", mes: str | None = None, nicho: NichoMatcher | None = None,
                 amplo: bool = False, meses: int = 2) -> tuple[list[str], list[str], list[str]]:
    """Sites do CrUX em 3 camadas, cada uma ordenada dos mais acessados para os menos:

    0) nicho no nome do domínio;
    1) nome de loja/distribuidora (loja, store, shop, distribuidora, atacado…) — nicho conferido no conteúdo;
    2) todos os demais (só com amplo=True), primeiro os .shop/.store sem palavra de loja no nome.
    """
    import datetime
    import gzip

    pais = pais.lower()
    tentativas = [mes] if mes else []
    if not mes:
        d = datetime.date.today().replace(day=1)
        for _ in range(7):  # a lista sai com ~1-2 meses de atraso
            d = (d - datetime.timedelta(days=1)).replace(day=1)
            tentativas.append(d.strftime("%Y%m"))
    listas = []
    for m in tentativas:
        conteudo = _baixar_crux(pais, m)
        if conteudo:
            print(f"  lista CrUX {pais.upper()} {m} ok", file=sys.stderr)
            listas.append(conteudo)
            if len(listas) >= (1 if mes else meses):
                break
    if not listas:
        raise SystemExit("Não encontrei a lista CrUX para os últimos meses; informe --mes AAAAMM.")
    rank: dict[str, int] = {}
    for conteudo in listas:  # junta os meses: um site que saiu de uma lista pode estar na outra
        for line in gzip.decompress(conteudo).decode().splitlines()[1:]:
            origin, _, rk = line.rpartition(",")
            base = _base(urlparse(origin).netloc)
            if not base or NAO_LOJAS.search(base + ".") or NAO_LOJA_NOME.search(base):
                continue
            v = int(rk) if rk.isdigit() else 10**7
            if v < rank.get(base, 10**8):
                rank[base] = v
    camadas: tuple[list, list, list] = ([], [], [])
    for base, v in rank.items():
        if nicho and nicho.match_domain(base):
            camadas[0].append((v, base))
        elif LOJA_NOME.search(base.split(".")[0]):  # a palavra no nome, não no final (.shop, .store)
            camadas[1].append((v, base))
        elif amplo:
            # .shop/.store sem loja no nome: muitos são apostas, páginas paradas ou estão fora do ar (numa
            # amostra, só 6% tinham gateway, contra 38% dos nomes com loja/store/shop). Vêm antes dos demais.
            camadas[2].append((0 if LOJA_NOME.search(base) else 1, v, base))
    return tuple([x[-1] for x in sorted(c)] for c in camadas)  # type: ignore[return-value]


def crux(pais: str, mes: str | None, nicho: NichoMatcher | None, limite: int | None,
         amplo: bool = False, meses: int = 2) -> list[str]:
    out = [d for camada in crux_camadas(pais, mes, nicho, amplo, meses) for d in camada]
    return out[:limite] if limite else out


def _search_api(q: str, pagina: int) -> list[str]:
    """Retorna URLs de resultados orgânicos para a consulta q (pagina 0, 1, 2…)."""
    if os.environ.get("BRAVE_API_KEY"):
        r = requests.get(
            "https://api.search.brave.com/res/v1/web/search",
            params={"q": q, "country": "BR", "search_lang": "pt-br", "count": 20, "offset": pagina},
            headers={"X-Subscription-Token": os.environ["BRAVE_API_KEY"], "Accept": "application/json"},
            timeout=30,
        )
        r.raise_for_status()
        return [it["url"] for it in r.json().get("web", {}).get("results", [])]
    if os.environ.get("SERPAPI_KEY"):
        r = requests.get(
            "https://serpapi.com/search.json",
            params={"q": q, "gl": "br", "hl": "pt-br", "google_domain": "google.com.br", "num": 20,
                    "start": pagina * 20, "api_key": os.environ["SERPAPI_KEY"]},
            timeout=60,
        )
        r.raise_for_status()
        return [it["link"] for it in r.json().get("organic_results", [])]
    if os.environ.get("GOOGLE_API_KEY") and os.environ.get("GOOGLE_CSE_ID"):
        r = requests.get(
            "https://www.googleapis.com/customsearch/v1",
            params={"q": q, "gl": "br", "lr": "lang_pt", "num": 10, "start": 1 + pagina * 10,
                    "key": os.environ["GOOGLE_API_KEY"], "cx": os.environ["GOOGLE_CSE_ID"]},
            timeout=30,
        )
        r.raise_for_status()
        return [it["link"] for it in r.json().get("items", [])]
    raise SystemExit("Defina BRAVE_API_KEY, SERPAPI_KEY ou GOOGLE_API_KEY+GOOGLE_CSE_ID para usar a fonte 'busca'.")


def busca(consultas: list[str], paginas: int) -> list[str]:
    seen, out = set(), []
    for q in consultas:
        for pg in range(paginas):
            try:
                urls = _search_api(q, pg)
            except requests.RequestException as e:
                print(f"  erro na consulta '{q}': {e}", file=sys.stderr)
                break
            novos = 0
            for u in urls:
                host = urlparse(u).netloc.lower().removeprefix("www.")
                if host and host not in seen and not NAO_LOJAS.search(host + "."):
                    seen.add(host)
                    out.append(host)
                    novos += 1
            print(f"  '{q}' pág {pg + 1}: {novos} domínios novos", file=sys.stderr)
            if not urls:
                break
            time.sleep(1)
    return out


def consultas_do_nicho(nome: str, com_cidades: bool) -> list[str]:
    termos = NICHOS.get(nome, [t.strip() for t in nome.split(",")])
    principais = termos[:6]
    qs = [m.format(t=t) for t in principais for m in MODELOS_CONSULTA]
    if com_cidades:
        qs += [f"loja de {principais[0]} {c}" for c in CIDADES]
    return qs


def urlscan(query: str, paginas: int = 5) -> list[str]:
    headers = {}
    if os.environ.get("URLSCAN_API_KEY"):
        headers["API-Key"] = os.environ["URLSCAN_API_KEY"]
    seen, out, search_after = set(), [], None
    for _ in range(paginas):
        params = {"q": query, "size": 1000 if headers else 100}
        if search_after:
            params["search_after"] = search_after
        r = requests.get("https://urlscan.io/api/v1/search/", params=params, headers=headers, timeout=60)
        if r.status_code == 429:
            print("urlscan: limite atingido; aguarde ou use URLSCAN_API_KEY", file=sys.stderr)
            break
        r.raise_for_status()
        d = r.json()
        res = d.get("results", [])
        for it in res:
            dom = (it.get("page") or {}).get("domain")
            if dom and dom not in seen:
                seen.add(dom)
                out.append(dom)
        if not d.get("has_more") or not res:
            break
        search_after = ",".join(str(x) for x in res[-1]["sort"])
        time.sleep(2)
    return out


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="fonte", required=True)
    c = sub.add_parser("crux", help="sites mais acessados no país (CrUX): nicho no nome + lojas em geral")
    c.add_argument("--nicho", help="nicho pré-definido ou palavras separadas por vírgula (vêm primeiro na lista)")
    c.add_argument("--amplo", action="store_true", help="inclui também sites sem palavra de loja no nome (muito mais)")
    c.add_argument("--pais", default="br")
    c.add_argument("--mes", help="AAAAMM (padrão: os 2 meses mais recentes disponíveis)")
    c.add_argument("--meses", type=int, default=2, help="quantos meses recentes juntar (padrão 2)")
    c.add_argument("--limite", type=int)
    t = sub.add_parser("tranco", help="lista Tranco filtrada por sufixo e nicho")
    t.add_argument("--sufixo", default=".com.br")
    t.add_argument("--nicho", help="nicho pré-definido ou palavras separadas por vírgula (filtra pelo domínio)")
    t.add_argument("--limite", type=int)
    b = sub.add_parser("busca", help="busca na web via API (Brave/SerpAPI/Google)")
    b.add_argument("--nicho", help=f"gera consultas automáticas; pré-definidos: {', '.join(NICHOS)}")
    b.add_argument("--consulta", action="append", default=[], help="consulta livre (pode repetir)")
    b.add_argument("--cidades", action="store_true", help="acrescenta consultas por capital/cidade grande")
    b.add_argument("--paginas", type=int, default=2)
    u = sub.add_parser("urlscan")
    u.add_argument("query")
    u.add_argument("--paginas", type=int, default=5)
    for p in (c, t, b, u):
        p.add_argument("-o", "--saida", default="-")
    a = ap.parse_args(argv)

    if a.fonte == "crux":
        doms = crux(a.pais, a.mes, NichoMatcher.from_arg(a.nicho) if a.nicho else None, a.limite, a.amplo, a.meses)
    elif a.fonte == "tranco":
        doms = tranco(a.sufixo, a.limite, NichoMatcher.from_arg(a.nicho) if a.nicho else None)
    elif a.fonte == "busca":
        qs = list(a.consulta)
        if a.nicho:
            qs += consultas_do_nicho(a.nicho, a.cidades)
        if not qs:
            ap.error("informe --nicho e/ou --consulta")
        doms = busca(qs, a.paginas)
    else:
        doms = urlscan(a.query, a.paginas)

    text = "\n".join(doms) + "\n"
    if a.saida == "-":
        sys.stdout.write(text)
    else:
        with open(a.saida, "w", encoding="utf-8") as fh:
            fh.write(text)
        print(f"{len(doms)} domínios salvos em {a.saida}", file=sys.stderr)


if __name__ == "__main__":
    main()
