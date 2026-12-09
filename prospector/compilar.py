"""Junta os .json de várias varreduras numa planilha única, com abas por interesse comercial.

Uso:
    python -m prospector.compilar antigo.json recente.json -o resultados/prospeccao_final.xlsx --alvo Rede
    python -m prospector.compilar varredura.json -o planilha.xlsx --alvo Rede --nicho suplementos --so-alvo
    (quando um site aparece em mais de um arquivo, vale o do arquivo mais à direita)

Abas geradas:
  <alvo> - <nicho>       lojas do nicho que usam o gateway-alvo (sim e provável)  [com --nicho]
  <alvo> - outros nichos lojas de outros nichos que usam o gateway-alvo: prospects extras  [com --nicho]
  <alvo>                 lojas que usam o gateway-alvo  [sem --nicho]
  Gateway identificado   lojas com qualquer gateway confirmado — útil para ofertar troca de adquirente
  Verificar manualmente  lojas que bloquearam o robô (anti-bot/403); com --nicho, só as do nicho ou de
                         plataformas com integração nativa do alvo (ex.: Wbuy)
  Todos                  tudo, sem duplicatas
  Legenda                o que significa cada coluna e cada rótulo
"""
from __future__ import annotations

import argparse
import json
import re
from pathlib import Path
from urllib.parse import urlparse

from . import signatures as S
from .discover import NAO_LOJAS
from .meios import COLUNAS as MEIOS

COLS = ["site", "titulo", "nicho", "usa_alvo", "evidencia_alvo", "gateways", *MEIOS, "plataforma", "emails",
        "telefones", "whatsapp", "instagram", "cnpj", "status", "descricao", "url_final"]
ROTULOS_ANTIGOS = {"(forte)": "(confirmado)", "(media)": "(confirmado)", "(fraca)": "(provável)"}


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
    for p in paths:
        for r in json.loads(Path(p).read_text(encoding="utf-8")):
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
            r["gateways"] = gw
            if NAO_LOJAS.search(key + ".") or NAO_LOJAS.search(_host(r["site"]) + "."):
                continue  # marketplaces, plataformas e os próprios gateways não são prospects
            old = rows.get(key)
            # arquivos posteriores prevalecem (passe a varredura mais recente por último),
            # exceto quando a nova leitura falhou e a antiga não
            if old is None or r.get("status") == "ok" or old.get("status") != "ok":
                if old and old.get("nicho") and not r.get("nicho"):
                    r["nicho"] = old["nicho"]
                rows[key] = r
    return list(rows.values())


def _nome_aba(nome: str) -> str:
    return re.sub(r"[\[\]:*?/\\]", " ", nome).strip()[:31]


def legenda(alvo: str, nicho: str | None, plats: list[str]) -> list[tuple[str, str]]:
    return [
        ("usa_alvo = sim",
         f"A loja usa a {alvo}. Achamos prova técnica (a {alvo} é forma de pagamento ATIVA no checkout, ou há "
         f"plugin/script da {alvo} no site), ou o logo/selo da {alvo} na área de formas de pagamento, ou uma "
         f"frase explícita (ex.: \"pagamento processado pela {alvo}\")."),
        ("usa_alvo = provavel",
         f"Indício: o nome {alvo} aparece no texto perto de palavras de pagamento, ou o plugin da {alvo} está "
         f"instalado mas NÃO aparece entre as formas de pagamento ativas (pode estar desativado). Confira no site."),
        ("evidencia_alvo", f"Onde e como a {alvo} foi encontrada, com o endereço da página."),
        ("gateways",
         "Todos os gateways/adquirentes achados no site. (confirmado) = mesma regra do \"sim\"; "
         "(provável) = mesma regra do \"provável\"."),
        ("pix / cartao_credito / cartao_debito / boleto",
         "Qual gateway faz cada meio de pagamento. Sem marca = visto na própria loja (formas ativas no checkout "
         "do WooCommerce, janela de parcelas da Nuvemshop, selos \"Pix - Vindi\" da Tray). "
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
         "próprio meio de pagamento. Plugin antigo ainda instalado também aparece (como \"provável\")."),
        ("nicho", "Palavras do nicho achadas no endereço, no título ou nos textos do site. Vazio = outro nicho."),
        ("plataforma", "Sistema da loja (WooCommerce, Tray, Wbuy, Nuvemshop…), pelo código do site ou pelo DNS."),
        ("status",
         "ok = site lido. bloqueado_antibot = o site exige verificação \"não sou robô\" (o programa não contorna). "
         "http_403 / erro = o site recusou a conexão ou está fora do ar."),
        ("Aba \"Verificar manualmente\"",
         "Sites que bloqueiam robôs (ex.: lojas Wbuy mostram \"Verificando acesso…\"). Clique no site, role até o "
         "rodapé e veja as formas de pagamento. Vêm primeiro as plataformas com integração nativa com a "
         f"{alvo} ({', '.join(plats)})" + (f" e os sites do nicho {nicho}." if nicho else ".")),
        *([(f"Aba \"{alvo} - outros nichos\"",
            f"Lojas com {alvo} que não são do nicho {nicho}: prospects extras que a varredura encontrou.")]
          if nicho else []),
        ("Cores", "Verde = usa (sim). Amarelo = provável."),
    ]


def main(argv=None) -> Path:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("jsons", nargs="+")
    ap.add_argument("-o", "--saida", default="resultados/prospeccao_final.xlsx")
    ap.add_argument("--alvo", default="Rede")
    ap.add_argument("--nicho", help="nome do nicho pesquisado: separa as lojas do nicho das de outros nichos")
    ap.add_argument("--plataformas-alvo", default="Wbuy,Tray,iSET,Webstore,Fastcommerce",
                    help="plataformas com integração nativa do alvo, destacadas em 'Verificar manualmente'")
    ap.add_argument("--so-alvo", action="store_true",
                    help="planilha só com o gateway-alvo (+ sites a verificar), sem colunas de outros gateways")
    ap.add_argument("--quieto", action="store_true", help="não imprime o resumo")
    a = ap.parse_args(argv)

    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Font, PatternFill
    from openpyxl.utils import get_column_letter

    rows = load(a.jsons)
    for r in rows:
        if r.get("usa_alvo") != "nao" and not _still_valid(r, a.alvo):
            r["usa_alvo"], r["evidencia_alvo"] = "nao", ""
    order = {"sim": 0, "provavel": 1, "nao": 2}
    rows.sort(key=lambda r: (order.get(r.get("usa_alvo"), 3), not r.get("nicho"), r["site"]))
    plats = [p.strip() for p in a.plataformas_alvo.split(",") if p.strip()]
    na_plat = lambda r: any(p in r.get("plataforma", "") for p in plats)  # noqa: E731

    com_alvo = [r for r in rows if r.get("usa_alvo") in ("sim", "provavel")]
    abas: dict[str, list[dict]] = {}
    if a.nicho:
        abas[_nome_aba(f"{a.alvo} - {a.nicho}")] = [r for r in com_alvo if r.get("nicho")]
        abas[_nome_aba(f"{a.alvo} - outros nichos")] = [r for r in com_alvo if not r.get("nicho")]
    else:
        abas[_nome_aba(a.alvo)] = com_alvo
    principais = list(abas)
    abas["Gateway identificado"] = [r for r in rows if "(confirmado)" in r.get("gateways", "")]
    bloqueados = [r for r in rows if r.get("status", "").startswith(("bloqueado_antibot", "http_403"))]
    if a.nicho:
        bloqueados = [r for r in bloqueados if r.get("nicho") or na_plat(r)]
    abas["Verificar manualmente"] = sorted(bloqueados, key=lambda r: (not na_plat(r), not r.get("nicho"), r["site"]))
    abas["Todos"] = rows
    cols = COLS
    if a.so_alvo:
        abas = {k: v for k, v in abas.items() if k in principais or k == "Verificar manualmente"}
        cols = [c for c in COLS if c != "gateways"]

    wb = Workbook()
    wb.remove(wb.active)
    cab = PatternFill("solid", fgColor="1F3A5F")
    for nome, lista in abas.items():
        ws = wb.create_sheet(nome)
        ws.append(cols)
        for c in ws[1]:
            c.font = Font(bold=True, color="FFFFFF")
            c.fill = cab
        for r in lista:
            ws.append(["" if r.get(k) is None else r.get(k) for k in cols])
            fill = {"sim": "D9F2E3", "provavel": "FFF4CE"}.get(r.get("usa_alvo"))
            if fill:
                for c in ws[ws.max_row]:
                    c.fill = PatternFill("solid", fgColor=fill)
            site = ws.cell(row=ws.max_row, column=1)
            if str(site.value).startswith("http"):
                site.hyperlink = site.value
                site.font = Font(color="0563C1", underline="single")
        widths = {"site": 34, "titulo": 40, "evidencia_alvo": 70, "gateways": 45, "plataforma": 22, "emails": 34,
                  "descricao": 50, "url_final": 34, "pix": 22, "cartao_credito": 24, "cartao_parcelado": 36,
                  "cartao_debito": 18, "boleto": 20, "parcelado_sem_cartao": 24, "outros_meios": 28}
        for i, k in enumerate(cols, 1):
            ws.column_dimensions[get_column_letter(i)].width = widths.get(k, 16)
        ws.freeze_panes = "B2"
        ws.auto_filter.ref = ws.dimensions
    ws = wb.create_sheet("Legenda")
    ws.append(["Coluna / termo", "O que significa"])
    for c in ws[1]:
        c.font = Font(bold=True, color="FFFFFF")
        c.fill = cab
    for termo, texto in legenda(a.alvo, a.nicho, plats):
        ws.append([termo, texto])
        ws.cell(row=ws.max_row, column=1).font = Font(bold=True)
        ws.cell(row=ws.max_row, column=2).alignment = Alignment(wrap_text=True, vertical="top")
        ws.cell(row=ws.max_row, column=1).alignment = Alignment(vertical="top")
    ws.column_dimensions["A"].width = 30
    ws.column_dimensions["B"].width = 110

    saida = Path(a.saida)
    saida.parent.mkdir(parents=True, exist_ok=True)
    try:
        wb.save(saida)
    except PermissionError:  # planilha aberta no Excel: salva com outro nome
        saida = saida.with_name(saida.stem + "_novo" + saida.suffix)
        wb.save(saida)
    if not a.quieto:
        for nome, lista in abas.items():
            print(f"{nome}: {len(lista)}")
        print(f"Planilha: {saida}")
    return saida


if __name__ == "__main__":
    main()
