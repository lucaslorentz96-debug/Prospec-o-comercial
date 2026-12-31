"""Qual gateway faz cada forma de pagamento: Pix, cartão de crédito, cartão parcelado, débito, boleto…

Fontes, da mais para a menos precisa:
  1. WooCommerce: formas de pagamento ATIVAS no checkout (IDs como rede_credit, woo-mercado-pago-pix);
  2. Nuvemshop: janela "Meios de pagamento" da página de produto (uma aba por gateway, com os meios e as parcelas);
  3. selos com o meio e o gateway no nome ("Pix - Vindi", "Cartão de Crédito - Mercado Pago": padrão da Tray);
  4. frases do site ("Pix via Mercado Pago", "cartão processado pela Rede") e a natureza do gateway
     (adquirente = cartão; Pagaleve = Pix parcelado; PayPal = carteira) → marcado "(provável)".

Na planilha: sem marca = visto na loja; "(checkout)" = o cliente escolhe o meio na página do gateway
(ex.: Checkout Pro do Mercado Pago); "(provável)" = deduzido; vazio = o site não mostra.
"""
from __future__ import annotations

import json
import re
import unicodedata

from . import signatures as S

COLUNAS = ["pix", "cartao_credito", "cartao_parcelado", "cartao_debito", "boleto", "parcelado_sem_cartao",
           "outros_meios"]
EXATO, CHECKOUT, PROVAVEL = 3, 2, 1
SUFIXO = {EXATO: "", CHECKOUT: " (checkout)", PROVAVEL: " (provável)"}

ADQUIRENTES = {"Rede", "Cielo", "Getnet", "Stone", "Safrapay", "Adyen"}  # por natureza: cartão
PROCESSADORES = {"Mercado Pago", "PagSeguro/PagBank", "Pagar.me", "Asaas", "Iugu", "Vindi/Yapay", "Appmax", "EBANX",
                 "Moip/Wirecard", "InfinitePay", "Stripe", "Efí (Gerencianet)", "Zoop", "Nuvem Pago",
                 "Shopify Payments", "Yampi Pay", "iPag"}
PARCELADORES = {"Pagaleve (Pix parcelado)", "Koin"}  # Pix/boleto parcelado, sem cartão
DIRETO = "adquirente própria"  # Tray: cartão sem gateway no nome (Rede, Cielo, Getnet… contratada direto)
CARTEIRAS = {"PayPal", "PicPay"}

# Nome exibido pela loja (aba da Nuvemshop, selo da Tray) → nome do gateway na planilha
NOMES = [
    (r"\be\.?\s?rede\b|\brede\b|redecard|userede|maxipago", "Rede"),
    (r"cielo|braspag", "Cielo"),
    (r"get\s?net", "Getnet"),
    (r"\bstone\b", "Stone"),
    (r"pagar\.?\s?me", "Pagar.me"),
    (r"pag\s?seguro|pag\s?bank", "PagSeguro/PagBank"),
    (r"mercado\s?pago", "Mercado Pago"),
    (r"nuvem\s?pago", "Nuvem Pago"),
    (r"adyen", "Adyen"),
    (r"ebanx", "EBANX"),
    (r"pay\s?pal", "PayPal"),
    (r"asaas", "Asaas"),
    (r"\biugu\b", "Iugu"),
    (r"vindi|yapay|tray\s?checkout", "Vindi/Yapay"),
    (r"appmax", "Appmax"),
    (r"pag\s?hiper", "PagHiper"),
    (r"safra\s?pay", "Safrapay"),
    (r"\bzoop\b", "Zoop"),
    (r"moip|wirecard", "Moip/Wirecard"),
    (r"pagaleve", "Pagaleve (Pix parcelado)"),
    (r"\bkoin\b", "Koin"),
    (r"infinite\s?pay", "InfinitePay"),
    (r"stripe", "Stripe"),
    (r"gerencianet|\bef[ií]\b|ef[ií]\s?(?:bank|pay)", "Efí (Gerencianet)"),
    (r"pic\s?pay", "PicPay"),
    (r"\bipag\b", "iPag"),
    (r"shopify\s?payments", "Shopify Payments"),
    (r"yampi", "Yampi Pay"),
]
_NOMES = [(re.compile(p, re.I), n) for p, n in NOMES]


def _sem_acento(t: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFD", t) if unicodedata.category(c) != "Mn")


def gateway_conhecido(txt: str) -> str | None:
    for rx, nome in _NOMES:
        if rx.search(txt):
            return nome
    return None


def nomes_no_texto(txt: str) -> list[str]:
    """Todos os gateways citados no texto, na ordem em que aparecem ("PayPal ou Mercado Pago")."""
    achados = sorted((m.start(), nome) for rx, nome in _NOMES for m in [rx.search(txt)] if m)
    return list(dict.fromkeys(nome for _, nome in achados))


def nome_gateway(txt: str) -> str:
    """Nome padronizado; desconhecido → o próprio texto, limpo."""
    return gateway_conhecido(txt) or re.sub(r"\s+", " ", txt).strip()[:40]


def meio_do_texto(t: str) -> str | None:
    t = _sem_acento(t.lower())
    if re.search(r"pix|boleto", t) and "parcelad" in t:
        return "parcelado_sem_cartao"
    if re.search(r"\bpix\b", t):
        return "pix"
    if "boleto" in t:
        return "boleto"
    if re.search(r"debito", t):
        return "cartao_debito"
    if re.search(r"cartao|cartoes|credito|\b(?:visa|master(?:card)?|elo|amex|american express|diners|hipercard|"
                 r"jcb|aura|discover|cabal)\b", t):
        return "cartao_credito"
    return None


def adiciona(res, meio: str, nome: str, nivel: int):
    d = res._meios.setdefault(meio, {})
    d[nome] = max(nivel, d.get(nome, 0))


# ---------------------------------------------------------------------------
# 1) WooCommerce: IDs das formas de pagamento ativas no checkout
# ---------------------------------------------------------------------------
WC_NOMES = [  # bancos e plugins que não são gateways da lista principal
    (r"piggly", "Pix manual (Piggly)"),
    (r"openpix|woovi", "Woovi/OpenPix"),
    (r"(?:^|[_-])c6(?:[_-]|$)", "C6 Bank"),
    (r"itau", "Itaú"),
    (r"interpix|(?:^|[_-])inter(?:[_-]|$)|banco[_-]?inter", "Banco Inter"),
    (r"sicoob", "Sicoob"),
    (r"sicredi", "Sicredi"),
    (r"bradesco", "Bradesco"),
    (r"santander", "Santander"),
    (r"belluno", "Belluno"),
    (r"(?:^|[_-])blu(?:[_-]|$)", "Blu"),
]
_ID_PARC_SEM_CARTAO = re.compile(r"pagaleve|pix[_-]?parcel|boleto[_-]?parcel|parcelad|(?:^|[_-])koin|"
                                 r"mercado[_-]?pago[_-]credits|crediario|bnpl")
_ID_PIX = re.compile(r"pix")
_ID_BOLETO = re.compile(r"boleto|bolepix|billet|ticket|bank[_-]?slip|bankslip|(?:^|[_-])bs$")
_ID_DEBITO = re.compile(r"debit|debito")
_ID_CREDITO = re.compile(r"credit|credito")
_ID_CARTAO = re.compile(r"cartao|card|(?:^|[_-])cc$|offlinecc|mercado[_-]?pago[_-]custom|bcdc|plus[_-]gateway")
_ID_CARTEIRA = re.compile(r"ppcp|paypal|picpay|google[_-]?pay|apple[_-]?pay|pay[_-]with")
_ID_CHECKOUT = re.compile(r"basic|redirect|checkout|^pagseguro$|moip|wirecard|hosted")
_ID_OUTROS = [
    (r"^bacs$|transfer|deposito", "Transferência bancária"),
    (r"^cod$|entrega|delivery", "Pagamento na entrega"),
    (r"^cop$|retirada|pickup", "Pagamento na retirada"),
    (r"cheque", "Cheque"),
    (r"whats", "Pedido pelo WhatsApp"),
    (r"quote|rfq|orcamento", "Pedido de orçamento"),
    (r"invoice|faturad", "Faturado (B2B)"),
    (r"wallet|carteira", "Saldo/carteira da loja"),
    (r"crypto|bitcoin|cripto", "Criptomoedas"),
    (r"other|outro", "Outro (combinar com a loja)"),
]


def _gw_do_id(i: str) -> str | None:
    for gw, pat in S.WC_PAYMENT_IDS.items():
        if re.search(pat, i, re.I):
            return gw
    for pat, nome in WC_NOMES:
        if re.search(pat, i, re.I):
            return nome
    return None


def gateway_do_id(i: str) -> str | None:
    """Gateway da lista principal pelo código ou nome de uma forma de pagamento ('adyen_cc', 'Pagarme', 'pagaleve',
    'Mercado Pago'); bancos, bandeiras e meios ('pix', 'visa') → None."""
    i = i.lower()
    for gw, pat in S.WC_PAYMENT_IDS.items():
        if re.search(pat, i):
            return gw
    gw = gateway_conhecido(i)
    return gw if gw in S.GATEWAYS else None


def meios_do_id(i: str) -> list[tuple[str, str, int]]:
    """Ex.: 'rede_credit' → [('cartao_credito', 'Rede', EXATO)]; 'woo-mercado-pago-basic' → cartão/Pix/boleto (checkout)."""
    low = i.lower()
    gw = _gw_do_id(low)
    nome = gw or f"não identificado ({i})"
    if _ID_PARC_SEM_CARTAO.search(low):
        if gw == "Mercado Pago":
            nome = "Mercado Pago (Linha de Crédito)"
        return [("parcelado_sem_cartao", nome, EXATO)]
    metodos = []
    if _ID_PIX.search(low):
        metodos.append("pix")
    if _ID_BOLETO.search(low):
        metodos.append("boleto")
    debito = bool(_ID_DEBITO.search(low))
    if debito:
        metodos.append("cartao_debito")
    if _ID_CREDITO.search(low) or (_ID_CARTAO.search(low) and not debito):
        metodos.append("cartao_credito")
    if metodos:
        return [(m, nome, EXATO) for m in metodos]
    if _ID_CARTEIRA.search(low):
        if "google" in low:
            nome = "Google Pay" + (f" ({gw})" if gw else "")
        elif "apple" in low:
            nome = "Apple Pay" + (f" ({gw})" if gw else "")
        elif gw and gw not in CARTEIRAS:
            nome = f"{gw} (carteira)"
        return [("outros_meios", nome, EXATO)]
    if _ID_CHECKOUT.search(low):
        return [(m, nome, CHECKOUT) for m in ("cartao_credito", "pix", "boleto")]
    for pat, rotulo in _ID_OUTROS:
        if re.search(pat, low):
            return [("outros_meios", rotulo, EXATO)]
    if gw:  # gateway sem o meio no nome: adquirente = cartão ("loja5_woo_novo_erede"); outros, provável ("stripe")
        return [("cartao_credito", gw, EXATO if gw in ADQUIRENTES else PROVAVEL)]
    return [("outros_meios", nome, EXATO)]


# ---------------------------------------------------------------------------
# 2) Nuvemshop: janela de meios de pagamento da página de produto
# ---------------------------------------------------------------------------
NUVEM_METODOS = {"credit_card": "cartao_credito", "debit_card": "cartao_debito", "pix": "pix", "boleto": "boleto",
                 "ticket": "boleto", "bank_slip": "boleto", "wire_transfer": "outros_meios",
                 "wallet": "outros_meios", "other": "outros_meios", "cash": "outros_meios",
                 "custom": "outros_meios"}
_NUVEM_PARC = re.compile(r'"installments_data"\s*:\s*"((?:[^"\\]|\\.)*)"')


def _slug(t: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", _sem_acento(t).lower()).strip("-")


def _parcelas_de(d: dict) -> dict[str, tuple[int, int]]:
    out = {}
    for gw, tab in d.items():
        if not isinstance(tab, dict):
            continue
        ns = [int(k) for k in tab if str(k).isdigit()]
        sj = [int(k) for k, v in tab.items() if str(k).isdigit() and isinstance(v, dict) and v.get("without_interests")]
        out[nome_gateway(gw)] = (max(ns, default=0), max(sj, default=0))
    return out


def nuvem_parcelas(html: str) -> dict[str, tuple[int, int]]:
    """{gateway: (máx. de parcelas, máx. sem juros)} da 1ª variação do produto."""
    for m in _NUVEM_PARC.finditer(html):
        try:
            d = json.loads(json.loads(f'"{m.group(1)}"'))
        except ValueError:
            continue
        if isinstance(d, dict):
            return _parcelas_de(d)
    return {}


def nuvem_vitrine(soup) -> tuple[dict[str, list[str]], dict[str, tuple[int, int]]]:
    """Configuração de pagamento que a Nuvemshop põe em cada produto da vitrine (atributo data-variants), em qualquer
    página com produtos (início, categoria, até a página "não encontrada"):
      popup_discount_visibility = {app de pagamento ATIVO: formas que ele faz} (a mesma lista da janela de parcelas);
      installments_data         = parcelas de cada app que faz cartão.
    Lojas com o app do Asaas instalado mas desligado não têm o Asaas aqui. Devolve ({gateway: [meios]}, parcelas)."""
    por_gw: dict[str, list[str]] = {}
    parcelas: dict[str, tuple[int, int]] = {}
    for el in soup.select("[data-variants]")[:60]:
        try:
            variantes = json.loads(el.get("data-variants") or "")
        except ValueError:
            continue
        for v in variantes if isinstance(variantes, list) else []:
            if not isinstance(v, dict):
                continue
            pop = v.get("popup_discount_visibility")
            for slug, conf in (pop.items() if isinstance(pop, dict) else ()):
                gw = nome_gateway(str(slug).replace("-", " "))
                ms = por_gw.setdefault(gw, [])
                metodos = conf.get("methods") if isinstance(conf, dict) else None
                for mt in (metodos if isinstance(metodos, (dict, list)) else ()):
                    meio = NUVEM_METODOS.get(str(mt))
                    if meio and meio not in ms:
                        ms.append(meio)
            inst = v.get("installments_data")
            if isinstance(inst, str) and inst[:1] == "{":
                try:
                    d = json.loads(inst)
                except ValueError:
                    d = None
                if isinstance(d, dict):
                    for gw, (mx, sj) in _parcelas_de(d).items():
                        a, b = parcelas.get(gw, (0, 0))
                        parcelas[gw] = (max(a, mx), max(b, sj))
    return por_gw, parcelas


def nuvemshop(soup, html: str) -> tuple[list[tuple[str, str, int]], dict, dict] | None:
    """Retorna (meios achados, parcelas por gateway, {gateway ativo: [meios]}) ou None se não for Nuvemshop.

    Fontes: a janela de parcelas da página de produto (uma aba por app de pagamento) e a configuração de pagamento
    que vem com cada produto da vitrine (nuvem_vitrine)."""
    panes = soup.select(".js-gw-tab-pane")
    parcelas = nuvem_parcelas(html) if "installments_data" in html else {}
    vitrine, parc_vitrine = nuvem_vitrine(soup) if "data-variants" in html else ({}, {})
    for gw, (mx, sj) in parc_vitrine.items():
        a, b = parcelas.get(gw, (0, 0))
        parcelas[gw] = (max(a, mx), max(b, sj))
    if not panes and not parcelas and not vitrine:
        return None
    abas = {_slug(t.get("data-code", "")): t.get("data-code") for t in soup.select(".js-installments-gw-tab[data-code]")}
    metodos_por_gw: dict[str, list[str]] = {}
    for pane in panes:
        slug = (pane.get("id") or "").removeprefix("installment_")
        gw = nome_gateway(abas.get(_slug(slug)) or slug.replace("-", " ").strip() or "?")
        metodos = metodos_por_gw.setdefault(gw, [])
        for t in pane.select('[class*="js-payment-method-title-"]'):
            metodos += [c[len("js-payment-method-title-"):] for c in (t.get("class") or [])
                        if c.startswith("js-payment-method-title-")]
    out: list[tuple[str, str, int]] = []
    por_aba: dict[str, list[str]] = {}
    for gw, metodos in metodos_por_gw.items():
        por_aba.setdefault(gw, [])
        for mt in dict.fromkeys(metodos):
            meio, nome = NUVEM_METODOS.get(mt), gw
            if not meio:
                continue
            if gw in PARCELADORES:
                meio = "parcelado_sem_cartao"
            elif gw == "Personalizado" and meio in ("pix", "boleto"):  # meio cadastrado à mão pela loja
                nome = f"{'Pix' if meio == 'pix' else 'Boleto'} manual (personalizado)"
            elif meio == "outros_meios":
                nome = {"wallet": gw if gw in CARTEIRAS else f"{gw} (carteira)",
                        "wire_transfer": "Transferência bancária", "cash": "Dinheiro"}.get(mt, f"{gw} (combinar com a loja)")
            out.append((meio, nome, EXATO))
            if meio not in por_aba[gw]:
                por_aba[gw].append(meio)
    for gw, meios in vitrine.items():  # o que a janela de parcelas não mostrou (ou a página sem a janela)
        por_aba.setdefault(gw, [])
        for meio in meios:
            if gw in PARCELADORES:
                meio = "parcelado_sem_cartao"
            elif gw == "Personalizado" and meio in ("pix", "boleto"):
                continue  # Pix/boleto manual: o nome certo só aparece na janela de parcelas
            elif meio == "outros_meios":
                continue
            if meio not in por_aba[gw]:
                por_aba[gw].append(meio)
                out.append((meio, gw, EXATO))
    for gw, (mx, _sj) in parcelas.items():  # tem parcelas → aceita cartão, mesmo que o tema não mostre o título
        if mx > 1 and gw not in PARCELADORES and ("cartao_credito", gw, EXATO) not in out:
            out.append(("cartao_credito", gw, EXATO))
            por_aba.setdefault(gw, []).append("cartao_credito")
    return out, parcelas, por_aba


# A janela de parcelas da Nuvemshop mostra uma aba para cada app de pagamento instalado (Nuvem Pago, ASAAS…), com
# tudo o que o app sabe fazer. Mas o checkout transparente da Nuvemshop aceita UM meio por forma de pagamento
# (cartão, débito, boleto, Pix), e o Nuvem Pago, da própria Nuvemshop, fica com as formas que ele faz. Os outros
# apps ficam com o que sobra; nas formas do Nuvem Pago, aparecem só como opção externa ("checkout padrão": o cliente
# vai para o site do gateway). O app que só funciona transparente (Asaas) nem aparece nessas formas.
# Ex.: loja com Nuvem Pago (cartão e Pix) e Asaas (boleto, cartão e Pix): no checkout, o Asaas só faz o boleto.
UMA_POR_FORMA = ("cartao_credito", "cartao_debito", "boleto", "pix")
SO_TRANSPARENTE = {"Asaas"}
NOMES_FORMAS = {"cartao_credito": "cartão", "cartao_debito": "débito", "boleto": "boleto", "pix": "Pix",
                "outros_meios": "carteira", "parcelado_sem_cartao": "parcelado sem cartão"}


def formas(meios: list[str]) -> str:
    """['cartao_credito', 'pix'] → 'cartão e Pix'."""
    nomes = [NOMES_FORMAS.get(m, m.replace("_", " ")) for m in meios]
    return " e ".join([", ".join(nomes[:-1]), nomes[-1]] if len(nomes) > 1 else nomes)


def nuvem_pago_primeiro(res) -> dict[str, list[str]]:
    """Aplica a regra acima no que foi visto na Nuvemshop. Devolve {gateway: [formas que ficam com o Nuvem Pago]}."""
    do_np = [m for m in res._nuvem.get("Nuvem Pago", []) if m in UMA_POR_FORMA]
    cedidos: dict[str, list[str]] = {}
    for gw, ms in list(res._nuvem.items()) if do_np else []:
        if gw in ("Nuvem Pago", "Personalizado") or gw in PARCELADORES:
            continue
        tirar = [m for m in ms if m in do_np]
        if not tirar:
            continue
        cedidos[gw] = tirar
        for m in tirar:
            d = res._meios.get(m, {})
            if gw in d and gw in SO_TRANSPARENTE:
                del d[gw]
            elif gw in d:
                d[gw] = min(d[gw], CHECKOUT)  # opção externa: o cliente paga no site do gateway
        if gw in SO_TRANSPARENTE:
            res._nuvem[gw] = [m for m in ms if m not in do_np]
            if "cartao_credito" in tirar:
                res._parcelas.pop(gw, None)
    return cedidos


# ---------------------------------------------------------------------------
# 3) Selos "Meio - Gateway" (Tray e temas que seguem o mesmo padrão)
# ---------------------------------------------------------------------------
_ALT_MEIO_GW = re.compile(r"^\s*([^-–—|]{2,40}?)\s+[-–—|]\s+([^-–—|]{2,40}?)\s*$")
_TRAY_CARTAO = re.compile(r"pag_(?:peq)?cartao[a-z0-9]*\.(?:png|gif|jpe?g|svg|webp)", re.I)


def selos(soup) -> tuple[list[tuple[str, str, int]], bool]:
    """Retorna (meios achados, cartão direto). Cartão direto = selo de bandeira da Tray SEM gateway no nome
    ("Cartão Visa"): a loja processa o cartão com uma adquirente própria (Rede, Cielo, Getnet…)."""
    out, direto = [], False
    for img in soup.find_all("img"):
        alt = (img.get("alt") or img.get("title") or "").strip()
        if not alt or len(alt) > 80:
            continue
        m = _ALT_MEIO_GW.match(alt)
        if m:
            meio, gw = meio_do_texto(m.group(1)), gateway_conhecido(m.group(2))
            if meio and gw:
                out.append(("parcelado_sem_cartao" if gw in PARCELADORES else meio, gw, EXATO))
                continue
        src = (img.get("data-src") or img.get("src") or "").split("?")[0]
        if (_TRAY_CARTAO.search(src) and "traycheckout" not in src.lower() and not m
                and meio_do_texto(alt) == "cartao_credito" and not gateway_conhecido(alt)):
            direto = True
    return out, direto


def tray_icones(soup) -> dict[str, list[str]]:
    """Ícones de pagamento da Tray (pag_peq…) com o gateway no nome ("Pix - Vindi", "Boleto - Mercado Pago"). A Tray
    gera esses ícones a partir das formas de pagamento ATIVAS da loja. Devolve {gateway: [nomes]}."""
    out: dict[str, list[str]] = {}
    for img in soup.find_all("img"):
        if "pag_peq" not in (img.get("data-src") or img.get("src") or ""):
            continue
        alt = (img.get("alt") or img.get("title") or "").strip()
        m = _ALT_MEIO_GW.match(alt) if len(alt) <= 80 else None
        gw = gateway_conhecido(m.group(2)) if m and meio_do_texto(m.group(1)) else None
        if gw and alt not in out.get(gw, []):
            out.setdefault(gw, []).append(alt)
    return out


# a aba "Formas de pagamento" do produto: data-url (tema padrão) ou data-tab-url (temas novos)
TRAY_FORMAS_URL = re.compile(r'data-(?:tab-)?url="(/mvc/store/product/payment_options\?[^"]+)"')


def tray_formas(soup) -> tuple[list[tuple[str, str, int]], bool, dict[str, tuple[int, int]]]:
    """Tabela "Formas de pagamento" da página de produto da Tray (a mesma que a aba carrega):
    cada linha = um meio ("Pix - Vindi", "Cartão Visa", "Cartão de Crédito - Mercado Pago") com as parcelas."""
    out, direto, parcelas = [], False, {}
    for li in soup.select("li[id^=li_]"):
        a, img = li.find("a"), li.find("img")
        rotulo = ((a.get_text(" ", strip=True) if a else "") or (img.get("alt") if img else "") or "").strip()
        src = ((img.get("src") or "") if img else "").split("?")[0]
        if not rotulo:
            continue
        itens = [re.sub(r"\s+", " ", x.get_text(" ", strip=True)) for x in li.select(".item-parcela")]
        rot = [t for t in itens if re.match(r"(?i)^(?:[àa] vista|\d{1,2}\s*x)$", t)]
        val = [t for t in itens if t not in rot]
        mx = len(rot)
        sj = next((i for i, t in enumerate(val) if not re.search(r"(?i)sem juros|sem tarifa", t)), len(val))
        m = _ALT_MEIO_GW.match(rotulo)
        meio, gw = (meio_do_texto(m.group(1)), gateway_conhecido(m.group(2))) if m else (meio_do_texto(rotulo), None)
        if m and meio and not gw and re.search(r"[A-Za-zÀ-ú]{3}", m.group(2)) \
                and not re.search(r"(?i)juros|parcel|vista|\d+\s*x", m.group(2)):
            gw = nome_gateway(m.group(2))  # gateway fora da lista (ex.: "Cartão de Crédito - Pagali")
        if meio and gw:
            out.append(("parcelado_sem_cartao" if gw in PARCELADORES else meio, gw, EXATO))
            if meio == "cartao_credito":
                parcelas[gw] = max(parcelas.get(gw, (0, 0)), (mx, sj))
        elif meio == "cartao_credito" and not gw and not gateway_conhecido(rotulo) and "traycheckout" not in src.lower():
            direto = True
            parcelas[DIRETO] = max(parcelas.get(DIRETO, (0, 0)), (mx, sj))
        elif not meio and gateway_conhecido(rotulo):  # "Mercado Pago", "PagSeguro": paga na página do gateway
            gw = gateway_conhecido(rotulo)
            if gw in CARTEIRAS:
                out.append(("outros_meios", gw, EXATO))
            else:
                out += [(mm, gw, CHECKOUT) for mm in ("cartao_credito", "pix", "boleto")]
        elif re.search(r"(?i)transf|dep[oó]sito", rotulo):
            out.append(("outros_meios", "Transferência/depósito bancário", EXATO))
    return out, direto, parcelas


# ---------------------------------------------------------------------------
# 4) Texto: parcelas ("12x de R$ 9,90 sem juros") e frases ("Pix via Mercado Pago")
# ---------------------------------------------------------------------------
_PARC = re.compile(
    r"(?:\b(\d{1,2})\s?x\s*(?:de\s*)?R\$\s?\d)"                     # 12x de R$ 9,90
    r"|(?:\b(?:at[eé]|em)\s+(\d{1,2})\s?(?:x|vezes)\b)"              # em até 10x / até 6 vezes
    r"|(?:\b(\d{1,2})\s?(?:x|vezes)\s+(?:sem\s+juros|s/\s?juros))",  # 6x sem juros
    re.I)
_JUROS_DEPOIS = re.compile(r"[\d.,]*[^.;|]{0,30}?(sem\s+juros|s/\s?juros|sem\s+acr[eé]scimo|com\s+juros|c/\s?juros)",
                           re.I)
_PARC_NAO_CARTAO_ANTES = re.compile(r"pix parcelado|boleto parcelado|parcel\w* (?:no|via) (?:pix|boleto)", re.I)
_PARC_NAO_CARTAO_DEPOIS = re.compile(r"(?:no|via|pelo|com)\s+(?:pix|boleto)", re.I)


def parcelas_texto(text: str) -> tuple[int, int]:
    """(máximo de parcelas, máximo sem juros) anunciados no texto da página; (0, 0) se nada."""
    mx = sj = 0
    for m in _PARC.finditer(text):
        n = int(next(g for g in m.groups() if g))
        if not 2 <= n <= 24:
            continue
        if (_PARC_NAO_CARTAO_ANTES.search(text[max(0, m.start() - 30): m.start()])
                or _PARC_NAO_CARTAO_DEPOIS.search(text[m.end(): m.end() + 25])):
            continue
        mx = max(mx, n)
        j = _JUROS_DEPOIS.match(text, m.end())
        if m.group(3) or (j and not j.group(1).lower().startswith(("com", "c/"))):
            sj = max(sj, n)
    return mx, sj


TXT_NOMES = {  # nome do gateway como aparece em frases (Rede/Stone/Koin/Zoop só com inicial maiúscula)
    "Rede": r"(?-i:e\.?Rede|Rede|REDE|Redecard)", "Cielo": r"Cielo", "Getnet": r"Get\s?net",
    "Stone": r"(?-i:Stone)", "Pagar.me": r"Pagar\.?\s?me", "PagSeguro/PagBank": r"Pag\s?Seguro|Pag\s?Bank",
    "Mercado Pago": r"Mercado\s?Pago", "Nuvem Pago": r"Nuvem\s?Pago", "PayPal": r"Pay\s?Pal", "Asaas": r"Asaas",
    "Iugu": r"Iugu", "Vindi/Yapay": r"Vindi|Yapay", "Appmax": r"Appmax", "PagHiper": r"Pag\s?Hiper",
    "Safrapay": r"Safra\s?Pay", "Moip/Wirecard": r"Moip|Wirecard", "Pagaleve (Pix parcelado)": r"Pagaleve",
    "Koin": r"(?-i:Koin)", "InfinitePay": r"Infinite\s?Pay", "Stripe": r"Stripe",
    "Efí (Gerencianet)": r"Ef[ií]\s?Bank|Gerencianet", "PicPay": r"Pic\s?Pay", "EBANX": r"Ebanx", "Adyen": r"Adyen",
    "Zoop": r"(?-i:Zoop)", "iPag": r"(?-i:iPag|IPAG)",
}
_UM_MEIO = (r"(?:pix(?: parcelado)?|boletos?(?: banc[aá]rios?)?(?: parcelados?)?|cart(?:[aã]o|[oõ]es) de d[eé]bito|"
            r"d[eé]bito|cart(?:[aã]o|[oõ]es)(?: de cr[eé]dito)?|cr[eé]dito)")
# um meio ou uma lista deles ("Pix, boleto e cartão de crédito via Mercado Pago": os três pelo Mercado Pago)
_MEIO_TXT = rf"({_UM_MEIO}(?:\s*(?:,|/|\+|\be\b|\bou\b)\s*{_UM_MEIO})*)"
# entre o meio e o "via": nem fim de frase nem OUTRO meio de pagamento. O texto da página vem emendado, sem a
# divisão dos blocos: na lista do checkout "Boleto Bancário R$ 961,18 Cartão de Crédito - Via Mercado Pago", o
# "via Mercado Pago" é do cartão, não do boleto
_OUTRO_MEIO = r"\b(?:pix|boletos?|cart(?:[aã]o|[oõ]es)|cr[eé]dito|d[eé]bito)\b"
_CONECTOR = (rf"(?:(?!{_OUTRO_MEIO})[^.!?|•\n]){{0,40}}?\b(?:via|pel[oa]|atrav[eé]s d[oa]|por meio d[oa]|com (?:o|a))\s+"
             r"(?:(?:adquirente|gateway|plataforma|intermediador[a]?|empresa)\s+)?")
_FRASES = {gw: re.compile(rf"\b{_MEIO_TXT}\b(?:{_CONECTOR}|\s*[-–(:]\s*)(?:{nome})\b", re.I)
           for gw, nome in TXT_NOMES.items()}
_UM_MEIO_RX = re.compile(_UM_MEIO, re.I)


def frases(text: str) -> list[tuple[str, str]]:
    """Pares (meio, gateway) ditos no texto: "Pix via Mercado Pago", "cartão de crédito processado pela Rede"."""
    out = []
    for gw, rx in _FRASES.items():
        for m in rx.finditer(text):
            if gw == "Rede":
                perto = text[max(0, m.start() - 60): m.end() + 60]
                if S.REDE_FALSE_POSITIVE.search(perto):
                    continue
            for um in _UM_MEIO_RX.finditer(m.group(1)):
                meio = meio_do_texto(um.group(0))
                if meio and (meio, gw) not in out:
                    out.append((meio, gw))
    return out


# ---------------------------------------------------------------------------
# Junta tudo e preenche as colunas
# ---------------------------------------------------------------------------
def _cond(mx: int, sj: int) -> str:
    if mx <= 1:
        return ""
    if sj >= mx:
        return f"até {mx}x sem juros"
    if sj > 1:
        return f"até {mx}x ({sj}x sem juros)"
    return f"até {mx}x com juros" if sj == 1 else f"até {mx}x"


def _texto_coluna(ents: dict[str, int]) -> str:
    return "; ".join(n + SUFIXO[l] for n, l in sorted(ents.items(), key=lambda x: (-x[1], x[0].lower())))


def preencher(res):
    """Monta as colunas pix, cartao_credito, cartao_parcelado… a partir do que foi visto em todas as páginas."""
    if res._wc:
        res._completo = True
        for i in res._wc:
            for meio, nome, nivel in meios_do_id(i):
                adiciona(res, meio, nome, nivel)
    for gw, meios in getattr(res, "_tela", {}).items():  # tela de pagamento vista com você: o meio de cada opção
        for meio in meios:
            adiciona(res, meio, gw, EXATO)
    niveis = {gw: ("fraca" if all(l == "fraca" for l, _ in ev) else "visto") for gw, ev in res._gw.items()}
    confirmados = {gw for gw, l in niveis.items() if l != "fraca"}  # ativo, instalado ou selo
    if not res._completo:
        for meio, gw in res._txt_meios:  # frases só valem para gateways achados no site
            if gw in niveis:
                adiciona(res, meio, gw, PROVAVEL)
        vistos = {n for d in res._meios.values() for n in d}
        if res._cartao_direto:  # Tray: cartão direto com uma adquirente; se o site citar qual, é ela
            acq = sorted(ADQUIRENTES & set(niveis))
            for gw in acq:
                adiciona(res, "cartao_credito", gw, PROVAVEL)
            if not acq:
                adiciona(res, "cartao_credito", DIRETO, PROVAVEL)
        for gw in sorted(niveis):
            nivel = EXATO if gw in confirmados else PROVAVEL
            if gw in vistos:
                continue
            if gw in ADQUIRENTES and gw in confirmados:
                adiciona(res, "cartao_credito", gw, PROVAVEL)
            elif gw in PARCELADORES:
                adiciona(res, "parcelado_sem_cartao", gw, nivel)
            elif gw in CARTEIRAS:
                adiciona(res, "outros_meios", gw, nivel)
            elif gw == "PagHiper" and gw in confirmados:
                adiciona(res, "boleto", gw, PROVAVEL)
                adiciona(res, "pix", gw, PROVAVEL)
        procs = sorted(PROCESSADORES & confirmados - vistos)
        if not res._meios.get("cartao_credito") and len(procs) == 1 and not (ADQUIRENTES & confirmados):
            adiciona(res, "cartao_credito", procs[0], PROVAVEL)  # um só gateway na loja: provavelmente faz o cartão
    for col in COLUNAS:
        if col == "cartao_parcelado":
            continue
        ents = dict(res._meios.get(col, {}))
        if max(ents.values(), default=0) >= CHECKOUT:  # visto na loja: descarta as deduções
            ents = {n: l for n, l in ents.items() if l >= CHECKOUT}
        setattr(res, col, _texto_coluna(ents))
    # cartão parcelado = gateway(s) do cartão + condições (por gateway na Nuvemshop; senão, as do texto)
    cartoes = {n: l for n, l in res._meios.get("cartao_credito", {}).items()
               if n + SUFIXO[l] in res.cartao_credito.split("; ")}
    partes = []
    parc = dict(res._parcelas)
    if DIRETO in parc:  # parcelas do cartão direto valem para a adquirente achada (ex.: Rede)
        for n in cartoes:
            if n in ADQUIRENTES:
                parc.setdefault(n, parc[DIRETO])
    if any(n in parc for n in cartoes):
        for n, l in sorted(cartoes.items(), key=lambda x: (-x[1], x[0].lower())):
            c = _cond(*parc.get(n, (0, 0)))
            partes.append(n + SUFIXO[l] + (f" — {c}" if c else ""))
        res.cartao_parcelado = "; ".join(partes)
    else:
        c = _cond(*res._parc_txt)
        base = _texto_coluna(cartoes)
        res.cartao_parcelado = (f"{base} — {c}" if base and c else base or (f"não identificado — {c}" if c else ""))
