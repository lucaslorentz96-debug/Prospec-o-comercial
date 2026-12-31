"""Assistente simples: pergunta o que procurar (um produto, um nicho ou todas as lojas) e o gateway, acha as
lojas, varre e abre a planilha.

Rode com dois cliques em INICIAR.bat (Windows) ou:  python iniciar.py
"""
from __future__ import annotations

import datetime
import json
import re
import sys
import textwrap
import unicodedata
from pathlib import Path
from typing import NamedTuple

from prospector import ao_fechar as AF
from prospector import compilar, discover, scraper
from prospector import meus_dados as MD
from prospector.ao_fechar import abrir
from prospector import signatures as S
from prospector.nichos import NICHOS, NichoMatcher
from prospector.produto import Produto

PASTA = Path(__file__).resolve().parent
TODOS_GW = "Todos os gateways (a planilha sai com uma aba para cada gateway)"
SINONIMOS_TODOS = ("todos", "todas", "tudo", "qualquer")


class Cancelado(Exception):
    pass


def perguntar(texto: str, padrao: str = "") -> str:
    sufixo = f" (Enter = {padrao})" if padrao else ""
    try:
        resp = input(f"{texto}{sufixo}: ")
    except EOFError:  # Ctrl+Z / Ctrl+D
        raise Cancelado
    resp = resp.replace("\x04", "").replace("\x1a", "").strip()  # ignora ^D / ^Z digitados
    return resp or padrao


def _chave(s: str) -> str:
    """'REDE' → 'rede'; 'Pagar.me' → 'pagarme': para aceitar o nome digitado de qualquer jeito."""
    s = unicodedata.normalize("NFKD", s.lower())
    return re.sub(r"[^a-z0-9]", "", "".join(c for c in s if not unicodedata.combining(c)))


def escolher(titulo: str, opcoes: list[str], padrao: int = 1, livre: str | None = None,
             por_nome: bool = False, sinonimos: dict[str, str] | None = None) -> str:
    """sinonimos: começo do nome digitado → opção (ex.: "todas" → "Todos os gateways…")."""
    print(f"\n{titulo}")
    for i, op in enumerate(opcoes, 1):
        print(f"  {i:>2}) {op}")
    if livre:
        print(f"   0) {livre}")
    dica = "Digite o número (ou o nome) e aperte Enter" if por_nome else "Digite o número e aperte Enter"
    while True:
        r = perguntar(dica, str(padrao))
        if r.isdigit() and 1 <= int(r) <= len(opcoes):
            return opcoes[int(r) - 1]
        if livre and r == "0":
            return ""
        if por_nome and r and not r.isdigit():
            k = _chave(r)
            sin = [op for s, op in (sinonimos or {}).items() if k.startswith(s)]
            if sin:
                print(f"  → {sin[0]}")
                return sin[0]
            achou = ([op for op in opcoes if _chave(op) == k] or [op for op in opcoes if _chave(op).startswith(k)]
                     or [op for op in opcoes if k in _chave(op)])
            if len(achou) == 1:
                print(f"  → {achou[0]}")
                return achou[0]
            if len(achou) > 1:
                print("  Mais de uma opção combina: " + ", ".join(achou) + ". Digite o número.")
                continue
        print(f"  Opção inválida. Digite um número de {0 if livre else 1} a {len(opcoes)}"
              + (" ou o nome" if por_nome else "") + " e aperte Enter.")


def sim_nao(texto: str, padrao: bool = True) -> bool:
    r = perguntar(f"{texto} (s/n)", "s" if padrao else "n").lower()
    return r.startswith(("s", "y"))


SITES_POR_MINUTO = 200  # média medida com 24 processos (varia com a internet e com os sites)
# busca ampla: com menos sites promissores que isto na fila (~10 min), a varredura vai logo para os outros sites,
# em que lojas são poucas (no fim da lista, numa varredura real: ~1 loja com Getnet a cada 2600 sites)
POUCOS_PROMISSORES = 2000


def _tempo(n: int, por_minuto: int = SITES_POR_MINUTO) -> str:
    minutos = max(1, round(n / por_minuto))
    return f"{minutos} min" if minutos < 60 else f"{minutos // 60} h {minutos % 60:02d} min"


def _slug(texto: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", unicodedata.normalize("NFKD", texto.lower())
                  .encode("ascii", "ignore").decode()).strip("_")[:30] or "busca"


def pedir_produto() -> Produto:
    print("\nDigite o produto que a loja precisa vender. Exemplos: monitor | whey | cadeira gamer | filamento PLA")
    print("Para mais de um, separe por vírgula: monitor, notebook")
    print("Para tirar outro sentido da palavra, use - na frente: monitor -pressao -cardiaco")
    while True:
        txt = perguntar("Produto")
        try:
            produto = Produto(txt)
        except ValueError:
            print("  Digite pelo menos uma palavra.")
            continue
        if produto.medidas:
            print(f"  Procuro lojas que vendem \"{produto.nome}\". As medidas ({', '.join(produto.medidas)}) não são "
                  "exigidas:")
            print("  cada loja escreve de um jeito (1.75mm, 1,75 mm) ou nem põe a medida no nome do produto.")
        return produto


def pedir_nomes_de_site(produto: Produto) -> str:
    """Outras palavras do nome dos sites que vendem o produto ("3d" para filamento): esses sites vêm primeiro."""
    if produto.no_dominio:
        quais = " ou ".join(f'"{w}"' for w in produto.no_dominio)
        print(f"\nSites com {quais} no nome são verificados primeiro.")
    print("As lojas desse produto costumam ter outra palavra no NOME do site? Esses sites também vêm primeiro.")
    print("Ex.: filamento → 3d | whey → suplementos, nutri | ração → pet | perfume → parfum, fragrancia.")
    print("O produto continua conferido em cada loja.")
    txt = perguntar("Palavras do nome dos sites, separadas por vírgula. Só Enter = nenhuma")
    produto.usar_nomes_de_site(txt)
    return ", ".join(produto.nomes_site)


def escolher_gateway(padrao: str = "todos") -> str:
    opcoes = [TODOS_GW] + list(S.GATEWAYS)
    i = opcoes.index(padrao) + 1 if padrao in opcoes else 1
    alvo = escolher(f"Qual gateway/adquirente? Enter = {'todos' if i == 1 else padrao}. Ou digite o número ou o "
                    "nome (ex.: Rede, Cielo, Getnet, Stone)", opcoes, padrao=i, por_nome=True,
                    sinonimos={s: TODOS_GW for s in SINONIMOS_TODOS})
    return "todos" if alvo == TODOS_GW else alvo


def _alvo_slug(alvo: str) -> str:
    return "todos_gateways" if alvo == "todos" else _slug(alvo).replace("_", "")


def _sem_repetidos(listas: list[list[str]]) -> list[list[str]]:
    vistos: set[str] = set()
    out = []
    for lista in listas:
        nova = []
        for s in lista:
            h = re.sub(r"^https?://(?:www\.)?", "", s.strip().lower()).strip("/")
            if h and h not in vistos:
                vistos.add(h)
                nova.append(s)
        out.append(nova)
    return out


def _lidos_no_fim(listas: list[list[str]], lidos: set[str]) -> list[list[str]]:
    """Tira de cada lista os sites já lidos e devolve as listas e, por último, esses sites (mesma ordem)."""
    out, fim = [], []
    for lista in listas:
        out.append([s for s in lista if discover.host(s) not in lidos])
        fim += [s for s in lista if discover.host(s) in lidos]
    return out + [fim]


class Separados(NamedTuple):
    reuso: list  # já classificados: entram na planilha sem ler de novo
    conferir: list  # já classificados, falta só conferir o produto ou o nicho (os sites estão em antes/novos)
    antes: list  # fila: primeiro as lojas que já usam o gateway (para conferir o produto, ler de novo…)
    novos: list  # fila: depois os nunca lidos e os lidos só em parte, na ordem da lista
    fim: list  # fila: por último os que deram erro na última leitura
    reler: int  # lidos antes, mas só em parte: lidos de novo por inteiro (estão em antes/novos)
    nunca: int  # sem leitura nas varreduras anteriores (estão em antes/novos)
    sites_conferir: set  # os sites (como na lista) de conferir


def _separar(sites: list[str], anteriores: dict, alvo: str, nicho: str | None, produto: Produto | None,
             primeiro: set[str] = frozenset()) -> Separados:
    """Divide a lista em: já classificados (entram na planilha sem ler de novo); já classificados em que falta
    só conferir o produto ou o nicho (a varredura lê só a página inicial e a busca da loja); e a fila dos que
    serão lidos: primeiro as lojas que já usam o gateway e as lojas conhecidas de planilhas antigas
    (`primeiro`), depois os nunca lidos junto com os lidos só em parte (na ordem da lista: lojas lidas só pela
    página inicial numa busca de outro nicho valem tanto quanto um site nunca lido) e, por último, os que deram
    erro na última leitura."""
    todos = alvo == "todos"
    matcher = NichoMatcher.from_arg(nicho) if nicho else None
    quando = "todos" if todos else "alvo"
    usa = discover._usa(None if todos else alvo)
    reuso, conferir, antes, novos, fim, reler, nunca, sites_conferir = [], [], [], [], [], 0, 0, set()
    for s in sites:
        linha = anteriores.get(discover.host(s))
        if linha is None:
            (antes if s in primeiro else novos).append(s)
            nunca += 1
            continue
        r = scraper.reaproveitar(linha, alvo, matcher, produto, quando, so_lojas=True)
        if r is not None and not r._conferir:
            reuso.append(r)
            continue
        ok = linha.get("status") == "ok"
        if r is not None:
            conferir.append(r)
            sites_conferir.add(s)
        elif ok or s in primeiro:
            reler += 1
        if s in primeiro or (ok and usa(linha)):
            antes.append(s)
        elif ok:
            novos.append(s)
        else:
            fim.append(s)
    return Separados(reuso, conferir, antes, novos, fim, reler, nunca, sites_conferir)


# conferir só o produto (página inicial + busca da loja) leva ~1/3 do tempo de ler a loja inteira
PESO_CONFERIR = 0.35


def _custo(sites: list[str], sites_conferir: set) -> int:
    """Quantos sites inteiros dá o tempo destes (para a estimativa de tempo)."""
    n = len(sites)
    if sites_conferir:
        n -= round((1 - PESO_CONFERIR) * sum(s in sites_conferir for s in sites))
    return n


def _linhas_da_separacao(sep: Separados, alvo: str, produto: Produto | None, nunca: int | None = None,
                         minha_lista: bool = False):
    """O que a tela mostra da separação (os números alinhados à direita, como as outras contagens)."""
    if sep.reuso:
        print(f"  {len(sep.reuso):>7} já classificados nas varreduras dos últimos 6 meses: entram na planilha sem "
              f"ler de novo{_o_que_tem(sep.reuso, alvo, produto)}")
    if sep.conferir:
        print(f"  {len(sep.conferir):>7} já classificados em que falta só conferir "
              f"{scraper.o_que_conferir(sep.conferir, produto)}: leio só a página inicial e a busca da loja "
              "(~3x mais rápido)")
    if sep.reler:
        print(f"  {sep.reler:>7} lidos antes, mas sem tudo o que esta busca precisa (só a página inicial, numa busca "
              "de outro nicho, ou leitura da versão antiga): leio de novo por inteiro")
    if nunca is not None:
        print(f"  {nunca:>7} nunca lidos")
    if sep.fim:
        print(f"  {len(sep.fim):>7} deram erro na última leitura (demoraram, recusaram o robô): "
              + ("leio de novo" if minha_lista else "ficam para o fim"))


def _o_que_tem(reuso: list, alvo: str, produto: Produto | None) -> str:
    """Ex.: ' (84 com Cielo)' — quantos dos já classificados interessam (as mesmas lojas que a tela mostra)."""
    def vende(r):
        return r.vende_produto in ("sim", "provavel")

    if alvo == "todos":
        partes = [f"{sum(scraper.tem_gateway(r) for r in reuso)} com gateway identificado"]
        if produto is not None:
            partes.append(f"{sum(vende(r) for r in reuso)} vendem {produto.nome}")
    else:
        usam = [r for r in reuso if r.usa_alvo != "nao"]
        partes = [f"{len(usam)} com {alvo}"]
        if produto is not None:
            partes.append(f"{sum(vende(r) for r in usam)} com {produto.nome} e {alvo}")
    return f" ({', '.join(partes)})"


def _fila_da_busca_ampla(fila: list[str], promissores: set, no_nome: str, quem: str | None) -> list[str]:
    """Busca ampla: quantos dos sites a ler são promissores (nome de loja ou do produto, lojas que já usam o
    gateway) e quantos são os outros sites; se os promissores acabaram, avisa que loja nova vai ser rara."""
    n_prom = sum(s in promissores for s in fila)
    n_outros = len(fila) - n_prom
    if not n_outros:
        return []
    ja = f", ou que já {quem}" if quem else ""
    if n_prom:
        texto = (f"Dos sites a ler, {n_prom} são promissores ({no_nome} no nome{ja}); os outros {n_outros} "
                 "vêm depois.")
    else:
        texto = f"Nenhum dos sites a ler é promissor ({no_nome} no nome{ja}): sobraram só os outros sites."
    if n_prom < POUCOS_PROMISSORES:
        texto += (f" Os promissores já foram {'quase todos' if n_prom else 'todos'} lidos antes, e nos outros "
                  "sites poucos são lojas: loja nova para a lista vai aparecer raramente (pode passar horas sem "
                  "nenhuma na tela). As lojas já achadas entram direto na planilha.")
    return textwrap.wrap(texto, width=110, initial_indent="  ", subsequent_indent="  ")


BUSCA = "busca.json"  # as escolhas da busca, na pasta da varredura (o modo de recuperar os recusados usa)
CLIQUES_POR_MINUTO = 6  # sites por minuto com você clicando na verificação "não sou robô"
NAVEGADOR_POR_MINUTO = 10  # sites por minuto no navegador sozinho (6 abas), com o robô tentando antes


def _salvar_busca(pasta: Path, alvo: str, produto: Produto | None, nicho: str | None, nomes_site: str,
                  args_planilha: list[str]):
    """Guarda as escolhas da busca na pasta da varredura: depois, os sites que recusaram o robô são lidos com a
    mesma busca e a mesma planilha é refeita (ver recuperar_recusados)."""
    i = args_planilha.index("-o")
    busca = {"alvo": alvo, "produto": produto.texto if produto else "", "nicho": nicho or "",
             "nomes_site": nomes_site, "planilha": Path(args_planilha[i + 1]).name, "opcoes": args_planilha[i + 2:]}
    try:
        (pasta / BUSCA).write_text(json.dumps(busca, ensure_ascii=False, indent=1), encoding="utf-8")
    except OSError:
        pass


def _busca_da_pasta(pasta: Path) -> dict:
    """As escolhas da busca que gerou a pasta: o busca.json ou, numa varredura de antes dele, o que dá para
    deduzir das leituras (o gateway e o produto, com "deduzida": True)."""
    try:
        busca = json.loads((pasta / BUSCA).read_text(encoding="utf-8"))
        if isinstance(busca, dict) and busca.get("planilha") and isinstance(busca.get("opcoes"), list):
            return busca
    except (OSError, ValueError):
        pass
    try:
        linhas = [r for r in json.loads((pasta / "varredura.json").read_text(encoding="utf-8")) if isinstance(r, dict)]
    except (OSError, ValueError, TypeError):
        return {}
    from collections import Counter

    alvos = Counter(str(r.get("alvo") or "") for r in linhas)
    alvo = next((a for a, _ in alvos.most_common() if a == "todos" or a in S.GATEWAYS), "")
    produto = ""
    for txt, _ in Counter(k for r in linhas for k in (r.get("produtos_conferidos") or {})).most_common():
        try:
            if pasta.name.startswith(_slug(Produto(txt).nome) + "_"):  # a pasta tem o nome do produto
                produto = txt
                break
        except ValueError:
            continue
    return {"alvo": alvo, "produto": produto, "deduzida": True}


def _na_ordem_da_fila(sites: list[str], pasta: Path) -> list[str]:
    """Na ordem da fila da varredura (sites.txt: os mais promissores primeiro)."""
    try:
        fila = (pasta / "sites.txt").read_text(encoding="utf-8").split()
    except OSError:
        return list(sites)
    pos: dict[str, int] = {}
    for i, s in enumerate(fila):
        pos.setdefault(discover.host(s), i)
    return sorted(sites, key=lambda s: pos.get(discover.host(s), len(pos)))


def _com_json(args_planilha: list[str], *jsons) -> list[str]:
    """Os argumentos da planilha com mais .json no fim da lista de arquivos (o mais à direita vale)."""
    i = args_planilha.index("-o")
    return args_planilha[:i] + [str(j) for j in jsons] + args_planilha[i:]


def _montar_planilha(args_planilha: list[str]) -> Path:
    return compilar.main(AF._args_validos(args_planilha) or args_planilha)  # sem os .json que não chegaram a existir


def _mostra_navegador(alvo: str, produto: Produto | None):
    """Uma linha por site lido pelo robô de novo, pelo navegador ou com o seu clique."""
    def mostra(i: int, n: int, r, etapa: str = "navegador"):
        marca = ""
        if alvo != "todos" and r.usa_alvo != "nao":
            marca = f">> {alvo.upper()} {scraper.ACHOU.get(r.usa_alvo, 'provável')} "
        if produto is not None and r.vende_produto in ("sim", "provavel"):
            marca += f"[vende {produto.nome}] "
        extra = f" | {r.gateways}" if r.gateways else (f" | {r.observacao}" if r.status != "ok" and r.observacao else "")
        print(f"  [{etapa} {i}/{n}] {marca}{r.status:<18} {r.site}{extra}", flush=True)
    return mostra


def rodada_de_cliques(jsons: list, alvo: str, nicho, produto: Produto | None, quando: str, pasta: Path,
                      ja_sabidos: list[str] = (), args_planilha: list[str] | None = None) -> Path | None:
    """Os sites cuja verificação "não sou robô" não passou sozinha no navegador: oferece abrir de novo para VOCÊ
    clicar na caixa de cada um (opcional; o programa passa sozinho para o próximo). Devolve o .json com o que
    foi lido, ou None. O programa nunca clica no lugar de você."""
    from prospector import navegador as NV

    ultimo: dict[str, dict] = {}
    for j in jsons:
        try:
            for r in json.loads(Path(j).read_text(encoding="utf-8")):
                ultimo[r["site"]] = r  # o arquivo mais à direita vale
        except (OSError, ValueError, KeyError, TypeError):
            continue
    sites = _na_ordem_da_fila(list(dict.fromkeys(list(ja_sabidos) + NV.sites_para_clique(ultimo.values()))), pasta)
    if not sites:
        return None
    um = len(sites) == 1
    print(f"\n{len(sites)} {'site pediu' if um else 'sites pediram'} a verificação \"não sou robô\" e ela não passou "
          "sozinha.")
    print("Se quiser, eu abro esses sites de novo, 3 de cada vez: você só clica na caixa de cada um (\"Confirme que")
    print("é humano\") e o programa passa sozinho para o próximo. É opcional: sem isso, eles continuam na lista")
    print("para a próxima vez. Se você sair de perto, depois de 2 sites sem clique eu paro de pedir.")
    if not sim_nao(f"Abrir {'esse site' if um else 'esses sites'} para você clicar? "
                   f"(~{_tempo(len(sites), CLIQUES_POR_MINUTO)})", False):
        return None
    if not um:
        quantos = perguntar(f"Quantos dos {len(sites)}? (os mais promissores primeiro)", str(len(sites)))
        if quantos.isdigit() and int(quantos) > 0:
            sites = sites[: int(quantos)]
    if not NV.instalar():
        print("Não consegui instalar o componente do navegador (Playwright). Pulei esta parte.")
        return None
    saida = pasta / f"navegador_cliques_{datetime.datetime.now():%Y%m%d_%H%M%S}"
    if args_planilha:  # fechar a janela do programa no meio: a planilha já sai com o que você liberou
        AF.planilha(_com_json(args_planilha, str(saida) + ".json"))
    print("\nQuando a janela trouxer um site para a frente, clique na caixa. Enter aqui = pular o site.\n")
    grav = NV.Gravador(str(saida))
    mostra = _mostra_navegador(alvo, produto)
    try:
        NV.reler(sites, alvo, nicho, produto, quando, visivel=True, espera_humano=90, abas=3,
                 ao_resultado=lambda i, n, r: (grav.add(r), mostra(i, n, r, "clique")))
    except NV.SemNavegador as e:
        print(f"  Navegador indisponível: {e}")
    finally:
        res = grav.fim()
    print(f"\n  Com o seu clique: {sum(r.status == 'ok' for r in res)} de {len(res)} lidos.")
    return Path(str(saida) + ".json") if res else None


def recuperar_recusados():
    """Os sites que recusaram o robô numa varredura anterior, sem você conferir um por um: o robô tenta de novo,
    devagar, e os que continuam recusando abrem no navegador, que lê sozinho (sem pedir clique). A planilha da
    varredura é refeita com eles. No fim, se quiser, você clica nos que pediram a verificação "não sou robô"."""
    from prospector import navegador as NV

    print("\nProcurando varreduras com sites que recusaram o robô…")
    fontes = sorted((PASTA / "resultados").glob("*/varredura.json"), key=lambda p: -p.stat().st_mtime)
    fontes += sorted((PASTA / "resultados").glob("*.xlsx"))  # planilhas de versões antigas
    pend = NV.pendentes(fontes, PASTA / "resultados")
    opcoes: list[tuple[str, Path]] = []
    for f, (ler, clicar) in pend.items():
        nome = f.parent.name if f.suffix == ".json" else f.name
        txt = f"{nome}: {len(ler)} {'site' if len(ler) == 1 else 'sites'} para ler"
        if clicar:
            txt += f" (+{len(clicar)} que só abrem com o seu clique)"
        opcoes.append((txt, f))
    if not opcoes:
        print("Nenhuma varredura com sites que recusaram o robô e ainda não foram lidos.")
        return
    escolha = escolher("Qual varredura?", [o[0] for o in opcoes])
    fonte = next(f for txt, f in opcoes if txt == escolha)
    ler, clicar = pend[fonte]
    data = f"{datetime.datetime.now():%Y%m%d_%H%M%S}"
    pasta = fonte.parent if fonte.suffix == ".json" else PASTA / "resultados" / f"bloqueados_{data[:8]}"
    pasta.mkdir(parents=True, exist_ok=True)
    alvo, nicho, produto, planilha, opcoes_pl = _a_busca(pasta, _busca_da_pasta(pasta) if fonte.suffix == ".json"
                                                         else {})
    quando = "todos" if alvo == "todos" else "alvo"

    sites = _na_ordem_da_fila(ler, pasta)
    if sites:
        limite = perguntar(f"\nQuantos dos {len(sites)} sites? (os mais promissores primeiro; "
                           f"~{_tempo(len(sites), NAVEGADOR_POR_MINUTO)} para todos)", str(len(sites)))
        if limite.isdigit() and int(limite) > 0:
            sites = sites[: int(limite)]
        print("\nVou fazer sozinho, sem você precisar clicar em nada:")
        print("  1) o robô tenta de novo, devagar (alguns sites só recusaram por excesso de acessos naquela hora);")
        print("  2) os que continuarem recusando abrem numa janela do navegador (Edge ou Chrome), 6 de cada vez.")
        print("Pode minimizar a janela do navegador e deixar trabalhando. Pode fechar (o navegador ou esta janela)")
        print("quando quiser: o que já foi lido fica salvo e a planilha abre sozinha.\n")
    saida = pasta / f"navegador_{data}"
    anteriores = _extras_da_pasta(pasta, sem=[str(saida) + ".json"])
    jsons = ([str(fonte)] if fonte.suffix == ".json" else []) + anteriores
    pl_args = jsons + [str(saida) + ".json", "-o", str(planilha)] + opcoes_pl
    AF.planilha(pl_args)  # se você fechar a janela no meio: salva e abre a planilha com o que já foi lido
    nicho_m = NichoMatcher.from_arg(nicho) if nicho else None
    if sites:
        res = NV.recuperar(sites, str(saida), alvo, nicho_m, produto, quando, abas=NV.ABAS_SOZINHO,
                           ao_resultado=_mostra_navegador(alvo, produto))
        lidos = sum(r.status == "ok" for r in res)
        clique = len(NV.sites_para_clique(res))
        print(f"\n  Lidos agora: {lidos} de {len(sites)}"
              + (f"; {clique} pediram a verificação \"não sou robô\"" if clique else "")
              + f"; {len(sites) - lidos - clique} continuam sem leitura (ficam para a próxima vez).")
    planilha = _montar_planilha(pl_args)
    extra = rodada_de_cliques([str(fonte)] + anteriores + [str(saida) + ".json"], alvo, nicho_m,
                              produto, quando, pasta, clicar, pl_args)
    if extra:
        planilha = _montar_planilha(_com_json(pl_args, extra))
    print(f"\nPRONTO! Planilha: {planilha}")
    abrir(planilha)
    AF.concluido()


def _selos(gw: str) -> str:
    """Nomes dos gateways que a loja mostra só como selo ('Cielo (selo); Pix - Vindi' → 'Cielo')."""
    return ", ".join(p[: -len(" (selo)")] for p in gw.split("; ") if p.endswith("(selo)"))


def _extras_da_pasta(pasta: Path, sem=()) -> list[str]:
    """Leituras feitas depois da varredura, na pasta dela (navegador, cliques, login, tela de pagamento), da mais
    velha para a mais nova: na planilha, a mais nova vale (o compilar deixa o arquivo mais à direita vencer)."""
    tira = {Path(x).resolve() for x in sem}
    arqs = [*pasta.glob("navegador_*.json"), *pasta.glob("login_confirmado.json"), *pasta.glob("pagamento_*.json")]
    return [str(a) for a in sorted(arqs, key=lambda a: a.stat().st_mtime) if a.resolve() not in tira]


def _linhas_de(jsons) -> dict[str, dict]:
    """A leitura mais nova de cada site nesses .json (o arquivo mais à direita vale, como na planilha)."""
    out: dict[str, dict] = {}
    for j in jsons:
        try:
            linhas = json.loads(Path(j).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        for r in linhas if isinstance(linhas, list) else []:
            if isinstance(r, dict) and r.get("site"):
                out[str(r["site"])] = r
    return out


def _a_busca(pasta: Path, busca: dict):
    """(alvo, nicho, produto, planilha, opções da planilha) da varredura da pasta: os de busca.json; nas
    varreduras de versões antigas (sem busca.json), pergunta."""
    if busca.get("opcoes"):  # a mesma busca da varredura: nada a perguntar
        alvo, nicho = busca.get("alvo") or "todos", busca.get("nicho") or None
        produto = Produto(busca["produto"]) if busca.get("produto") else None
        if produto and busca.get("nomes_site"):
            produto.usar_nomes_de_site(busca["nomes_site"])
        print(f"\nMesma busca da varredura: gateway {'todos' if alvo == 'todos' else alvo}"
              + (f", produto {produto.nome}" if produto else "") + (f", nicho {nicho}" if nicho else "") + ".")
        return alvo, nicho, produto, pasta / busca["planilha"], list(busca["opcoes"])
    alvo = escolher_gateway(busca.get("alvo") or "todos")
    dica = "Digite - para nenhum" if busca.get("produto") else "Só Enter = nenhum"
    txt = perguntar(f"\nProduto para conferir (ex.: monitor). {dica}", busca.get("produto", ""))
    produto = Produto(txt) if txt.strip() and txt.strip() != "-" else None
    sobre = _slug(produto.nome if produto else pasta.name)
    planilha = pasta / f"prospeccao_{sobre}_{_alvo_slug(alvo)}_navegador.xlsx"
    return alvo, None, produto, planilha, ["--alvo", alvo] + (["--produto", produto.texto] if produto else [])


def _meus_dados_para_cadastro():
    """Na primeira vez, oferece guardar os seus dados para copiar e colar nos cadastros das lojas."""
    dados = MD.ler()
    if dados:
        print(f"\n  Seus dados para copiar e colar: {len(dados)} guardados (para mudar: \"Meus dados\", na primeira "
              "pergunta do assistente).")
        return
    print("\n  Para os cadastros, dá para deixar seus dados prontos para COPIAR E COLAR (nome, e-mail, celular,")
    print("  CPF, endereço…): uma janela pequena mostra cada um, e um clique copia. Quem preenche a loja é você.")
    print("  Ficam só neste computador (dados\\meus_dados.json). A senha não fica guardada: você digita.")
    if sim_nao("Guardar seus dados agora?", True):
        MD.editar(perguntar)


def passe_de_pagamento(jsons: list, alvo: str, nicho, produto, quando: str, pasta: Path,
                       pl_args: list[str] | None = None) -> str | None:
    """Oferece conferir na TELA DE PAGAMENTO as lojas que só mostram selo, uma por vez: você põe um produto no
    carrinho e vai até a forma de pagamento (entrando ou se cadastrando na loja, se ela pedir: a janela "Meus
    dados" copia seus dados para colar), e o programa lê as opções da tela sozinho. Devolve o .json das lojas
    conferidas (None = nenhuma)."""
    from prospector import navegador as NV

    linhas = _linhas_de(jsons)
    sites = NV.lojas_com_selo(linhas.values(), pular_logadas=False, pular_conferidas=True)
    if not sites:
        return None
    um = len(sites) == 1
    print("\n" + "-" * 64)
    print(f"  {len(sites)} {'loja mostra' if um else 'lojas mostram'} só o SELO do gateway. Para confirmar (e achar "
          "outros")
    print("  gateways, como um PayPal que só aparece no fim da compra), dá para ver no navegador a tela de")
    print(f"  pagamento {'dela' if um else 'de cada uma'}. Exemplos:")
    for site in sites[:10]:
        selos = _selos(str(linhas.get(site, {}).get("gateways") or ""))
        print(f"    {site}{'  — selo ' + selos if selos else ''}")
    if len(sites) > 10:
        print(f"    … e mais {len(sites) - 10}.")
    print("\n  Como funciona: a janela abre uma loja por vez. Você põe qualquer produto no carrinho e vai até a")
    print("  forma de pagamento, SEM finalizar. Se a loja pedir login ou cadastro, você faz ali mesmo, copiando")
    print("  seus dados da janela \"Meus dados\" (Ctrl+V na loja). O programa lê a tela de pagamento sozinho e")
    print("  abre a próxima loja. O login fica guardado: da próxima vez, a loja não pede de novo.")
    print("  Uns 2 a 3 minutos por loja (menos nas lojas em que você já tem conta).")
    if not sim_nao(f"Conferir {'a loja' if um else 'as lojas'} na tela de pagamento?", False):
        return None
    if not NV.instalar():
        print("Não consegui instalar o componente do navegador (Playwright). Pulei esta parte.")
        return None
    _meus_dados_para_cadastro()
    if not um:
        limite = perguntar(f"\nQuantas das {len(sites)} lojas? (uma de cada vez)", str(len(sites)))
        if limite.isdigit() and int(limite) > 0:
            sites = sites[: int(limite)]
    saida = pasta / f"pagamento_{datetime.datetime.now():%Y%m%d_%H%M%S}"
    grav = NV.Gravador(str(saida), "pagamento")  # salva aos poucos: fechar a janela no meio não perde nada
    if pl_args:  # se você fechar a janela do programa agora: a planilha final já inclui as lojas conferidas
        AF.planilha(_com_json(pl_args, str(saida) + ".json"))

    def mostra(i, n, r):
        grav.add(r)
        print(f"  [{i}/{n}] {r.site}  {r.gateways}", file=sys.stderr, flush=True)

    print("\nAbrindo a janela do navegador. Pode FECHAR a janela quando quiser: o que já foi conferido fica salvo.")
    janela = MD.abrir_janela()
    try:
        NV.conferir_pagamento(sites, alvo, nicho, produto, quando, ao_resultado=mostra)
    except NV.SemNavegador as e:
        print(f"\n  O navegador não abriu ({e}).")
    finally:
        MD.fechar_janela(janela)
        res = grav.fim()
    if not res:
        print("\n  Nenhuma loja conferida: a planilha continua igual.")
        return None
    conf = sum("(confirmado)" in r.gateways for r in res)
    print(f"\n  Conferidas na tela de pagamento: {len(res)} de {len(sites)} "
          f"{'loja' if len(sites) == 1 else 'lojas'} ({conf} com gateway confirmado). Montando a planilha…")
    return str(saida) + ".json"


def conferir_anterior():
    """Menu: as lojas que só mostram selo numa varredura anterior, conferidas na tela de pagamento."""
    from prospector import navegador as NV

    opcoes = []
    for f in sorted((PASTA / "resultados").glob("*/varredura.json"), key=lambda p: -p.stat().st_mtime):
        jsons = [str(f)] + _extras_da_pasta(f.parent)
        n = len(NV.lojas_com_selo(_linhas_de(jsons).values(), pular_logadas=False, pular_conferidas=True))
        if n:
            opcoes.append((f"{f.parent.name}: {n} {'loja' if n == 1 else 'lojas'} só com selo", f, jsons))
    if not opcoes:
        print("\nNenhuma varredura com lojas que só mostram selo (ou todas já foram conferidas).")
        return
    escolha = escolher("Qual varredura?", [o[0] for o in opcoes])
    _, fonte, jsons = next(o for o in opcoes if o[0] == escolha)
    pasta = fonte.parent
    alvo, nicho, produto, planilha, opcoes_pl = _a_busca(pasta, _busca_da_pasta(pasta))
    quando = "todos" if alvo == "todos" else "alvo"
    pl_args = jsons + ["-o", str(planilha)] + opcoes_pl
    extra = passe_de_pagamento(jsons, alvo, NichoMatcher.from_arg(nicho) if nicho else None, produto, quando, pasta,
                               pl_args)
    if not extra:
        return
    planilha = _montar_planilha(_com_json(pl_args, extra))
    print(f"\nPRONTO! Planilha: {planilha}")
    abrir(planilha)
    AF.concluido()


def meus_dados():
    """Menu: guardar ou mudar os dados que você copia e cola nos cadastros das lojas."""
    MD.editar(perguntar)
    print("  A janela para copiar abre sozinha quando você confere lojas na tela de pagamento.")


def main():
    print("=" * 64)
    print("  PROSPECÇÃO DE LOJAS POR PRODUTO, NICHO E GATEWAY DE PAGAMENTO")
    print("=" * 64)
    print("  Responda cada pergunta digitando o número e apertando Enter.")
    print("  Só Enter = usa a opção sugerida. Para sair: feche a janela (X).")
    print("  Depois que a verificação começar, fechar a janela SALVA o que já foi feito e abre a planilha.")

    # 1) O que procurar
    modos = [
        "Por PRODUTO: você digita o que a loja vende (ex.: monitor)",
        "Por NICHO (suplementos, pet, moda…)",
        "Todas as lojas (qualquer nicho)",
        "Ler sozinho (robô devagar + navegador) os sites que recusaram o robô numa varredura anterior",
        "Conferir na tela de pagamento as lojas que só mostram selo, de uma varredura anterior",
        "Meus dados: guardar ou mudar os dados que você copia e cola nos cadastros das lojas",
    ]
    modo = escolher("Como você quer procurar as lojas?", modos)
    if modo == modos[3]:
        recuperar_recusados()
        return
    if modo == modos[4]:
        conferir_anterior()
        return
    if modo == modos[5]:
        meus_dados()
        return
    produto: Produto | None = None
    nicho: str | None = None
    nomes_site = ""
    if modo == modos[0]:
        produto = pedir_produto()
        nomes_site = pedir_nomes_de_site(produto)
    elif modo == modos[1]:
        nicho = escolher("Qual nicho de lojas?", list(NICHOS), padrao=1, livre="Outro (digitar minhas palavras-chave)")
        if not nicho:
            nicho = perguntar("Palavras-chave separadas por vírgula (ex.: racao,petshop,aquario)")
            if not nicho:
                print("Nenhuma palavra informada. Saindo.")
                return

    # 2) Gateway (padrão: todos — uma aba para cada gateway na planilha)
    alvo = escolher_gateway()
    todos = alvo == "todos"
    ritmo = SITES_POR_MINUTO // 2 if (produto and todos) else SITES_POR_MINUTO

    # 3) Fonte das lojas
    fontes = [
        "Automática (recomendado): lojas e distribuidoras dos sites mais acessados do Brasil",
        "Busca ampla: também sites sem 'loja/store/distribuidora' no nome (muito mais sites, demora horas)",
        "Minha própria lista (.txt com um site por linha)",
    ]
    fonte = escolher("De onde vêm as lojas?", fontes)
    nome = _slug(produto.nome if produto else (nicho or "todas_lojas"))
    alvo_slug = _alvo_slug(alvo)
    pasta = PASTA / "resultados" / f"{nome}_{alvo_slug}_{datetime.date.today():%Y%m%d}"
    pasta.mkdir(parents=True, exist_ok=True)
    lista = pasta / "sites.txt"

    if fonte == fontes[2]:
        caminho = perguntar("Caminho do arquivo .txt (pode arrastar o arquivo para esta janela)").strip('"')
        if not Path(caminho).is_file():
            print(f"Arquivo não encontrado: {caminho}")
            return
        sites = [l.strip() for l in Path(caminho).read_text(encoding="utf-8", errors="ignore").splitlines() if l.strip()]
        print("\nProcurando os sites que as varreduras dos últimos 6 meses já classificaram…")
        sep = _separar(sites, discover.classificados({discover.host(s) for s in sites}), alvo, nicho, produto)
        reuso, conferir, sites_conferir = sep.reuso, sep.conferir, sep.sites_conferir
        if reuso:  # os outros seguem na ordem da sua lista
            ja = {discover.host(r.site) for r in reuso}
            sites = [s for s in sites if discover.host(s) not in ja]
        _linhas_da_separacao(sep, alvo, produto, minha_lista=True)
        sugestao = len(sites)
    else:
        amplo = fonte == fontes[1]
        conhecidas = discover.lojas_conhecidas(None if todos else alvo) if produto else []
        print("\nBaixando a lista de sites mais acessados no Brasil (1-2 min na primeira vez)…")
        matcher = produto or (NichoMatcher.from_arg(nicho) if nicho else None)
        c0, c1, c2 = discover.crux_camadas("br", None, matcher, amplo=amplo)
        if produto and produto.nomes_site:  # o produto no nome ("filamento") antes das outras palavras ("3d")
            c0.sort(key=lambda d: not produto.match_domain(d, so_produto=True))
        conhecidas, c0, c1, c2 = _sem_repetidos([conhecidas, c0, c1, c2])
        candidatos = conhecidas + c0 + c1 + c2
        # já classificados nos últimos 6 meses: entram na planilha sem ler de novo; o tempo vai para os outros
        print("Procurando os sites que as varreduras dos últimos 6 meses já classificaram…")
        anteriores = discover.classificados({discover.host(s) for s in candidatos})
        sep = _separar(candidatos, anteriores, alvo, nicho, produto, set(conhecidas))
        reuso, conferir, sites_conferir = sep.reuso, sep.conferir, sep.sites_conferir
        # lidos em planilhas antigas (sem o .json) sem o gateway escolhido, ou que não são loja: fim da fila
        # (quem tem leitura num .json já foi separado acima)
        novos, fim_planilhas = _lidos_no_fim(
            [sep.novos], discover.ja_lidos(None if todos else alvo, jsons=False) - set(anteriores))
        del anteriores
        sites = sep.antes + novos + sep.fim + fim_planilhas
        quem = f"usam {alvo}" if not todos else "têm gateway identificado"
        print()
        if conhecidas:
            print(f"  {len(conhecidas):>7} lojas que já {quem} (de varreduras anteriores)")
        if produto:
            nomes = [f'"{w}"' for w in produto.no_dominio + produto.nomes_site] or [f'"{produto.nome}"']
            quais = ", ".join(nomes[:-1]) + f" ou {nomes[-1]}" if len(nomes) > 1 else nomes[0]
            print(f"  {len(c0):>7} sites com {quais} no nome")
            print(f"  {len(c1):>7} lojas e distribuidoras em geral (o produto é conferido em cada loja)")
            no_nome = f"loja, distribuidora ou {quais}"
        elif nicho:
            print(f"  {len(c0):>7} sites com o nicho no nome")
            print(f"  {len(c1):>7} lojas e distribuidoras em geral (o nicho é confirmado abrindo cada site)")
            no_nome = "loja, distribuidora ou o nicho"
        else:
            print(f"  {len(c1):>7} lojas e distribuidoras")
            no_nome = "loja ou distribuidora"
        if amplo:
            print(f"  {len(c2):>7} outros sites (a maioria não é loja e é descartada rápido)")
        print("  Desses:")
        _linhas_da_separacao(sep, alvo, produto, nunca=sep.nunca - len(fim_planilhas))
        if fim_planilhas:
            motivo = "não são loja" if todos else f"não usam {alvo}"
            print(f"  {len(fim_planilhas):>7} que planilhas antigas (sem o .json) dizem que {motivo}: ficam para o fim")
        if sep.antes:
            print(f"  As {len(sep.antes)} lojas que já {quem} vêm primeiro na fila.")
        if amplo:
            for linha in _fila_da_busca_ampla(sep.antes + novos, set(conhecidas).union(c0, c1), no_nome,
                                              quem if conhecidas else None):
                print(linha)
        sugestao = len(sep.antes) + len(novos)
        sugestao = (min(sugestao, 20000) if amplo else sugestao) or len(sites)
    if not sites and not reuso:
        print("Nenhum site encontrado." + ("" if fonte == fontes[2] else " Tente outras palavras-chave."))
        return
    if sites:
        fora = f" (fora os {len(reuso)} já classificados, que entram direto)" if reuso else ""
        print(f"\n{len(sites)} sites para ler{fora}. Os mais promissores e mais acessados são verificados primeiro.")
        print(f"Tempo estimado para {sugestao}: ~{_tempo(_custo(sites[:sugestao], sites_conferir), ritmo)} "
              f"(referência: 1000 sites ≈ "
              f"{_tempo(1000, ritmo)}, 5000 ≈ {_tempo(5000, ritmo)}).")
        print("A planilha vai sendo atualizada durante a varredura: dá para abrir antes de terminar.")
        limite = perguntar("Quantos sites verificar?"
                           + (" (sem contar os já classificados; 0 = nenhum novo)" if reuso else ""), str(sugestao))
        if limite.isdigit() and int(limite) > 0:
            sites = sites[: int(limite)]
        elif limite.strip() == "0" and reuso:
            # só a planilha com o que já foi classificado: lê só as lojas em que falta conferir o produto ou o
            # nicho (página inicial), para elas não ficarem de fora
            sites = [s for s in sites if s in sites_conferir]
    else:
        print(f"\nTodos os {len(reuso)} sites já foram classificados: a planilha sai com eles, sem ler nada de novo.")
    lista.write_text("\n".join(sites) + "\n", encoding="utf-8")

    # 4) Sites que bloqueiam o robô
    print("\nAlguns sites recusam robôs. No fim da varredura, os que demoraram são lidos de novo, mais devagar,")
    print("e os que recusaram abrem no seu navegador (Edge ou Chrome): uma janela lê esses sites SOZINHA, 6 de")
    print("cada vez, sem você clicar em nada. Os que pedirem a verificação \"não sou robô\" ficam separados, e no")
    print("fim eu pergunto se você quer clicar neles (é opcional).")
    usar_navegador = sim_nao("Abrir no navegador, no fim, os sites que recusarem o robô?", True)

    # 5) Varredura (a planilha é refeita a cada 500 sites; pode abrir quando quiser)
    planilha = pasta / f"prospeccao_{nome}_{alvo_slug}.xlsx"
    bruto = pasta / "varredura"
    args_planilha = [str(bruto) + ".json", "-o", str(planilha), "--alvo", alvo, "--so-alvo"]
    if nicho:
        args_planilha += ["--nicho", nicho]
    if produto:
        args_planilha += ["--produto", produto.texto]
    if nomes_site:
        args_planilha += ["--nomes-site", nomes_site]
    _salvar_busca(pasta, alvo, produto, nicho, nomes_site, args_planilha)

    def atualizar_planilha():
        try:
            compilar.main(args_planilha + ["--quieto"])
        except Exception:  # nunca interrompe a varredura por causa da planilha
            pass

    mais = f" + {len(reuso)} já classificados" if reuso else ""
    tempo = f" (~{_tempo(_custo(sites, sites_conferir), ritmo)})" if sites else ""
    print(f"\nVerificando {len(sites)} sites{mais}{tempo}. Pode deixar a janela aberta.")
    print(f"Planilha (atualizada a cada 500 sites): {planilha}")
    print("Se quiser parar antes: feche esta janela (X) ou aperte Ctrl+C. Salvo o que já foi lido e abro a planilha.\n")
    AF.planilha(args_planilha)  # fechar a janela daqui em diante: salva e abre a planilha com o que já foi lido
    args = [str(lista), "--alvo", alvo, "--so-lojas", "--tela-so-alvo", "-w", "24", "-o", str(bruto),
            "--formatos", "json"]
    if nicho:
        args += ["--nicho", nicho]
    if produto:
        args += ["--produto", produto.texto]
    if usar_navegador:  # sozinho: sem pedir clique (a rodada de cliques, opcional, fica para o fim)
        from prospector import navegador as NV

        args += ["--navegador", "--navegador-espera", "0", "--navegador-abas", str(NV.ABAS_SOZINHO)]
    scraper.main(args, ao_salvar=atualizar_planilha, anteriores=reuso + conferir)

    # 6) Planilha final
    print()
    planilha = compilar.main(args_planilha)

    # 7) Os sites que pediram a verificação "não sou robô" no navegador: você clica neles, se quiser
    quando = "todos" if todos else "alvo"
    nicho_m = NichoMatcher.from_arg(nicho) if nicho else None
    if usar_navegador:
        cliques = rodada_de_cliques([args_planilha[0]], alvo, nicho_m, produto, quando, pasta,
                                    args_planilha=args_planilha)
        if cliques:
            args_planilha = _com_json(args_planilha, cliques)
            planilha = _montar_planilha(args_planilha)

    # 8) Conferir na tela de pagamento as lojas que só mostram selo (você navega até ela; o programa lê)
    extra = passe_de_pagamento(args_planilha[: args_planilha.index("-o")], alvo, nicho_m, produto, quando, pasta,
                               args_planilha)
    if extra:
        # a varredura inteira + as lojas conferidas por último (o compilar deixa o arquivo mais à direita vencer)
        planilha = _montar_planilha(_com_json(args_planilha, extra))

    print("\n" + "=" * 64)
    print(f"  PRONTO! Planilha: {planilha}")
    if todos:
        quem = f" que vendem {produto.nome}" if produto else (" do nicho" if nicho else "")
        print(f"  Aba \"Resumo\": quantas lojas{quem} usam cada gateway (clique para abrir a aba dele).")
        print("  Uma aba para cada gateway (Rede, Cielo, Getnet, Mercado Pago…), com as lojas que usam ele.")
        if produto:
            print(f"  Aba \"{produto.nome}\": todas as lojas que vendem {produto.nome}, com o gateway de cada uma.")
    elif produto:
        print(f"  Aba \"{alvo} - {produto.nome}\": lojas com {alvo} que vendem {produto.nome}.")
    else:
        print("  Abas: lojas com o gateway" + (" (no nicho e em outros nichos)" if nicho else "")
              + ", sites para verificar no navegador e Legenda.")
    print("  Colunas pix / cartao_credito / cartao_parcelado / boleto…: qual gateway faz cada meio.")
    print("=" * 64)
    abrir(planilha)
    AF.concluido()


if __name__ == "__main__":
    AF.instalar()  # fechar a janela (X) no meio do trabalho: salva tudo e abre a planilha sozinho
    try:
        main()
    except (KeyboardInterrupt, Cancelado):
        if not AF.terminar_aqui():  # Ctrl+C no meio: salva, monta e abre a planilha na hora
            print("\nCancelado. Abra o INICIAR.bat de novo quando quiser.")
    except BaseException:
        if not AF.janela_fechando():
            raise
        AF.esperar()  # a janela está fechando: deixa o salvamento terminar antes de o programa sair
    else:
        AF.esperar()
