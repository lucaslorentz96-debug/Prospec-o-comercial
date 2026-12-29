"""Junta os .json de várias varreduras numa planilha única, com abas por interesse comercial.

Uso:
    python -m prospector.compilar antigo.json recente.json -o resultados/prospeccao_final.xlsx
    python -m prospector.compilar varredura.json -o planilha.xlsx --nicho suplementos --so-alvo
    python -m prospector.compilar varredura.json -o planilha.xlsx --produto monitor --so-alvo
    python -m prospector.compilar varredura.json -o planilha.xlsx --alvo Rede --produto monitor
    (quando um site aparece em mais de um arquivo, vale o do arquivo mais à direita)

Abas geradas com --alvo todos (padrão):
  Resumo                 quantas lojas usam cada gateway, com link para a aba de cada um
  <gateway>              uma aba para cada gateway (Rede, Cielo, Getnet, Mercado Pago…): as lojas que usam ele
                         (com --produto: só as que vendem o produto; com --nicho: só as do nicho)
  <produto>              todas as lojas que vendem o produto, com o gateway de cada uma  [com --produto]
  conferir <produto>     lojas com gateway que não deixam conferir o produto  [com --produto]
  Outros nichos          lojas com gateway fora do nicho: prospects extras  [com --nicho]
Abas geradas com --alvo <gateway> (ex.: --alvo Rede):
  <alvo> - <nicho>       lojas do nicho que usam o gateway-alvo (sim, instalado, selo e provável)  [com --nicho]
  <alvo> - outros nichos lojas de outros nichos que usam o gateway-alvo: prospects extras  [com --nicho]
  <alvo> - <produto>     lojas com o gateway-alvo que vendem o produto (ex.: Rede - monitor)  [com --produto]
  <alvo>                 lojas que usam o gateway-alvo; com --produto, todas elas, primeiro as que vendem o
                         produto (as outras também são prospects)  [sem --nicho]
  <alvo> - conferir <produto>  lojas com o gateway-alvo que não deixam conferir o produto  [com --produto]
Sempre:
  Gateway identificado   lojas com gateway confirmado, instalado ou com selo — útil para ofertar troca de adquirente
  Verificar manualmente  lojas que bloquearam o robô (anti-bot/403); com --nicho, só as do nicho ou de
                         plataformas com integração nativa do alvo (ex.: Wbuy)
  Todos                  tudo, sem duplicatas
  Legenda                o que significa cada coluna e cada rótulo
"""
from __future__ import annotations

import argparse
import json
import os
import re
import time
from pathlib import Path
from urllib.parse import urlparse

from . import signatures as S
from .discover import NAO_LOJAS
from .meios import COLUNAS as MEIOS
from .produto import Produto

COLS = ["site", "titulo", "nicho", "usa_alvo", "evidencia_alvo", "gateways", *MEIOS, "plataforma", "emails",
        "telefones", "whatsapp", "instagram", "cnpj", "status", "observacao", "descricao", "url_final"]
COLS_PRODUTO = ["vende_produto", "produtos_achados"]  # entram depois de "titulo" na busca por produto
ROTULOS_ANTIGOS = {"(forte)": "(confirmado)", "(media)": "(selo)", "(fraca)": "(provável)"}
USO = {"sim": 0, "instalado": 1, "selo": 2, "provavel": 3, "nao": 4}  # usa_alvo, do mais certo para o menos
VENDE = {"sim": 0, "provavel": 1, "nao_verificado": 2}  # vende_produto: primeiro quem vende (o resto depois)
COM_ALVO = ("sim", "instalado", "selo", "provavel")
ORDEM_NIVEL = {"confirmado": 0, "instalado": 1, "selo": 2, "provável": 3}
_SO_SELO = re.compile(r"^(?:selo/imagem '|texto ')")
# evidência de forma de pagamento ATIVA (lista da plataforma, ícones da Tray, Shopify Payments, link/formulário
# de pagamento, configuração de pagamento da página), nas leituras novas e nas antigas
_ATIVO = re.compile(r"forma de pagamento ativa|meio de pagamento ativo|link/formulário de pagamento|pag_peq|"
                    r"shopifypaymentsenabled")


def _so_selo(evidencia: str) -> bool:
    """Evidência só de selo/frase (sem integração): leituras antigas chamavam isso de "confirmado"."""
    partes = [p for p in (evidencia or "").split(" | ") if p]
    return bool(partes) and all(_SO_SELO.match(p) for p in partes)


def _so_instalado(evidencia: str) -> bool:
    """Leitura antiga "confirmada" sem forma de pagamento ativa (só o script, plugin ou endereço do gateway no
    site): hoje isso é "instalado" — o app pode estar instalado e desligado."""
    partes = [p for p in (evidencia or "").split(" | ") if p]
    return bool(partes) and not any(_ATIVO.search(p) for p in partes)


def _rank_gw(r: dict) -> int:
    gw = r.get("gateways", "")
    return next((i for i, n in enumerate(("(confirmado)", "(instalado)", "(selo)")) if n in gw), 3)


def _still_valid(row: dict, alvo: str) -> bool:
    """Reaplica os filtros de falso positivo atuais à evidência (útil para resultados antigos)."""
    if row.get("usa_alvo") == "nao" or alvo != "Rede":
        return row.get("usa_alvo") != "nao"
    ev = row.get("evidencia_alvo", "")
    strong = re.search(r"checkout|plugin|meio de pagamento ativo|woo-rede|userede|maxipago|integration-rede|"
                       r"integracao-erede", ev, re.I)
    if strong:
        return True
    parts = [p for p in ev.split(" | ") if p]
    return any(not S.REDE_FALSE_POSITIVE.search(p.split(" @ ")[0]) for p in parts)


_INVISIVEIS = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f]")  # caracteres de controle: a planilha não aceita


def _conserta(t: str) -> str:
    """Acentos trocados de leituras antigas: "PreÃ§o" → "Preço"."""
    if t and re.search("Ã[\u0080-\u00bf\u0152\u0153\u0160\u0161\u0178\u017d\u017e\u2013\u2014\u2018-\u201e\u2020-\u2022\u2026\u2030\u2039\u203a\u20ac\u2122]", t):
        for enc in ("cp1252", "latin-1"):
            try:
                return t.encode(enc).decode("utf-8")
            except (UnicodeEncodeError, UnicodeDecodeError):
                continue
    return t


def _host(url: str) -> str:
    host = re.sub(r":(?:443|80)$", "", (urlparse(url).netloc or "").lower())
    return re.sub(r"^www\d?\.", "", host)


def _chave(r: dict) -> str:
    """Identifica a loja: pelo endereço final quando o site foi lido (lojacafearoma → cafearoma = mesma loja).

    Sites bloqueados ficam pelo próprio endereço: todos os da Wbuy terminam na mesma página de verificação.
    """
    if r.get("status") == "ok" and r.get("url_final"):
        return _host(r["url_final"]) or _host(r["site"])
    return _host(r["site"])


def load(paths: list[str]) -> list[dict]:
    rows: dict[str, dict] = {}
    chave_do_site: dict[str, str] = {}  # endereço lido → chave da linha que ele gerou
    for p in paths:
        for r in json.loads(Path(p).read_text(encoding="utf-8")):
            for k, v in r.items():  # ex.: um caractere invisível na descrição do site derrubava a planilha
                if isinstance(v, str) and _INVISIVEIS.search(v):
                    r[k] = _INVISIVEIS.sub(" ", v)
            r["site"] = re.sub(r":(?:443|80)(?=/|$)", "", r["site"])  # https://loja.com.br:443/ = https://loja.com.br/
            r["titulo"] = re.sub(r"(?i)\s*[-|–:]?\s*(?:verificando acesso|just a moment|attention required).*$", "",
                                 _conserta(r.get("titulo") or "")).strip()
            r["descricao"] = _conserta(r.get("descricao") or "")
            key = _chave(r)
            r.setdefault("usa_alvo", r.pop("usa_rede", "nao"))
            r.setdefault("evidencia_alvo", r.pop("evidencia_rede", ""))
            gw = r.get("gateways", "")
            for velho, novo in ROTULOS_ANTIGOS.items():
                gw = gw.replace(velho, novo)
            if r.get("usa_alvo") == "sim" and _so_selo(r.get("evidencia_alvo", "")):
                # leitura antiga: o gateway-alvo era "confirmado" só pelo selo ou por uma frase
                r["usa_alvo"] = "selo"
                if r.get("alvo"):
                    gw = gw.replace(f"{r['alvo']} (confirmado)", f"{r['alvo']} (selo)")
            elif r.get("usa_alvo") == "sim" and _so_instalado(r.get("evidencia_alvo", "")):
                # leitura antiga: "confirmado" só porque o site carrega o script/plugin do gateway
                r["usa_alvo"] = "instalado"
                if r.get("alvo"):
                    gw = gw.replace(f"{r['alvo']} (confirmado)", f"{r['alvo']} (instalado)")
            if "pix" not in r and "Nuvem Pago" in gw:
                # leituras de antes das colunas por meio de pagamento contavam a etiqueta "nuvempay-logo", que a
                # Nuvemshop põe em todas as lojas: não dizem se a loja usa o Nuvem Pago
                gw = "; ".join(p for p in gw.split("; ") if not p.startswith("Nuvem Pago"))
            r["gateways"] = gw
            site = _host(r["site"])
            if NAO_LOJAS.search(key + ".") or NAO_LOJAS.search(site + "."):
                continue  # marketplaces, plataformas e os próprios gateways não são prospects
            # O mesmo endereço relido com outro destino (estava bloqueado e agora abriu, ou passou a
            # redirecionar): a leitura antiga sai, senão a loja aparece duas vezes, uma com dados velhos.
            antes = chave_do_site.get(site)
            if antes is not None and antes != key and antes in rows and _host(rows[antes]["site"]) == site:
                velho = rows[antes]
                if r.get("status") != "ok" and velho.get("status") == "ok":
                    continue  # a nova leitura falhou e a antiga não: fica a antiga
                del rows[antes]
                if velho.get("nicho") and not r.get("nicho"):
                    r["nicho"] = velho["nicho"]
            old = rows.get(key)
            # arquivos posteriores prevalecem (passe a varredura mais recente por último),
            # exceto quando a nova leitura falhou e a antiga não
            if old is None or r.get("status") == "ok" or old.get("status") != "ok":
                if old and old.get("nicho") and not r.get("nicho"):
                    r["nicho"] = old["nicho"]
                rows[key] = r
                chave_do_site[site] = key
    return list(rows.values())


_NIVEL = re.compile(r"^(.+?) \((confirmado|instalado|selo|provável)\)$")
ABAS_FIXAS = {"resumo", "gateway identificado", "verificar manualmente", "todos", "legenda"}


def niveis(r: dict) -> dict[str, str]:
    """'Rede (confirmado); Cielo (selo)' → {'Rede': 'confirmado', 'Cielo': 'selo'}.

    Leituras antigas feitas com a Rede como alvo passam de novo pelo filtro de falso positivo da Rede."""
    out = {}
    for parte in (r.get("gateways") or "").split("; "):
        m = _NIVEL.match(parte.strip())
        if m:
            out[m.group(1)] = m.group(2)
    if ("Rede" in out and (r.get("alvo") or "Rede") == "Rede" and r.get("usa_alvo") in COM_ALVO
            and not _still_valid(r, "Rede")):
        del out["Rede"]
    return out


def _nome_aba(nome: str) -> str:
    return re.sub(r"[\[\]:*?/\\]", " ", nome).strip()[:31]


NIVEIS_TXT = (
    "confirmado = o gateway está ATIVO na loja: aparece na lista de formas de pagamento que a própria plataforma "
    "monta com a configuração da loja (checkout do WooCommerce, janela de parcelas e vitrine da Nuvemshop, tabela "
    "\"Formas de pagamento\" e ícones de pagamento da Tray, simulador de pagamento da Irroba, Shopify Payments "
    "ligado, botão PayPal do Shopify), ou a página manda o pagamento para ele (link ou formulário de pagamento do "
    "gateway, configuração de pagamento da página). É a prova mais forte. "
    "instalado = o site carrega o sistema do gateway (script, SDK, plugin, app ou módulo), mas não deu para ver a "
    "lista de formas de pagamento ativas: quase sempre é o gateway em uso, mas pode ser um app instalado e desligado "
    "(ex.: app do Asaas na Nuvemshop com o Mercado Pago cobrando). "
    "selo = a loja mostra o logo/selo dele na área de formas de pagamento, ou escreve \"pagamento processado pela "
    "X\": é o que a loja diz, mas o selo pode estar lá sem o gateway em uso (tema antigo, selo de enfeite). "
    "provável = indício: o nome aparece no texto perto de palavras de pagamento, ou só no código do site (sem "
    "carregar nada dele), ou o app/plugin está instalado mas NÃO aparece entre as formas de pagamento ativas "
    "(está desligado ou só sobrou instalado). Confira no site.")


def legenda(alvo: str, nicho: str | None, plats: list[str], produto: str | None = None) -> list[tuple[str, str]]:
    todos = alvo == "todos"
    itens_produto = [
        ("vende_produto",
         "sim = achamos o produto na loja (link na vitrine/menu, busca da loja ou mapa do site); provavel = a "
         "palavra aparece no texto, mas sem link de produto; nao = a busca da loja ou o mapa do site não têm o "
         "produto; nao_verificado = a loja não deixa conferir (sem mapa do site e busca proibida para robôs)."),
        ("produtos_achados", "Quantos produtos achamos e exemplos com o link (dá para clicar e conferir)."),
    ] if produto else []
    if todos:
        so = f" e vendem {produto}" if produto else (f", só as do nicho {nicho}" if nicho else "")
        abas = [
            ("Aba \"Resumo\"", "Quantas lojas usam cada gateway" + so + ". Clique no nome do gateway para abrir a "
             "aba dele."),
            ("Abas com o nome do gateway",
             "Uma aba para cada gateway (Rede, Cielo, Getnet, Stone, Mercado Pago, PagBank…) com as lojas que usam "
             "ele" + so + ". Uma loja com 2 gateways aparece nas 2 abas."),
            ("uso", NIVEIS_TXT),
        ]
        if produto:
            abas += [(f"Aba \"{produto}\"", f"Todas as lojas que vendem {produto}, com o gateway de cada uma "
                      "(também as que não mostram o gateway)."),
                     (f"Aba \"conferir {produto}\"", f"Lojas com gateway identificado que não deixam conferir se "
                      f"vendem {produto} (sem mapa do site e busca proibida para robôs): abra o site e procure.")]
        elif nicho:
            abas += [("Aba \"Outros nichos\"",
                      f"Lojas com gateway que não são do nicho {nicho}: prospects extras que a varredura encontrou.")]
        return abas + itens_produto + _legenda_comum(alvo, nicho, plats)
    abas = [(f"Aba \"{alvo} - {produto}\"",
             f"Lojas que usam a {alvo} E vendem {produto} (a prioridade da busca). Verde = gateway confirmado; "
             "verde-claro = instalado; azul = só o selo; amarelo = provável."),
            (f"Aba \"{alvo}\"",
             f"Todas as lojas que usam a {alvo}: primeiro as que vendem {produto}, depois as outras, que também são "
             f"prospects (vende_produto = nao: a busca da loja e o mapa do site não têm {produto})."),
            (f"Aba \"{alvo} - conferir {produto}\"",
             f"Lojas com a {alvo} que não deixam conferir se vendem {produto} (sem mapa do site e busca proibida "
             "para robôs): abra o site e procure."),
            ] if produto else []
    return abas + itens_produto + [
        ("usa_alvo = sim",
         f"Confirmado: a {alvo} está ATIVA na loja. Ela aparece na lista de formas de pagamento que a própria "
         f"plataforma monta com a configuração da loja (checkout do WooCommerce, janela de parcelas e vitrine da "
         f"Nuvemshop, tabela \"Formas de pagamento\" e ícones de pagamento da Tray, simulador de pagamento da "
         f"Irroba), ou a página manda o pagamento para a {alvo} (link ou formulário de pagamento). É a prova mais "
         f"forte."),
        ("usa_alvo = instalado",
         f"O site carrega o sistema da {alvo} (script, SDK, plugin, app ou módulo), mas a loja não mostra a lista de "
         f"formas de pagamento ativas para conferir. Quase sempre a {alvo} está em uso, mas pode ser um app "
         f"instalado e desligado. Na dúvida, veja o checkout."),
        ("usa_alvo = selo",
         f"A loja mostra o logo/selo da {alvo} na área de formas de pagamento, ou escreve \"pagamento processado "
         f"pela {alvo}\". É o que a loja diz, mas o selo pode estar lá sem a {alvo} em uso (tema antigo, selo de "
         f"enfeite). Confira antes de usar como certeza."),
        ("usa_alvo = provavel",
         f"Indício: o nome {alvo} aparece no texto perto de palavras de pagamento, ou só no código do site (sem "
         f"carregar nada da {alvo}), ou o plugin/app da {alvo} está instalado mas NÃO aparece entre as formas de "
         f"pagamento ativas (está desligado ou só sobrou instalado). Confira no site."),
        ("evidencia_alvo",
         f"Onde e como a {alvo} foi encontrada, com o endereço da página. A primeira é a que dá o nível: \"forma "
         f"de pagamento ativa…\" = confirmado; \"o site carrega…\" ou \"plugin WordPress…\" = instalado; "
         f"\"selo/imagem…\" = selo; \"o código do site cita…\" ou \"não está entre as formas de pagamento "
         f"ativas\" = provável."),
        *_legenda_comum(alvo, nicho, plats),
        *([(f"Aba \"{alvo} - outros nichos\"",
            f"Lojas com {alvo} que não são do nicho {nicho}: prospects extras que a varredura encontrou.")]
          if nicho else []),
        ("Cores", "Verde = confirmado (sim). Verde-claro = instalado. Azul = só o selo. Amarelo = provável."),
    ]


def _legenda_comum(alvo: str, nicho: str | None, plats: list[str]) -> list[tuple[str, str]]:
    todos = alvo == "todos"
    return [
        ("gateways",
         "Todos os gateways/adquirentes achados no site. "
         + ("(confirmado), (instalado), (selo) e (provável): mesmas regras da coluna \"uso\"." if todos else
            "(confirmado) = mesma regra do \"sim\"; (instalado) = do \"instalado\"; (selo) = do \"selo\"; "
            "(provável) = do \"provável\".")),
        ("pix / cartao_credito / cartao_debito / boleto",
         "Qual gateway faz cada meio de pagamento. Sem marca = visto na própria loja (formas ativas no checkout "
         "do WooCommerce, janela de parcelas da Nuvemshop, tabela \"Formas de pagamento\" e selos \"Pix - Vindi\" "
         "da Tray). Na Nuvemshop, o checkout aceita um gateway só por forma de pagamento e o Nuvem Pago fica com "
         "as dele: os outros apps instalados ficam com o que sobra (ex.: Nuvem Pago no cartão e no Pix, Asaas só no "
         "boleto) ou aparecem como opção externa. "
         "(checkout) = o cliente é levado à página do gateway e escolhe lá (cartão, Pix ou boleto). "
         "(provável) = deduzido (ex.: o site cita a Rede e a Rede é adquirente de cartão). Vazio = o site não mostra."),
        ("cartao_parcelado",
         "Gateway que processa o cartão parcelado (o mesmo do cartão de crédito) e as condições vistas no site: "
         "\"até 12x sem juros\", \"até 12x (6x sem juros)\" = 12 parcelas, sem juros até a 6ª. As parcelas "
         "dependem do preço do produto lido, então podem ser maiores em produtos mais caros."),
        ("parcelado_sem_cartao",
         "Pix parcelado / boleto parcelado / crediário: Pagaleve, Koin, Linha de Crédito do Mercado Pago…"),
        ("outros_meios",
         "PayPal, PicPay, carteiras (Google Pay, saldo PagBank), transferência, pagamento na entrega, pedido pelo "
         "WhatsApp, orçamento…"),
        ("adquirente própria",
         "Na Tray, bandeiras de cartão SEM gateway no nome (\"Cartão Visa\" em vez de \"Cartão Visa - Vindi\") = "
         "a loja contratou uma adquirente direto (Rede, Cielo, Getnet…). Se o site citar qual, aparece o nome dela."),
        ("não identificado (…)",
         "Plugin de pagamento que não conhecemos; entre parênteses, o código dele no checkout (dá para pesquisar)."),
        ("Por que 2 ou mais gateways?",
         "É comum: um adquirente para cartão (ex.: Rede, Cielo, Getnet) + outro para Pix/boleto (ex.: Mercado Pago, "
         "PagBank, Asaas) + botão PayPal ou Pix parcelado; plataformas como Tray e Nuvemshop também oferecem o "
         "próprio meio de pagamento. Plugin ou app antigo ainda instalado também aparece: como \"provável\" quando "
         "a lista de formas ativas mostra que ele está desligado, ou como \"instalado\" quando não dá para ver a "
         "lista."),
        ("nicho", "Palavras do nicho achadas no endereço, no título ou nos textos do site. Vazio = outro nicho."),
        ("plataforma", "Sistema da loja (WooCommerce, Tray, Wbuy, Nuvemshop…), pelo código do site ou pelo DNS."),
        ("status",
         "ok = site lido. bloqueado_antibot = o site exige verificação \"não sou robô\" (o programa não contorna). "
         "http_403 = o site recusou o robô. fora_do_ar = o endereço não existe ou o servidor não responde. "
         "bloqueado_robots = o site não permite robôs (robots.txt). erro = falha de conexão ou de certificado."),
        ("observacao",
         "Como o site foi lido: \"lido na 2ª tentativa\" (mais devagar), \"lido pelo navegador\" (aberto no Edge/"
         "Chrome), \"depois da sua verificação\" (você clicou no \"não sou robô\"), ou por que não foi lido, com "
         "quem recusou entre parênteses: \"recusou o robô (Cloudflare)\", \"o site recusou também (Tray)\"."),
        ("Aba \"Verificar manualmente\"",
         "Sites que recusaram o robô, e também o navegador quando ele foi usado (ex.: lojas Wbuy mostram "
         "\"Verificando acesso…\"). "
         "Para lê-los: no assistente (INICIAR.bat), escolha \"Ler sozinho … os sites que recusaram o robô\" — o "
         "robô tenta de novo, devagar, e o Edge/Chrome lê o resto sozinho; no fim, se quiser, você clica nos que "
         "pedirem \"não sou robô\". Ou clique no site, role até o rodapé e veja as formas de pagamento. Vêm "
         "primeiro as lojas das plataformas "
         + (f"{', '.join(plats)}" if todos else f"com integração nativa com a {alvo} ({', '.join(plats)})")
         + (f" e os sites do nicho {nicho}." if nicho else ".")),
        ("Aba \"Gateway identificado\"",
         "Todas as lojas com pelo menos um gateway confirmado, instalado ou com selo, numa aba só (útil para "
         "ofertar troca de adquirente). As confirmadas vêm primeiro."),
        *([("Cores", "Nas abas de gateway: verde = confirmado; verde-claro = instalado; azul = só o selo; "
                     "amarelo = provável.")]
          if todos else []),
    ]


def salvar_planilha(wb, saida: Path) -> Path:
    """Salva sem deixar planilha pela metade (grava ao lado e troca no fim: se a janela fechar no meio, fica a
    anterior inteira). Se ela estiver aberta no Excel (arquivo travado), salva como _novo, _novo2…"""
    saida.parent.mkdir(parents=True, exist_ok=True)
    for velho in saida.parent.glob(saida.name + ".*.salvando"):  # sobra de um salvamento cortado no meio
        try:
            velho.unlink()
        except OSError:
            pass
    tmp = saida.with_name(f"{saida.name}.{os.getpid()}.salvando")
    wb.save(tmp)
    nomes = [saida] + [saida.with_name(f"{saida.stem}_novo{i if i > 1 else ''}{saida.suffix}") for i in range(1, 10)]
    for i, destino in enumerate(nomes):
        for tentativa in range(2 if i == 0 else 1):  # o nome certo: tenta de novo (antivírus lendo o arquivo)
            try:
                os.replace(tmp, destino)
                return destino
            except PermissionError:
                if tentativa == 0 and i == 0:
                    time.sleep(0.5)
    destino = saida.with_name(f"{saida.stem}_{time.strftime('%Y%m%d_%H%M%S')}{saida.suffix}")
    os.replace(tmp, destino)
    return destino


def main(argv=None) -> Path:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("jsons", nargs="+")
    ap.add_argument("-o", "--saida", default="resultados/prospeccao_final.xlsx")
    ap.add_argument("--alvo", default="todos",
                    help="gateway em destaque (ex.: Rede) ou todos (padrão: uma aba para cada gateway + Resumo)")
    ap.add_argument("--nicho", help="nome do nicho pesquisado: separa as lojas do nicho das de outros nichos")
    ap.add_argument("--produto", help="palavra-chave do produto pesquisado (ex.: monitor): aba só com quem vende")
    ap.add_argument("--nomes-site", help="outras palavras do nome dos sites desse produto (ex.: 3d): os sites "
                                         "bloqueados com elas no nome entram em 'Verificar manualmente'")
    ap.add_argument("--plataformas-alvo", default="Wbuy,Tray,iSET,Webstore,Fastcommerce",
                    help="plataformas com integração nativa do alvo, destacadas em 'Verificar manualmente'")
    ap.add_argument("--so-alvo", action="store_true",
                    help="planilha só com as abas principais (o gateway-alvo, ou Resumo + uma aba por gateway) e "
                         "os sites a verificar")
    ap.add_argument("--quieto", action="store_true", help="não imprime o resumo")
    a = ap.parse_args(argv)

    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Font, PatternFill
    from openpyxl.utils import get_column_letter
    from openpyxl.worksheet.hyperlink import Hyperlink

    rows = load(a.jsons)
    todos = a.alvo.lower() in ("todos", "qualquer")
    if todos:
        a.alvo = "todos"
    for r in rows:
        if r.get("usa_alvo") != "nao" and not _still_valid(r, a.alvo):
            r["usa_alvo"], r["evidencia_alvo"] = "nao", ""
        r["_niveis"] = niveis(r)
    vende = {"sim": 0, "provavel": 1}
    rows.sort(key=lambda r: (0 if todos else USO.get(r.get("usa_alvo"), 5), vende.get(r.get("vende_produto"), 2),
                             not r.get("nicho"), _rank_gw(r), r["site"]))
    plats = [p.strip() for p in a.plataformas_alvo.split(",") if p.strip()]
    na_plat = lambda r: any(p in r.get("plataforma", "") for p in plats)  # noqa: E731
    produto = Produto(a.produto) if a.produto else None
    if produto is not None and a.nomes_site:
        produto.usar_nomes_de_site(a.nomes_site)

    com_alvo = [r for r in rows if r.get("usa_alvo") in COM_ALVO]
    abas: dict[str, list[dict]] = {}
    gw_da_aba: dict[str, str] = {}  # com --alvo todos: aba → gateway dela

    def nova_aba(nome: str, lista: list[dict], gw: str | None = None):
        nome = base = _nome_aba(nome) or "Lojas"
        n = 2
        while nome.lower() in {x.lower() for x in abas} | ABAS_FIXAS:
            nome = f"{base[:26]} ({n})"
            n += 1
        abas[nome] = lista
        if gw:
            gw_da_aba[nome] = gw

    if todos:
        base = rows
        if produto is not None:
            base = [r for r in rows if r.get("vende_produto") in ("sim", "provavel")]
            nova_aba(produto.nome, base)
        elif a.nicho:
            base = [r for r in rows if r.get("nicho")]
        por_gw: dict[str, list[dict]] = {}
        for r in base:
            for gw in r["_niveis"]:
                por_gw.setdefault(gw, []).append(r)
        for gw in sorted(por_gw, key=lambda g: (-len(por_gw[g]), g.lower())):
            nova_aba(gw, sorted(por_gw[gw], key=lambda r: (ORDEM_NIVEL.get(r["_niveis"][gw], 4),
                                                         vende.get(r.get("vende_produto"), 2), r["site"])), gw)
        if produto is not None:
            conferir = [r for r in rows if r["_niveis"] and r.get("vende_produto") == "nao_verificado"]
            if conferir:
                nova_aba(f"conferir {produto.nome}", conferir)
        elif a.nicho:
            nova_aba("Outros nichos", [r for r in rows if r["_niveis"] and not r.get("nicho")])
    elif produto is not None:
        vendem = [r for r in rows if r.get("vende_produto") in ("sim", "provavel")]
        nova_aba(f"{a.alvo} - {produto.nome}", [r for r in vendem if r.get("usa_alvo") in COM_ALVO])
        # todas as lojas com o gateway, primeiro as que vendem o produto: a busca é a prioridade, mas as outras
        # lojas com o gateway também são prospects
        nova_aba(a.alvo, sorted(com_alvo, key=lambda r: (VENDE.get(r.get("vende_produto"), 3),
                                                          USO.get(r.get("usa_alvo"), 5), r["site"])))
        conferir = [r for r in com_alvo if r.get("vende_produto") == "nao_verificado"]
        if conferir:
            nova_aba(f"{a.alvo} - conferir {produto.nome}", conferir)
    elif a.nicho:
        nova_aba(f"{a.alvo} - {a.nicho}", [r for r in com_alvo if r.get("nicho")])
        nova_aba(f"{a.alvo} - outros nichos", [r for r in com_alvo if not r.get("nicho")])
    else:
        nova_aba(a.alvo, com_alvo)
    principais = list(abas)
    abas["Gateway identificado"] = sorted((r for r in rows if _rank_gw(r) < 3), key=_rank_gw)
    bloqueados = [r for r in rows if r.get("status", "").startswith(("bloqueado_antibot", "http_403"))]
    if produto is not None:
        bloqueados = [r for r in bloqueados if produto.match_domain(_host(r["site"])) or na_plat(r)]
    elif a.nicho:
        bloqueados = [r for r in bloqueados if r.get("nicho") or na_plat(r)]
    abas["Verificar manualmente"] = sorted(bloqueados, key=lambda r: (not na_plat(r), not r.get("nicho"), r["site"]))
    abas["Todos"] = rows
    cols = COLS
    if todos:  # sem gateway-alvo: as colunas usa_alvo/evidencia_alvo não se aplicam
        cols = [c for c in cols if c not in ("usa_alvo", "evidencia_alvo")]
    if produto is not None:
        cols = cols[:2] + COLS_PRODUTO + cols[2:]
    if a.so_alvo:
        abas = {k: v for k, v in abas.items() if k in principais or k == "Verificar manualmente"}
        if not todos:
            cols = [c for c in cols if c != "gateways"]
    cols_gw = cols[:cols.index("nicho")] + ["uso"] + cols[cols.index("nicho"):]  # abas de um gateway

    wb = Workbook()
    wb.remove(wb.active)
    cab = PatternFill("solid", fgColor="1F3A5F")
    cores = {"sim": "D9F2E3", "instalado": "EDF7E1", "selo": "DDEBF7", "provavel": "FFF4CE",
             "confirmado": "D9F2E3", "provável": "FFF4CE"}  # verde / verde-claro / azul / amarelo
    link = Font(color="0563C1", underline="single")

    def cabecalho(ws, nomes):
        ws.append(nomes)
        for c in ws[1]:
            c.font = Font(bold=True, color="FFFFFF")
            c.fill = cab

    if gw_da_aba:
        ws = wb.create_sheet("Resumo")
        quais = (f"que vendem {produto.nome}" if produto is not None
                 else f"do nicho {a.nicho}" if a.nicho else "")
        cabecalho(ws, ["gateway", f"lojas {quais}".strip(), *ORDEM_NIVEL])
        for nome, gw in gw_da_aba.items():
            conta = {n: sum(r["_niveis"][gw] == n for r in abas[nome]) for n in ORDEM_NIVEL}
            ws.append([gw, len(abas[nome]), *conta.values()])
            c = ws.cell(row=ws.max_row, column=1)
            c.hyperlink, c.font = Hyperlink(ref=c.coordinate, location=f"'{nome}'!A1"), link
        ws.append([])
        ws.append(["Clique no nome do gateway para abrir a aba dele. Uma loja com 2 gateways conta nos 2."])
        for col, w in zip("ABCDEF", (28, 24, 14, 14, 14, 14)):
            ws.column_dimensions[col].width = w
        ws.freeze_panes = "A2"
    for nome, lista in abas.items():
        gw = gw_da_aba.get(nome)
        cols_aba = cols_gw if gw else cols
        ws = wb.create_sheet(nome)
        cabecalho(ws, cols_aba)
        for r in lista:
            uso = r["_niveis"].get(gw, "") if gw else ""
            ws.append([uso if k == "uso" else ("" if r.get(k) is None else r.get(k)) for k in cols_aba])
            fill = cores.get(uso) if gw else (None if todos else cores.get(r.get("usa_alvo")))
            if fill:
                for c in ws[ws.max_row]:
                    c.fill = PatternFill("solid", fgColor=fill)
            site = ws.cell(row=ws.max_row, column=1)
            if str(site.value).startswith("http"):
                site.hyperlink = site.value
                site.font = link
        widths = {"site": 34, "titulo": 40, "evidencia_alvo": 70, "gateways": 45, "plataforma": 22, "emails": 34,
                  "descricao": 50, "url_final": 34, "pix": 22, "cartao_credito": 24, "cartao_parcelado": 36,
                  "cartao_debito": 18, "boleto": 20, "parcelado_sem_cartao": 24, "outros_meios": 28,
                  "vende_produto": 14, "produtos_achados": 60, "observacao": 30, "uso": 12}
        for i, k in enumerate(cols_aba, 1):
            ws.column_dimensions[get_column_letter(i)].width = widths.get(k, 16)
        ws.freeze_panes = "B2"
        ws.auto_filter.ref = ws.dimensions
    ws = wb.create_sheet("Legenda")
    cabecalho(ws, ["Coluna / termo", "O que significa"])
    presentes = set(abas) | ({"Resumo"} if gw_da_aba else set())
    itens = legenda(a.alvo, a.nicho, plats, produto.nome if produto else None)
    if produto is not None and produto.medidas:
        itens.insert(0, ("Busca", f"\"{produto.texto}\": vale a loja que vende {produto.nome}. As medidas "
                                  f"({', '.join(produto.medidas)}) não são exigidas no nome do produto, porque cada "
                                  "loja escreve de um jeito (1.75mm, 1,75 mm) ou nem põe a medida no nome: confira "
                                  "os exemplos na coluna produtos_achados."))
    if produto is not None and produto.fora:
        itens.insert(0, ("Busca", f"\"{produto.texto}\": as palavras com - na frente ({', '.join(produto.fora)}) "
                                  "tiram da busca os produtos que têm essas palavras no nome (outros sentidos)."))
    for termo, texto in itens:
        aba = re.match(r'Aba "(.+)"$', termo)
        if aba and _nome_aba(aba.group(1)) not in presentes:
            continue  # aba que não entrou nesta planilha (ex.: com --so-alvo)
        ws.append([termo, texto])
        ws.cell(row=ws.max_row, column=1).font = Font(bold=True)
        ws.cell(row=ws.max_row, column=2).alignment = Alignment(wrap_text=True, vertical="top")
        ws.cell(row=ws.max_row, column=1).alignment = Alignment(vertical="top")
    ws.column_dimensions["A"].width = 30
    ws.column_dimensions["B"].width = 110

    saida = salvar_planilha(wb, Path(a.saida))
    if not a.quieto:
        if gw_da_aba:
            print(f"Resumo: {len(gw_da_aba)} gateways")
        for nome, lista in abas.items():
            print(f"{nome}: {len(lista)}")
        print(f"Planilha: {saida}")
    return saida


if __name__ == "__main__":
    main()
