"""Testes do detector (rode com:  python -m pytest tests   ou   python tests/test_deteccao.py)."""
import sys

import pytest
import requests
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from prospector import meios as M  # noqa: E402
from prospector import produto as P  # noqa: E402
from prospector import signatures as S  # noqa: E402
from prospector.nichos import NichoMatcher  # noqa: E402
from prospector.produto import Produto  # noqa: E402
from prospector.scraper import Result, Tela, analyze_html, classify  # noqa: E402


def _rede(html: str) -> str:
    res = Result(site="https://loja.com.br/")
    analyze_html(html, "https://loja.com.br/", res)
    classify(res, "Rede")
    return res.usa_alvo


# ---------- selos de pagamento no rodapé (caso da windistribuidora: "FORMAS DE PAGAMENTO" + logos) ----------

def test_selo_com_titulo_formas_de_pagamento_e_classes_genericas():
    html = """<footer><div class="container"><div class="col-md-4">
      <h4>FORMAS DE PAGAMENTO</h4>
      <div class="box"><img src="/uploads/2024/rede.png" alt="Rede"><img src="/uploads/visa.png" alt="Visa"></div>
    </div></div></footer>"""
    assert _rede(html) == "selo"


def test_selo_so_com_alt_e_titulo_em_span():
    html = """<div class="col"><div class="tt"><span>Formas de Pagamento</span></div>
      <div class="ct"><img src="https://cdn.x.com/i/a8f3.webp" alt="Rede"></div></div>"""
    assert _rede(html) == "selo"


def test_selo_pela_pasta_da_imagem():
    assert _rede('<div class="x"><img src="/assets/bandeiras/rede.svg"></div>') == "selo"


def test_selo_sprite_svg_e_background():
    assert _rede('<div class="formas-pagamento"><svg class="icon"><use href="/i.svg#icon-rede"></use></svg></div>') == "selo"
    assert _rede('<ul><li class="bandeira" style="background-image:url(/img/b/rede.png)"></li></ul>') == "selo"
    assert _rede('<div class="pagamentos"><span class="bandeira-rede"></span></div>') == "selo"


def test_nao_confunde_redes_sociais_e_cabo_de_rede():
    assert _rede('<footer><h4>Redes sociais</h4><img src="/img/rede.png" alt="Rede"></footer>') == "nao"
    assert _rede('<footer><div class="social"><img src="/img/rede-social.png"></div></footer>') == "nao"
    assert _rede('<div class="pagamento"><img src="/p/cabo-de-rede-cat6.jpg" alt="Cabo de rede"></div>') == "nao"
    assert _rede('<div class="pagamento"><img src="/p/cabo-de-rede.jpg"></div>') == "nao"
    assert _rede('<div class="formas-pagamento"><img src="/p/placa_rede.png"></div>') == "nao"
    assert _rede('<p>Compre cabos de rede e switches de rede 10/100 Mbps com cartão de crédito.</p>') == "nao"


def test_bloco_de_contato_no_mesmo_rodape_do_titulo_pagamento():
    # caso real (realsuplementos): div "contato-rede" = Atendimento + redes sociais, ao lado de "Formas de pagamento"
    html = """<footer class="footer"><div class="container">
      <div class="cols"><h4>Formas de pagamento</h4><img src="/img/visa.png" alt="Visa"></div>
      <div class="cols flex justify-between contato-rede"><div class="title">Atendimento</div></div>
    </div></footer>"""
    assert _rede(html) == "nao"


def test_frases_de_texto():
    assert _rede("<p>Pagamento processado com segurança pela Rede. Os dados do cartão não ficam no site.</p>") == "selo"
    assert _rede("<p>Segurança: Transações processadas pela Rede.</p>") == "selo"
    assert _rede("<p>Fale conosco Portal Rede Vitória Fechar Cotidiano</p>") == "nao"
    assert _rede("<p>transações financeiras realizadas pela rede de computadores com cartão</p>") == "nao"
    assert _rede("<p>processamento de pagamentos: PagarMe, MercadoPago, Braspag, Cielo, GetNet, eRede, SafraPay</p>") == "nao"
    assert _rede("<p>pagamento entre o Gateway e o Adquirente (Cielo, Redecard, Elavon, etc)</p>") == "nao"
    # "rede" substantivo comum (casos reais da releitura)
    assert _rede("<p>Após gerar o boleto, o pagamento poderá ser realizado através da rede bancária.</p>") == "nao"
    assert _rede("<p>O acesso será realizado através da rede pública de telefonia.</p>") == "nao"
    assert _rede("<p>6 x de R$ 266,50 Sem juros no cartão LANÇAMENTO Cabo Rede NMEA2000</p>") == "nao"
    assert _rede('<div class="menu-pagamento"><img src="/c/categoria_7.png" alt="Cabeamento de Rede"></div>') == "nao"


def test_plugin_wordpress_no_html():
    html = '<link rel="stylesheet" href="/wp-content/plugins/loja5-woo-novo-erede/assets/css/x.css">'
    assert _rede(html) == "instalado"  # plugin no site, sem ver as formas de pagamento ativas
    assert _rede('<script src="/wp-content/plugins/rede-social-share/x.js"></script>') == "nao"


# ---------- formas de pagamento ativas no checkout (API do carrinho do WooCommerce) ----------

def test_checkout_confirma_rede():
    res = Result(site="https://loja.com.br/")
    res._wc = ["pagbank_pix", "rede_credit", "rede_debit"]
    classify(res, "Rede")
    assert res.usa_alvo == "sim"
    assert "Rede (confirmado)" in res.gateways and "PagSeguro/PagBank (confirmado)" in res.gateways


def test_checkout_rebaixa_plugin_instalado_mas_desativado():
    res = Result(site="https://loja.com.br/")
    res._gw = {"Rede": [("forte", "plugin WordPress (redeIntegration) @ https://loja.com.br/wp-json/")]}
    res._wc = ["asaas-pix", "asaas-credit-card"]
    classify(res, "Rede")
    assert res.usa_alvo == "provavel"
    assert res.gateways == "Asaas (confirmado); Rede (provável)"
    assert "não está entre as formas de pagamento ativas" in res.evidencia_alvo


def test_checkout_vazio_nao_muda_nada():
    res = Result(site="https://loja.com.br/")
    res._gw = {"Rede": [("forte", "plugin WordPress (redeIntegration) @ x")]}
    res._wc = []
    classify(res, "Rede")
    assert res.usa_alvo == "instalado"


# ---------- qual gateway faz cada meio de pagamento (Pix, cartão, parcelado…) ----------

def _meios(paginas=(), wc=None) -> Result:
    res = Result(site="https://loja.com.br/")
    for h in paginas:
        analyze_html(h, "https://loja.com.br/", res)
    if wc is not None:
        res._wc = wc
    classify(res, "Rede")
    return res


def test_checkout_woocommerce_separa_cartao_e_pix():
    # caso shoplaverti: cartão pela Rede, Pix e boleto pelo Mercado Pago
    res = _meios(wc=["virtuaria_erede_credit", "woo-mercado-pago-pix", "woo-mercado-pago-ticket", "bacs"])
    assert res.cartao_credito == "Rede" and res.cartao_parcelado == "Rede"
    assert res.pix == "Mercado Pago" and res.boleto == "Mercado Pago"
    assert res.outros_meios == "Transferência bancária"


def test_checkout_redirecionado_debito_e_parcelado_sem_cartao():
    res = _meios(wc=["woo-mercado-pago-basic", "woo-mercado-pago-credits", "wc_piggly_pix_gateway", "rede_debit",
                     "loja5_woo_novo_erede"])
    assert res.cartao_credito == "Rede; Mercado Pago (checkout)"
    assert res.pix == "Pix manual (Piggly); Mercado Pago (checkout)"
    assert res.cartao_debito == "Rede"
    assert res.parcelado_sem_cartao == "Mercado Pago (Linha de Crédito)"


def test_janela_de_parcelas_da_nuvemshop():
    html = r"""<div id="installments-modal">
      <ul><li class="js-installments-gw-tab tab active" data-code="iPag Pagamentos Digitais">iPag</li>
          <li class="js-installments-gw-tab tab" data-code="Stone">Stone</li></ul>
      <div id="installment_ipag-pagamentos-digitais" class="js-gw-tab-pane">
        <div class="js-payment-method-title js-payment-method-title-credit_card">Cartões de crédito</div></div>
      <div id="installment_stone" class="js-gw-tab-pane">
        <div class="js-payment-method-title js-payment-method-title-pix">Pix</div></div></div>
    <script>var v = {"installments_data":"{\"iPag Pagamentos Digitais\":{\"1\":{\"without_interests\":true},\"2\":{\"without_interests\":true},\"3\":{\"without_interests\":false}}}"};</script>"""
    res = _meios([html])
    assert res.cartao_credito == "iPag" and res.pix == "Stone" and res.boleto == ""
    assert res.cartao_parcelado == "iPag — até 3x (2x sem juros)"
    assert "iPag (confirmado)" in res.gateways and "Stone (confirmado)" in res.gateways


def _janela_nuvemshop(abas: dict[str, list[str]], parcelas: dict[str, int]) -> str:
    """Janela de parcelas da Nuvemshop: {nome da aba: [métodos]} e {nome da aba: nº de parcelas}."""
    import json
    import re

    slug = lambda t: re.sub(r"[^a-z0-9]+", "-", t.lower()).strip("-")  # noqa: E731
    lis = "".join(f'<li class="js-installments-gw-tab tab" data-code="{a}">{a}</li>' for a in abas)
    panes = "".join(f'<div id="installment_{slug(a)}" class="js-gw-tab-pane">'
                    + "".join(f'<div class="js-payment-method-title js-payment-method-title-{m}">{m}</div>' for m in ms)
                    + "</div>" for a, ms in abas.items())
    dados = {a: {str(i): {"without_interests": True} for i in range(1, n + 1)} for a, n in parcelas.items()}
    return (f'<div id="installments-modal"><ul>{lis}</ul>{panes}</div><script>var v = '
            + json.dumps({"installments_data": json.dumps(dados)}) + ";</script>")


def test_nuvemshop_um_gateway_por_forma_de_pagamento():
    # caso tjatacadao: a janela mostra as abas Nuvem Pago (cartão e Pix) e ASAAS (boleto, cartão e Pix), mas o
    # checkout da Nuvemshop aceita um meio só por forma de pagamento: cartão e Pix ficam com o Nuvem Pago
    html = _janela_nuvemshop({"Nuvem Pago": ["credit_card", "pix"], "ASAAS": ["boleto", "credit_card", "pix"],
                              "Personalizado": ["cash"]}, {"Nuvem Pago": 12, "ASAAS": 3})
    res = _meios([html])
    assert res.cartao_credito == "Nuvem Pago" and res.pix == "Nuvem Pago" and res.boleto == "Asaas"
    assert res.cartao_parcelado == "Nuvem Pago — até 12x sem juros"
    assert "Asaas (confirmado)" in res.gateways  # o boleto é do Asaas
    assert "cartão e Pix ficam com o Nuvem Pago" in " ".join(e for _, e in res._gw["Asaas"])
    # Asaas só com cartão e Pix: no checkout ele não aparece → só "instalado"
    res = _meios([_janela_nuvemshop({"Nuvem Pago": ["credit_card", "pix"], "ASAAS": ["credit_card", "pix"]},
                                    {"Nuvem Pago": 12, "ASAAS": 3})])
    assert "Asaas (instalado)" in res.gateways and "Asaas" not in res.cartao_credito + res.pix
    # Mercado Pago tem checkout padrão: nas formas do Nuvem Pago, aparece como opção externa
    res = _meios([_janela_nuvemshop({"Nuvem Pago": ["credit_card", "pix"],
                                     "Mercado Pago": ["credit_card", "pix", "boleto"]}, {"Nuvem Pago": 6})])
    assert res.cartao_credito == "Nuvem Pago; Mercado Pago (checkout)" and res.boleto == "Mercado Pago"
    assert "Mercado Pago (confirmado)" in res.gateways
    # sem Nuvem Pago, cada aba vale como antes
    res = _meios([_janela_nuvemshop({"ASAAS": ["boleto", "credit_card", "pix"]}, {"ASAAS": 3})])
    assert res.cartao_credito == "Asaas" and res.pix == "Asaas" and res.boleto == "Asaas"
    # tema que mostra as abas sem os meios dentro (caso epic3dprint): a aba já prova que o app está ativo
    res = _meios([_janela_nuvemshop({"Nuvem Pago": [], "PayPal": []}, {})])
    assert "Nuvem Pago (confirmado)" in res.gateways and "PayPal (confirmado)" in res.gateways


def test_logo_do_nuvem_pago_no_cabecalho_nao_conta():
    # a Nuvemshop põe esse <meta> em todas as lojas, até nas que usam Stone ou Mercado Pago
    res = _meios(['<meta name="nuvempay-logo" content="//d26.cloudfront.net/logos/payment/nuvempago@2x.png" />'])
    assert "Nuvem Pago" not in res.gateways


def test_selos_da_tray_com_gateway_no_nome():
    html = """<footer><ul class="payment-list">
      <li class="payment-form"><img data-src="https://images.tcdn.com.br/f/pag_peqpix.png" alt="Pix - Mercado Pago"></li>
      <li class="payment-form"><img data-src="https://images.tcdn.com.br/f/pag_peqboletotraycheckout.png"
          alt="Boleto - Mercado Pago"></li>
      <li class="payment-form"><img data-src="https://images.tcdn.com.br/f/pag_peqcartaovisa.png" alt="Cartão Visa"></li>
    </ul></footer><p>Segurança: Transações processadas pela Rede.</p><p>ou 12x de R$ 1.234,56 sem juros</p>"""
    res = _meios([html])
    assert res.pix == "Mercado Pago" and res.boleto == "Mercado Pago"
    assert res.cartao_credito == "Rede (provável)"  # bandeira sem gateway = adquirente própria; o site cita a Rede
    assert res.cartao_parcelado == "Rede (provável) — até 12x sem juros"
    assert "Vindi" not in res.gateways  # o ícone de boleto da Tray é o mesmo para qualquer gateway
    # a Tray gera esses ícones das formas de pagamento ativas: o gateway do nome está confirmado
    assert "Mercado Pago (confirmado)" in res.gateways
    vindi = _gateways('<footer><img data-src="https://images.tcdn.com.br/f/pag_peqpix.png" alt="Pix - Vindi"></footer>')
    assert vindi.gateways == "Vindi/Yapay (confirmado)"
    assert any(n == "ativo" and "ícone de pagamento da Tray: Pix - Vindi" in e for n, e in vindi._gw["Vindi/Yapay"])


def test_parcelas_no_texto():
    assert M.parcelas_texto("ou 12x de R$ 9,90 sem juros") == (12, 12)
    assert M.parcelas_texto("Parcele em até 10x no cartão") == (10, 0)
    assert M.parcelas_texto("2x sem juros (parcela mínima R$ 50) ou até 6x com juros") == (6, 2)
    assert M.parcelas_texto("R$ 95,00 no Pix ou 12x de R$ 9,00 sem juros") == (12, 12)
    assert M.parcelas_texto("Pix parcelado em até 12x") == (0, 0)
    assert M.parcelas_texto("ou 3x no Pix") == (0, 0)


def test_frases_ligam_meio_e_gateway():
    res = _meios(["<p>Pagamento seguro: Pix via Mercado Pago e cartão de crédito processado pela Rede.</p>"
                  '<footer class="pagamento"><img src="/b/mercadopago.png" alt="Mercado Pago"></footer>'])
    assert res.pix == "Mercado Pago (provável)"
    assert res.cartao_credito == "Rede (provável)"


# ---------- nicho pelo conteúdo ----------

def test_distribuidora_de_suplementos_entra_em_suplementos():
    m = NichoMatcher.from_arg("suplementos")
    assert m.match("https://windistribuidora.com/", "Win Distribuidora | Atacado", "",
                   "Whey Protein, Creatina, Pré Treino e BCAA com preço de atacado")
    assert m.match("https://growthsupplements.com.br/", "", "", "")


def test_academia_ou_moda_fitness_nao_viram_suplementos():
    m = NichoMatcher.from_arg("suplementos")
    assert not m.match("https://academiax.com.br/", "Academia X Fitness", "", "planos fitness academia proteina")
    assert not m.match("https://modafit.com.br/", "Moda Fitness", "", "leggings tops fitness academia")


# ---------- tela de verificação ("não sou robô") x página normal com script anti-robô ----------

def test_loja_com_turnstile_na_newsletter_nao_e_bloqueio():
    # Nuvemshop: a página inteira vem, só o formulário de newsletter carrega o Turnstile
    html = ("<html><head><title>Loja Closet Moda Praia</title>"
            '<link rel="preconnect" href="https://challenges.cloudflare.com"></head><body>'
            + '<a href="/produtos/biquini-1/">Biquíni</a>' * 40 + "x" * 80_000 + "</body></html>")
    assert not S.tela_de_verificacao(html)
    # VTEX com Incapsula: script no fim de uma página completa
    html2 = ("<html><head><title>Loja Porto</title></head><body>" + "<a href='/p'>p</a>" * 30 + "y" * 90_000
             + '<script src="/_Incapsula_Resource?SWJIYLWA=1"></script></body></html>')
    assert not S.tela_de_verificacao(html2)


def test_telas_de_verificacao_de_verdade():
    assert S.tela_de_verificacao("<html><head><title>Just a moment...</title></head><body>"
                                 "<script src='https://challenges.cloudflare.com/x.js'></script></body></html>")
    assert S.tela_de_verificacao('<html><head><title>Atacado X - Verificando acesso...</title></head><body><form>'
                                 '<div class="cf-turnstile" data-action="wbuy-store-check"></div></form></body></html>')
    assert S.tela_de_verificacao("<html><head><title>Attention Required! | Cloudflare</title></head><body>"
                                 "Sorry, you have been blocked</body></html>")


# ---------- busca por produto ----------

def test_produto_acha_plural_e_endereco():
    p = Produto("monitor, cadeira gamer, colchão")
    for t in ("Monitor Gamer LG 24", "/produtos/monitores-samsung/", "cadeiras-gamers-pretas", "Colchões casal",
              "colchao-ortobom"):
        assert p.acha(t), t
    for t in ("monitoramento", "câmera de monitoramento", "cadeira de escritório"):
        assert not p.acha(t), t
    assert p.match_domain("lojademonitores.com.br") == ["monitor"]


def test_produto_nos_links_da_loja_e_caixa_de_busca():
    from bs4 import BeautifulSoup

    html = ('<html><body><nav><a href="/categorias/monitores/">Monitores</a><a href="/busca?q=monitor">x</a>'
            '<a href="https://outra.com/monitor">fora</a></nav>'
            '<a href="/produto/kit-teclado-mouse/">Kit Teclado e Mouse R$ 99,00</a>'
            '<form action="/loja/busca/" method="get"><input type="text" name="buscaPor"></form></body></html>')
    res = Result(site="https://loja.com.br/")
    P.nas_paginas(BeautifulSoup(html, "lxml"), "https://loja.com.br/", Produto("monitor"), res)
    assert res._prod_links == [("Monitores", "https://loja.com.br/categorias/monitores/")]
    assert res._busca_form == ("https://loja.com.br/loja/busca/", "buscaPor", [])


class _Resp:
    def __init__(self, corpo, status=200):
        self.content = corpo.encode() if isinstance(corpo, str) else corpo
        self.status_code = status
        self.headers = {"content-type": "application/xml"}
        self.url = ""


class _FetcherFalso:
    def __init__(self, paginas):
        self.paginas, self.robots = paginas, {}

    def get(self, url, max_bytes=0):
        if url not in self.paginas:
            return _Resp("", 404)
        return _Resp(self.paginas[url])


def test_produto_no_mapa_do_site_com_indice_e_gzip():
    import gzip

    indice = ('<?xml version="1.0"?><sitemapindex><sitemap><loc>https://loja.com.br/blog-sitemap.xml</loc></sitemap>'
              '<sitemap><loc>https://loja.com.br/product-sitemap.xml.gz</loc></sitemap></sitemapindex>')
    produtos = ('<urlset><url><loc>https://loja.com.br/produto/mouse-gamer/</loc></url>'
                '<url><loc>https://loja.com.br/produto/monitor-lg-24-ips-1827/</loc></url></urlset>')
    f = _FetcherFalso({"https://loja.com.br/sitemap.xml": indice,
                       "https://loja.com.br/product-sitemap.xml.gz": gzip.compress(produtos.encode())})
    achados, conferidos, tudo = P.no_sitemap(f, "https://loja.com.br", Produto("monitor"))
    assert achados == [("monitor lg 24 ips", "https://loja.com.br/produto/monitor-lg-24-ips-1827/")]
    assert conferidos == 2 and tudo
    res = Result(site="https://loja.com.br/", url_final="https://loja.com.br/")
    P.verificar(f, res, Produto("notebook"))
    assert res.vende_produto == "nao"


def test_releitura_substitui_leitura_bloqueada_com_outro_destino(tmp_path):
    from prospector import compilar
    antiga = [{"site": "https://azloja.com.br/", "status": "bloqueado_antibot", "gateways": "Nuvem Pago (confirmado)",
               "url_final": "https://loja.acrilzano.com.br/", "nicho": "decoração"}]
    nova = [{"site": "https://azloja.com.br/", "status": "ok", "gateways": "",
             "url_final": "https://loja.acrilzano.com.br/"}]
    falhou = [{"site": "https://azloja.com.br/", "status": "http_403", "gateways": ""}]
    a, b, c = tmp_path / "a.json", tmp_path / "b.json", tmp_path / "c.json"
    for arq, linhas in ((a, antiga), (b, nova), (c, falhou)):
        arq.write_text(compilar.json.dumps(linhas), encoding="utf-8")
    rows = compilar.load([str(a), str(b)])
    assert len(rows) == 1 and rows[0]["status"] == "ok" and not rows[0]["gateways"]
    assert rows[0]["nicho"] == "decoração"
    rows = compilar.load([str(a), str(b), str(c)])  # nova falha não apaga a leitura boa
    assert len(rows) == 1 and rows[0]["status"] == "ok"


def test_planilha_de_todos_os_gateways(tmp_path):
    from openpyxl import load_workbook

    from prospector import compilar
    linhas = [
        {"site": "https://a.com.br/", "status": "ok", "pix": "", "gateways": "Cielo (confirmado); Mercado Pago (provável)",
         "vende_produto": "sim"},
        {"site": "https://b.com.br/", "status": "ok", "pix": "", "gateways": "Cielo (provável)", "vende_produto": "nao"},
        {"site": "https://c.com.br/", "status": "ok", "pix": "", "gateways": "PagSeguro/PagBank (confirmado)",
         "vende_produto": "sim"},
        {"site": "https://g.com.br/", "status": "ok", "pix": "", "gateways": "Cielo (instalado)"},
        # rótulo antigo "(media)" = selo
        {"site": "https://f.com.br/", "status": "ok", "pix": "", "gateways": "Cielo (media)"},
        # leitura antiga (sem as colunas por meio): o "Nuvem Pago" vinha de uma etiqueta de toda loja Nuvemshop
        {"site": "https://d.com.br/", "status": "ok", "gateways": "Nuvem Pago (forte)", "plataforma": "Nuvemshop"},
        # leitura antiga com a Rede como alvo: o filtro de falso positivo da Rede vale também aqui
        {"site": "https://e.com.br/", "status": "ok", "alvo": "Rede", "usa_alvo": "provavel",
         "gateways": "Rede (provável)", "evidencia_alvo": "texto 'redes sociais' @ https://e.com.br/"},
    ]
    arq = tmp_path / "v.json"
    arq.write_text(compilar.json.dumps(linhas), encoding="utf-8")
    saida = compilar.main([str(arq), "-o", str(tmp_path / "p.xlsx"), "--quieto"])
    wb = load_workbook(saida)
    assert wb.sheetnames[:3] == ["Resumo", "Cielo", "Mercado Pago"]
    assert "PagSeguro PagBank" in wb.sheetnames and "Nuvem Pago" not in wb.sheetnames and "Rede" not in wb.sheetnames
    resumo = [r for r in wb["Resumo"].iter_rows(values_only=True)][1:4]
    assert next(wb["Resumo"].iter_rows(values_only=True)) == ("gateway", "lojas", "confirmado", "instalado", "selo",
                                                              "provável")
    assert resumo[0] == ("Cielo", 4, 1, 1, 1, 1)
    cielo = list(wb["Cielo"].iter_rows(values_only=True))
    assert "uso" in cielo[0] and "usa_alvo" not in cielo[0]
    assert [(r[0], r[cielo[0].index("uso")]) for r in cielo[1:]] == [("https://a.com.br/", "confirmado"),
                                                                       ("https://g.com.br/", "instalado"),
                                                                       ("https://f.com.br/", "selo"),
                                                                       ("https://b.com.br/", "provável")]
    assert [r[0] for r in wb["Gateway identificado"].iter_rows(values_only=True)][1:] == [
        "https://a.com.br/", "https://c.com.br/", "https://g.com.br/", "https://f.com.br/"]
    # com produto: as abas de gateway só têm quem vende
    saida = compilar.main([str(arq), "-o", str(tmp_path / "q.xlsx"), "--produto", "monitor -pressao", "--so-alvo",
                           "--quieto"])
    wb = load_workbook(saida)
    assert wb.sheetnames[:3] == ["Resumo", "monitor", "Cielo"]
    assert [r[0] for r in wb["Cielo"].iter_rows(values_only=True)][1:] == ["https://a.com.br/"]
    assert next(wb["Legenda"].iter_rows(min_row=2, values_only=True))[0] == "Busca"


def test_planilha_produto_com_um_gateway_tem_todas_as_lojas_dele(tmp_path):
    """Busca por produto com um gateway: a aba do produto vem primeiro (a prioridade), mas as outras lojas com o
    gateway continuam na planilha, numa aba com todas (as do produto no começo)."""
    from openpyxl import load_workbook

    from prospector import compilar

    def linha(site, uso, vende, gw="Getnet (confirmado)"):
        return {"site": f"https://{site}/", "status": "ok", "alvo": "Getnet", "usa_alvo": uso, "gateways": gw,
                "evidencia_alvo": "forma de pagamento ativa no checkout (getnet-creditcard)" if uso == "sim" else
                "selo/imagem 'getnet.png' @ x", "vende_produto": vende, "loja_virtual": "sim"}

    linhas = [linha("sem.com.br", "sim", "nao"), linha("perfumes.com.br", "selo", "sim"),
              linha("bloqueia.com.br", "sim", "nao_verificado"), linha("cheirosa.com.br", "sim", "sim"),
              linha("talvez.com.br", "sim", "provavel"),
              linha("outra.com.br", "nao", "sim", gw="Cielo (confirmado)")]
    arq = tmp_path / "v.json"
    arq.write_text(compilar.json.dumps(linhas), encoding="utf-8")
    saida = compilar.main([str(arq), "-o", str(tmp_path / "p.xlsx"), "--alvo", "Getnet", "--produto", "perfume",
                           "--so-alvo", "--quieto"])
    wb = load_workbook(saida)
    assert wb.sheetnames == ["Getnet - perfume", "Getnet", "Getnet - conferir perfume", "Verificar manualmente",
                             "Legenda"]

    def sites(aba):
        return [r[0].replace("https://", "").rstrip("/") for r in wb[aba].iter_rows(min_row=2, values_only=True)]

    assert sites("Getnet - perfume") == ["cheirosa.com.br", "talvez.com.br", "perfumes.com.br"]
    # todas as lojas com Getnet: primeiro as de perfume, depois as que não deu para conferir, depois as outras
    assert sites("Getnet") == ["cheirosa.com.br", "perfumes.com.br", "talvez.com.br", "bloqueia.com.br",
                               "sem.com.br"]
    assert sites("Getnet - conferir perfume") == ["bloqueia.com.br"]
    legenda = [r[0] for r in wb["Legenda"].iter_rows(min_row=2, values_only=True)]
    assert 'Aba "Getnet"' in legenda and 'Aba "Getnet - conferir perfume"' in legenda


def test_assistente_aceita_todos_ou_nome_do_gateway(monkeypatch):
    import iniciar
    for digitado, esperado in (("", "todos"), ("todas", "todos"), ("todas as gateways", "todos"), ("REDE", "Rede"),
                               ("cielo", "Cielo"), ("pagbank", "PagSeguro/PagBank"), ("2", "Rede")):
        monkeypatch.setattr(iniciar, "perguntar", lambda texto, padrao="", d=digitado: d or padrao)
        assert iniciar.escolher_gateway() == esperado, digitado


def test_produto_nao_conta_item_para_o_produto():
    p = Produto("monitor")
    for nome in ("Monitor Gamer LG 24", "Monitores /informatica/monitores", "USB-C Monitor Portátil 15",
                 "Monitor LG com suporte", "Atomos Ninja V 4K Recording Monitor"):
        assert p.principal(nome), nome
    for nome in ("Suporte para Monitor /suporte-para-monitor", "luminária LED p/ monitor", "suporte monitor office",
                 "Bicicleta Ergométrica com Monitor", "Fone de ouvido Monitor KZ", "/acessorios-para-monitores/x",
                 "suporte para TV e monitor de 10 a 100"):
        assert not p.principal(nome), nome


def test_produto_com_palavras_para_excluir():
    p = Produto("monitor - pressao -cardiaco, notebook -usado")
    assert p.termos == ["monitor", "notebook"] and p.texto == "monitor -pressao -cardiaco, notebook -usado"
    assert p.nome == "monitor, notebook"
    assert p.principal("Monitor LG 24") and p.principal("Notebook Dell")
    for nome in ("Monitor de Pressão Arterial", "Monitor de Frequência Cardíaca", "Notebook Dell usado"):
        assert not p.principal(nome), nome
    with pytest.raises(ValueError):
        Produto("-pressao")


def test_produto_com_medidas_e_virgula_decimal():
    # a vírgula de "1,75" não separa produtos; as medidas não são exigidas (cada loja escreve de um jeito)
    p = Produto("filamento PLA 1,75mm 1kg")
    assert p.texto == "filamento PLA 1,75mm 1kg" and p.termos == ["filamento PLA 1,75mm 1kg"]
    assert p.nome == "filamento PLA" and p.buscas == ["filamento PLA"] and p.medidas == ["1,75mm", "1kg"]
    assert Produto(p.texto).texto == p.texto
    for nome in ("Filamento PLA 1,75mm 1kg Preto", "Filamento PLA Basic 1.75mm 1kg", "Filamento 3D PLA 1,75 mm 1 kg",
                 "/produto/filamento-pla-175mm-1kg-branco", "Filamento PLA Preto - 1kg", "PLA Filament 1.75mm 1kg",
                 "/categoria/filamentos/pla/", "Filamento para impressora 3D PLA+"):
        assert p.principal(nome), nome
    for nome in ("Filamento ABS 1,75mm 1kg", "Filamento PETG 1kg", "Suporte para filamento PLA", "Placa 1,75mm 1kg",
                 "Secador de Filamento PLA"):
        assert not p.principal(nome), nome
    # os sites com "filamento" no nome vêm primeiro na lista
    assert p.no_dominio == ["filamento"]
    for dom in ("filamentos3dbrasil.com.br", "centraldofilamento.com.br", "kryptonfilamentos.com.br"):
        assert p.match_domain(dom), dom
    assert not p.match_domain("planetaplay.com.br")
    # as palavras derivadas também: perfumaria e perfumista são lojas de perfume, sapataria de sapato
    perfume = Produto("perfume")
    for dom in ("perfumariasumire.com.br", "perfumistta.com.br", "vidaperfumada.com.br", "lojadeperfumes.com.br"):
        assert perfume.match_domain(dom), dom
    assert not perfume.match_domain("perfil.com.br")
    assert perfume.no_dominio == ["perfume"]  # nas mensagens fica a palavra digitada
    assert Produto("sapato").match_domain("sapatariadocentro.com.br")
    assert Produto("monitor, notebook").termos == ["monitor", "notebook"]
    assert Produto("tv 50 polegadas, monitor 24\"").nome == "tv, monitor"


def test_produto_palavras_principais_em_qualquer_ordem():
    p = Produto("cama de casal, iphone 15, vitamina c")
    assert p.buscas == ["cama casal", "iphone 15", "vitamina c"] and p.medidas == []
    for nome in ("Cama Box Casal Queen", "Cama de Casal", "/casal/cama-box", "iPhone 15 Pro 128GB", "/vitamina-c-1000mg"):
        assert p.principal(nome), nome
    for nome in ("Cama de solteiro", "iPhone 13 com tela 15", "Vitamina D3", "Casal de pássaros"):
        assert not p.principal(nome), nome


def test_busca_da_loja_usa_so_as_palavras_principais():
    pedidos = []

    class Woo:
        status_code = 200

        def json(self):
            return [{"name": "Filamento PLA Silk 1.75mm 1kg", "permalink": "https://loja.com.br/p/filamento-pla-silk/"},
                    {"name": "Bico 0,4mm para filamento PLA", "permalink": "https://loja.com.br/p/bico/"}]

    class F:
        robots = {}

        def get(self, url, max_bytes=0):
            pedidos.append(url)
            return Woo()

    achados = P.busca_woocommerce(F(), "https://loja.com.br", Produto("filamento PLA 1,75mm 1kg"))
    assert pedidos == ["https://loja.com.br/wp-json/wc/store/v1/products?search=filamento%20PLA&per_page=20"]
    assert achados == [("Filamento PLA Silk 1.75mm 1kg", "https://loja.com.br/p/filamento-pla-silk/")]


def test_woocommerce_sem_produto_nenhum_nao_vira_nao_vende():
    class Lista:
        status_code = 200

        def __init__(self, dados):
            self.dados = dados

        def json(self):
            return self.dados

    class F:
        robots = {}

        def __init__(self, catalogo):
            self.catalogo = catalogo

        def get(self, url, max_bytes=0):
            return Lista([] if "search=" in url else self.catalogo)

    prod = Produto("filamento PLA")
    # WooCommerce instalado sem produto nenhum (o catálogo é uma página comum): não dá para dizer que não vende
    assert P.busca_woocommerce(F([]), "https://loja.com.br", prod) is None
    # loja com produtos, mas nenhum com esse nome: aí sim, não vende
    assert P.busca_woocommerce(F([{"name": "Resina 3D", "permalink": "https://loja.com.br/p/resina/"}]),
                               "https://loja.com.br", prod) == []


def test_caixa_de_busca_que_nao_repete_a_busca_nao_conta():
    class Pagina:
        status_code = 200

        def __init__(self, html):
            self.content, self.url = html.encode(), ""

    class F:
        robots = {}

        def __init__(self, html):
            self.html = html

        def get(self, url, max_bytes=0):
            return Pagina(self.html)

    form = ("https://loja.com.br/", "nome", [])
    prod = Produto("filamento PLA")
    # formulário de contato com campo "nome": a resposta é a página inicial de novo, não um resultado de busca
    inicial = '<html><body><a href="/filamentos">Filamentos</a><form><input name="nome"></form></body></html>'
    assert P.na_busca(F(inicial), form, prod) is None
    resultado = ('<html><body><h1>Resultados para "filamento PLA"</h1>'
                 '<a href="/produto/filamento-pla-preto">Filamento PLA Preto 1kg</a></body></html>')
    assert P.na_busca(F(resultado), form, prod) == [("Filamento PLA Preto 1kg",
                                                       "https://loja.com.br/produto/filamento-pla-preto")]
    vazio = '<html><body><p>Nenhum produto encontrado para filamento PLA</p></body></html>'
    assert P.na_busca(F(vazio), form, prod) == []


def test_palavras_do_nome_dos_sites_so_ordenam_a_lista():
    p = Produto("filamento PLA").usar_nomes_de_site("3d, maker, pet")
    assert p.nomes_site == ["3d", "maker", "pet"]
    for dom in ("3dlab.com.br", "voolt3d.com.br", "maker3dshop.com.br", "www.3dfila.com.br", "makerstore.com.br",
                "lojapet.com.br"):
        assert p.match_domain(dom), dom
    for dom in ("x83dk9.com", "28d3kfnf3d.com", "3d.com.br", "carpete.com.br", "planeta.com.br"):
        assert not p.match_domain(dom), dom
    assert p.match_domain("filamentos3dbrasil.com.br", so_produto=True) == ["filament"]
    assert not p.match_domain("3dlab.com.br", so_produto=True)
    assert p.principal("Filamento PLA Branco") and not p.principal("Impressora 3D Maker")  # o produto não muda


def test_endereco_que_responde_xml_nao_e_pagina():
    import requests

    from prospector.scraper import _e_xml

    def resp(tipo):
        r = requests.Response()
        r.headers["content-type"] = tipo
        return r

    erro_cdn = '<?xml version="1.0" encoding="UTF-8"?><Error><Code>AccessDenied</Code></Error>'
    feed = '<rss version="2.0"><channel><title>Blog</title></channel></rss>'
    xhtml = ('<?xml version="1.0" encoding="UTF-8"?>\n<!DOCTYPE html PUBLIC "-//W3C//DTD XHTML 1.0 Strict//EN" '
             '"http://www.w3.org/TR/xhtml1/DTD/xhtml1-strict.dtd">\n<html xmlns="http://www.w3.org/1999/xhtml">')
    assert _e_xml(resp("application/xml"), erro_cdn) and _e_xml(resp(""), erro_cdn)
    assert _e_xml(resp("text/xml; charset=utf-8"), feed)
    assert not _e_xml(resp("application/xhtml+xml"), xhtml) and not _e_xml(resp("text/xml"), xhtml)
    assert not _e_xml(resp("text/html"), "<!DOCTYPE html><head><title>Loja</title></head>")


def test_aviso_de_xml_lido_como_html_nao_aparece_na_tela():
    import subprocess

    raiz = Path(__file__).resolve().parent.parent
    codigo = ("from prospector.scraper import Result, analyze_html\n"
              "analyze_html('<?xml version=\"1.0\"?><urlset><url><loc>https://a.com.br/</loc></url></urlset>', "
              "'https://a.com.br/', Result(site='https://a.com.br/'))\n")
    p = subprocess.run([sys.executable, "-W", "always", "-c", codigo], cwd=raiz, capture_output=True, text=True)
    assert p.returncode == 0, p.stderr
    assert "Warning" not in p.stderr, p.stderr


def test_sites_ja_lidos_sem_o_gateway_ficam_no_fim(tmp_path):
    import json
    import os
    import time

    from openpyxl import Workbook

    import iniciar
    from prospector import discover

    (tmp_path / "busca_rede").mkdir()
    (tmp_path / "busca_rede" / "varredura.json").write_text(json.dumps([
        {"site": "https://a.com.br/", "status": "ok", "alvo": "Rede", "usa_alvo": "nao",
         "gateways": "Cielo (confirmado)", "loja_virtual": "sim"},
        {"site": "https://www.b.com.br/", "status": "ok", "alvo": "Rede", "usa_alvo": "sim",
         "gateways": "Rede (confirmado)", "loja_virtual": "sim"},
        {"site": "https://c.com.br/", "status": "http_403", "alvo": "Rede", "usa_alvo": "nao", "gateways": ""},
        {"site": "https://d.com.br/", "status": "ok", "alvo": "Rede", "usa_alvo": "nao", "gateways": "",
         "loja_virtual": "nao"},
        {"site": "https://e.com.br/", "status": "ok", "alvo": "Rede", "usa_alvo": "nao", "gateways": "",
         "loja_virtual": "sim"},
    ]), encoding="utf-8")
    wb = Workbook()
    ws = wb.active
    ws.title = "Todos"
    ws.append(["site", "gateways", "status"])
    ws.append(["https://e.com.br/", "Rede (provável)", "ok"])  # outra leitura com Rede: não vai para o fim
    ws.append(["https://f.com.br/", "Mercado Pago (confirmado)", "ok"])
    wb.save(tmp_path / "anterior.xlsx")
    (tmp_path / "antiga").mkdir()
    velha = tmp_path / "antiga" / "varredura.json"
    velha.write_text(json.dumps([{"site": "https://g.com.br/", "status": "ok", "gateways": "", "loja_virtual": "nao"}]),
                     encoding="utf-8")
    meses = time.time() - 200 * 86400
    os.utime(velha, (meses, meses))  # leitura de mais de 6 meses: lê de novo

    assert discover.ja_lidos("Rede", tmp_path) == {"a.com.br", "d.com.br", "f.com.br"}
    assert discover.ja_lidos(None, tmp_path) == {"d.com.br"}
    assert discover.ja_lidos(None, tmp_path, dias=365) == {"d.com.br", "g.com.br"}
    assert discover.lojas_conhecidas("Rede", tmp_path) == ["https://www.b.com.br/"]
    listas = iniciar._lidos_no_fim([["a.com.br", "x.com.br"], ["d.com.br", "y.com.br", "f.com.br"]],
                                   discover.ja_lidos("Rede", tmp_path))
    assert listas == [["x.com.br"], ["y.com.br"], ["a.com.br", "d.com.br", "f.com.br"]]


# ---------- sites que falham: motivo, endereço sem https, fora do ar, .shop/.store ----------

class _SessaoSemRede:
    def get(self, *a, **k):
        raise requests.ConnectionError("sem rede no teste")


class _RespPagina:
    def __init__(self, url, corpo="", status=200, tipo="text/html; charset=utf-8"):
        self.url, self.status_code, self.content = url, status, corpo.encode()
        self.headers = {"content-type": tipo}


class _FetcherPaginas:
    """get_pagina: devolve a resposta ou levanta a exceção cadastrada para o endereço."""

    def __init__(self, respostas):
        self.respostas, self.robots, self.s, self.pedidos = respostas, {}, _SessaoSemRede(), []

    def get_pagina(self, url, max_bytes=0):
        self.pedidos.append(url)
        r = self.respostas.get(url, requests.ConnectionError("Failed to resolve 'x' ([Errno 11001] getaddrinfo failed)"))
        if isinstance(r, Exception):
            raise r
        return r

    get = get_pagina


def test_motivo_de_cada_falha():
    from prospector.scraper import status_do_erro

    assert status_do_erro(requests.ConnectionError(
        "HTTPSConnectionPool(host='x.com.br'): Max retries (Caused by NameResolutionError(\"Failed to resolve "
        "'x.com.br' ([Errno -2] Name or service not known)\"))")) == "fora_do_ar"
    assert status_do_erro(requests.ConnectionError("[WinError 10061] Nenhuma conexão pôde ser feita")) == "fora_do_ar"
    assert status_do_erro(requests.ConnectionError("Page.goto: net::ERR_NAME_NOT_RESOLVED at https://x/")) == "fora_do_ar"
    assert status_do_erro(requests.ConnectionError("Connection aborted. Connection reset by peer")) == "erro: ConnectionError"
    # o DNS não respondeu (internet caiu, roteador sobrecarregado): não é endereço inexistente
    for msg in ("Failed to resolve 'x.com.br' ([Errno -3] Temporary failure in name resolution)",
                "NameResolutionError(\"Failed to resolve 'x.com.br' ([Errno 11002] getaddrinfo failed)\")",
                "Page.goto: net::ERR_NAME_RESOLUTION_FAILED at https://x.com.br/"):
        assert status_do_erro(requests.ConnectionError(msg)) == "erro: ConnectionError", msg
    assert status_do_erro(requests.ConnectionError(
        "Failed to resolve 'x.com.br' ([Errno 11001] getaddrinfo failed)")) == "fora_do_ar"
    assert status_do_erro(requests.exceptions.SSLError("certificate verify failed")) == "erro: SSLError"
    assert status_do_erro(requests.ConnectTimeout("connect timeout")) == "erro: ConnectTimeout"
    assert status_do_erro(requests.ReadTimeout("read timeout")) == "erro: ReadTimeout"


def test_cloudflare_sem_servidor_e_endereco_que_nao_existe_ficam_fora_do_ar():
    from prospector.scraper import _scan_site

    f = _FetcherPaginas({"https://premiozone.shop/": _RespPagina("https://premiozone.shop/", "error code: 523", 523)})
    r = _scan_site(f, "premiozone.shop", "Rede", True, None)
    assert r.status == "fora_do_ar" and "523" in r.observacao
    r = _scan_site(_FetcherPaginas({}), "naoexiste.com.br", "Rede", True, None)
    assert r.status == "fora_do_ar"
    # domínio apontado para a Cloudflare sem site: certificado inválido no https e "error code: 1001" sem https
    erro = requests.exceptions.SSLError("certificate verify failed: Hostname mismatch")
    f = _FetcherPaginas({"https://lojay.com.br/": erro, "https://www.lojay.com.br/": erro,
                         "http://lojay.com.br/": _RespPagina("http://lojay.com.br/", "error code: 1001", 409)})
    r = _scan_site(f, "lojay.com.br", "Rede", True, None)
    assert r.status == "fora_do_ar" and "409" in r.observacao
    # um 409 que não é da Cloudflare continua sendo só um erro 409
    f = _FetcherPaginas({"https://lojaz.com.br/": _RespPagina("https://lojaz.com.br/", "Conflict", 409)})
    assert _scan_site(f, "lojaz.com.br", "Rede", True, None).status == "http_409"


def test_certificado_com_problema_tenta_o_endereco_sem_https():
    from prospector.scraper import _scan_site

    erro = requests.exceptions.SSLError("certificate verify failed: unable to get local issuer certificate")
    pagina = ('<html><head><title>Loja X</title></head><body><a href="/carrinho">carrinho</a> R$ 10,00 R$ 20,00 '
              'R$ 30,00 R$ 40,00 R$ 50,00</body></html>')
    f = _FetcherPaginas({"https://lojax.com.br/": erro, "https://www.lojax.com.br/": erro,
                         "http://lojax.com.br/": _RespPagina("http://lojax.com.br/", pagina)})
    r = _scan_site(f, "lojax.com.br", "Rede", True, None)
    assert r.status == "ok" and "sem https" in r.observacao and r.url_final == "http://lojax.com.br/"
    # sem https também falha: o motivo continua sendo o certificado
    f = _FetcherPaginas({"https://lojax.com.br/": erro, "https://www.lojax.com.br/": erro})
    assert _scan_site(f, "lojax.com.br", "Rede", True, None).status == "erro: SSLError"


def test_servidor_que_nao_aceita_conexao_nao_espera_duas_vezes():
    from prospector import scraper as SC

    pedidos = []

    def falso(url, max_bytes=0):
        pedidos.append(url)
        raise requests.ConnectTimeout("connect timeout")

    f = SC.Fetcher(1)
    f._raw_get = falso
    with pytest.raises(requests.ConnectTimeout):
        f.get_pagina("https://lenta.com.br/")
    with pytest.raises(requests.ConnectTimeout):
        f.get_pagina("https://lenta.com.br/pagamento")
    assert pedidos == ["https://lenta.com.br/robots.txt"]  # só a 1ª espera; a página nem é pedida

    # aceita a conexão, mas não responde nem o robots.txt: também não espera de novo pela página
    def lento(url, max_bytes=0):
        pedidos.append(url)
        raise requests.ReadTimeout("read timeout")

    pedidos.clear()
    f = SC.Fetcher(1)
    f._raw_get = lento
    with pytest.raises(requests.ReadTimeout):
        f.get_pagina("https://lenta.com.br/")
    assert pedidos == ["https://lenta.com.br/robots.txt"]


def test_segunda_tentativa_so_no_que_pode_ter_sido_momentaneo():
    from prospector.scraper import vale_repetir

    def res(status, obs=""):
        return Result(site="https://x.com.br/", status=status, observacao=obs)

    assert vale_repetir(res("fora_do_ar"))  # DNS/conexão recusada: falha na hora, repetir custa pouco
    assert not vale_repetir(res("fora_do_ar", "Cloudflare 523: servidor da loja inacessível"))
    assert not vale_repetir(res("fora_do_ar", "Cloudflare 409: o endereço não está ligado a nenhum site"))
    assert vale_repetir(res("erro: ReadTimeout")) and vale_repetir(res("http_503"))
    assert vale_repetir(res("bloqueado_antibot")) and not vale_repetir(res("bloqueado_antibot"), navegador=True)
    assert not vale_repetir(res("http_404")) and not vale_repetir(res("bloqueado_robots"))
    assert not vale_repetir(res("ok"))


def test_resumo_das_falhas_na_tela():
    from prospector.scraper import resumo_falhas

    rs = [Result(site=f"https://{i}.com.br/", status=st) for i, st in enumerate(
        ["ok", "ok", "http_403", "bloqueado_antibot", "fora_do_ar", "http_523", "erro: ReadTimeout",
         "erro: SSLError", "bloqueado_robots", "erro: ChunkedEncodingError"])]
    linhas = resumo_falhas(rs)
    assert linhas[0].strip() == "Não lidos: 8 de 10 sites"
    assert linhas[1].split()[0] == "2" and "recusaram o robô" in linhas[1]
    assert linhas[2].split()[0] == "1" and "fora do ar" in linhas[2]
    assert any("servidor" in l and l.split()[0] == "1" for l in linhas)  # 523 sem ser do Cloudflare
    assert linhas[-1].split()[0] == "1" and "outros" in linhas[-1]
    assert resumo_falhas(rs[:2]) == []


def test_shop_e_store_so_no_final_do_endereco_nao_contam_como_loja(monkeypatch):
    import gzip

    from prospector import discover

    csv = ("origin,rank\nhttps://www.lojaxyz.com.br,1000\nhttps://premiozone.shop,1000\n"
           "https://minhaloja.shop,5000\nhttps://blogdojoao.com.br,1000\nhttps://kitsupremo.store,10000\n")
    monkeypatch.setattr(discover, "_baixar_crux", lambda pais, mes: gzip.compress(csv.encode()))
    c0, c1, c2 = discover.crux_camadas("br", "202611", None, amplo=True)
    assert c1 == ["lojaxyz.com.br", "minhaloja.shop"]
    assert c2 == ["premiozone.shop", "kitsupremo.store", "blogdojoao.com.br"]  # .shop/.store antes dos demais


def test_fora_do_ar_e_robots_de_varreduras_anteriores_ficam_no_fim(tmp_path):
    import json

    from prospector import discover

    (tmp_path / "v").mkdir()
    (tmp_path / "v" / "varredura.json").write_text(json.dumps([
        {"site": "https://a.com.br/", "status": "fora_do_ar"},
        {"site": "https://b.com.br/", "status": "bloqueado_robots"},
        {"site": "https://c.com.br/", "status": "http_403"},
        {"site": "https://d.com.br/", "status": "fora_do_ar"},
        {"site": "https://d.com.br/", "status": "ok", "gateways": "Rede (confirmado)", "loja_virtual": "sim"},
    ]), encoding="utf-8")
    assert discover.ja_lidos("Rede", tmp_path) == {"a.com.br", "b.com.br"}
    assert discover.ja_lidos(None, tmp_path) == {"a.com.br", "b.com.br"}



# ---------- quatro níveis: confirmado (forma de pagamento ativa) / instalado (script, plugin) / selo (logo ou
# frase) / provável (nome citado) ----------

def _gateways(html: str, alvo: str = "todos") -> Result:
    res = Result(site="https://loja.com.br/")
    analyze_html(html, "https://loja.com.br/", res)
    classify(res, alvo)
    return res


def test_quatro_niveis_de_certeza():
    html = """<head><script src="https://sdk.mercadopago.com/js/v2"></script></head><body>
      <footer><h4>Formas de pagamento</h4><img src="/img/rede.png" alt="Rede">
      <img src="https://images.tcdn.com.br/commerce/assets/store/img/icons/formas_pagamento/pag_peqpagseguro.png">
      </footer><p>Pagamento no cartão de crédito com Getnet.</p></body>"""
    assert _gateways(html).gateways == ("PagSeguro/PagBank (confirmado); Mercado Pago (instalado); Rede (selo); "
                                        "Getnet (provável)")
    assert _gateways(html, "PagSeguro/PagBank").usa_alvo == "sim"  # ícone que a Tray gera das formas ativas
    assert _gateways(html, "Mercado Pago").usa_alvo == "instalado"  # o script carrega, mas não vimos o checkout
    assert _gateways(html, "Rede").usa_alvo == "selo"
    assert _gateways(html, "Getnet").usa_alvo == "provavel"
    # a evidência mais forte vem primeiro, com o endereço que a página carrega
    res = _gateways(html + '<div class="pagamento"><img src="/b/mercadopago.png"></div>', "Mercado Pago")
    assert res.evidencia_alvo.startswith("o site carrega sdk.mercadopago.com/js/v2 @")


def test_citar_o_gateway_nao_confirma():
    # caso real (supermercados): a política de privacidade LISTA gateways, dentro do JSON da página
    politica = ("<script id=\"__NEXT_DATA__\" type=\"application/json\">{\"html\":\"Dados compartilhados com: "
                "PagarMe, MercadoPago, Braspag, Cielo, GetNet, eRede, SafraPay e Fiserv.\"}</script>")
    assert "(confirmado)" not in _gateways(politica).gateways
    # configuração da plataforma com o campo do gateway vazio (caso real: "fingerprintSafrapay":"" em todas as lojas)
    vazio = ('<script>self.__next_f.push([1,"{\\"useClearSale\\":false,\\"fingerprintGetnet\\":\\"\\",'
             '\\"fingerprintSafrapay\\":\\"\\",\\"usaSafrapay\\":null}"])</script>')
    assert _gateways(vazio).gateways == ""
    # lista de domínios permitidos (Content-Security-Policy) não diz qual gateway a loja usa
    csp = '<meta http-equiv="Content-Security-Policy" content="script-src https://*.braspag.com.br https://*.cielo.com.br">'
    assert _gateways(csp).gateways == ""
    # nome no texto, link para o site do gateway e logo hospedado no gateway: não é integração
    html = """<p>Pague com Pagar.me. Dúvidas? acesse cielo.com.br</p><a href="https://www.cielo.com.br/">Cielo</a>
      <img src="https://www.mercadopago.com/org-img/MP3/home/logomp3.gif" alt="Mercado Pago">"""
    assert "(confirmado)" not in _gateways(html).gateways
    # já o link de pagamento, o formulário e o script do gateway são integração
    assert "Mercado Pago (confirmado)" in _gateways(
        '<a href="https://www.mercadopago.com.br/checkout/v1/redirect?pref_id=1-2">Pagar</a>').gateways
    assert "PagSeguro/PagBank (confirmado)" in _gateways(
        '<form action="https://pagseguro.uol.com.br/v2/checkout/payment.html"></form>').gateways
    assert "Pagar.me (instalado)" in _gateways(
        '<script src="https://assets.pagar.me/checkout/1.1.0/checkout.js"></script>').gateways
    # configuração real dentro de JSON: formas de pagamento da loja (Next.js) e botão do PayPal (Shopify)
    nextjs = ('<script>self.__next_f.push([1,"{\\"paymentOptions\\":[{\\"name\\":\\"Pagarme\\",'
              '\\"type\\":\\"PIX\\"}],\\"aviso\\":\\"Pague com Cielo ou Rede\\"}"])</script>')
    assert _gateways(nextjs).gateways == "Pagar.me (confirmado)"
    paypal = ('<shopify-accelerated-checkout recommended="{&quot;name&quot;:&quot;paypal&quot;,&quot;wallet_params&quot;:'
              '{&quot;merchantName&quot;:&quot;Loja da Ana&quot;,&quot;merchantId&quot;:&quot;DKJZ3BLP6AKWU&quot;,'
              '&quot;sdkUrl&quot;:&quot;https://www.paypal.com/sdk/js?components=buttons&quot;}}">'
              '</shopify-accelerated-checkout>')
    assert _gateways(paypal).gateways == "PayPal (confirmado)"


def test_falsos_positivos_reais_nao_contam():
    # Yampi e Dooca pré-conectam no Mercado Pago em TODAS as lojas: aviso ao navegador, nada é carregado
    yampi = '<link rel="dns-prefetch" href="//api.mercadopago.com"><link rel="preconnect" href="https://sdk.mercadopago.com">'
    assert _gateways(yampi).gateways == ""
    # OpenCart: lista de sites que a estatística ignora (20 gateways na mesma lista)
    opencart = ('<script>var ignored_refs = ["mercadopago.com","pagar.me","stone.com.br","appmax.com.br",'
                '"paghiper.com","paypal.com","paypalobjects.com"];</script>')
    assert _gateways(opencart).gateways == ""
    # nome do gateway que sai por acaso dentro de uma imagem/fonte embutida (base64)
    base64 = '<script>var f = "data:font/woff2;base64,' + "Q" * 80 + "+adyen/" + "x" * 80 + '";</script>'
    assert _gateways(base64).gateways == ""
    # link para a página comercial do gateway não é integração
    vitrine = '<a href="https://www.cielo.com.br/e-commerce/">Cielo</a><a href="https://pagamentos.vindi.com.br/">Vindi</a>'
    assert "(confirmado)" not in _gateways(vitrine).gateways and "(instalado)" not in _gateways(vitrine).gateways
    # nem a página de documentação do checkout do gateway
    docs = '<a href="https://www.mercadopago.com.br/developers/pt/docs/checkout-pro/landing">Saiba mais</a>'
    assert "(confirmado)" not in _gateways(docs).gateways
    # já o link de pagamento do PagSeguro (checkout no começo do caminho) confirma
    assert "PagSeguro/PagBank (confirmado)" in _gateways(
        '<a href="https://pagseguro.uol.com.br/checkout/v2/cart.html?action=add&itemCode=AB12">Comprar</a>').gateways
    # o nome da própria loja não é o domínio do gateway (rollingstone.com.br não é stone.com.br)
    assert _gateways('<script src="https://rollingstone.com.br/js/app.js"></script>').gateways == ""
    assert _gateways('<script src="https://3ds-nx-js.stone.com.br/live/v2/3ds2.min.js"></script>'
                     ).gateways == "Stone (instalado)"
    # logo do gateway citado no código é imagem, não sistema
    logo = '<script>var logo = "https://assets.facilzap.app.br/infinitepay-logo.png";</script>'
    assert "(instalado)" not in _gateways(logo).gateways
    # plataforma que traz no código de TODA loja o modelo de pagamento de cada gateway (texto com HTML dentro)
    modelos = ('<script>var t = {"pagamento\\/paypalcard":"<script type=\\"text\\/javascript\\" src=\\"https:\\/\\/'
               'loja.com.br\\/common\\/js\\/payment\\/paypal.js?v=1\\"><\\/script>\\n<div class=\\"mt-2\\">",'
               '"pagamento\\/mercadopago":"<div class=\\"mp\\"><script src=\\"https:\\/\\/www.mercadopago.com\\/v2\\/'
               'security.js\\"><\\/script><\\/div>"};</script>')
    assert _gateways(modelos).gateways == ""
    # frase dentro de JSON dentro de texto (Next.js): continua sendo frase
    faq = ('<script>self.__next_f.push([1,"{\\"faq\\":\\"A loja integra com Asaas, Mercado Pago e Pagar.me\\",'
           '\\"sdk\\":\\"https://sdk.mercadopago.com/js/v2\\"}"])</script>')
    assert _gateways(faq).gateways == "Mercado Pago (instalado)"


def test_codigo_que_so_cita_o_gateway_e_provavel():
    cita = '<script>if (document.referrer.indexOf("mercadopago.com.br") > -1) { voltou = 1; }</script>'
    res = _gateways(cita, "Mercado Pago")
    assert (res.gateways, res.usa_alvo) == ("Mercado Pago (provável)", "provavel")
    assert res.evidencia_alvo.startswith("o código do site cita 'mercadopago.com'")
    # já o código que carrega o script do gateway (s.src = …) é instalação
    carrega = ("<script>(function(){var s=document.createElement('script');"
               "s.src='https://www.mercadopago.com/v2/security.js';document.head.appendChild(s);})();</script>")
    res = _gateways(carrega, "Mercado Pago")
    assert (res.gateways, res.usa_alvo) == ("Mercado Pago (instalado)", "instalado")
    assert res.evidencia_alvo.startswith("o site carrega www.mercadopago.com/v2/security.js @")


def test_configuracao_de_pagamento_da_vtex_confirma():
    vtex = ('<template data-varname="__STATE__"><script>{"$Product:sp-1.items.0.sellers.0.commertialOffer.Installments'
            '.0":{"Value":99.9,"NumberOfInstallments":1,"PaymentSystemName":"Mercado Pago","Name":"Mercado Pago à vista"}'
            '}</script></template>')
    assert _gateways(vtex).gateways == "Mercado Pago (confirmado)"
    # a lista de TUDO o que a plataforma aceita (3 gateways ou mais) não diz qual a loja usa
    todos = '<script>var c = {"payment_methods":["mercadopago","pagseguro","paypal","cielo"]};</script>'
    assert "(confirmado)" not in _gateways(todos).gateways
    # ícones do rodapé (VTEX: "acceptedPaymentMethods") são selo, não configuração (caso lojananai)
    rodape = ('<script>{"acceptedPaymentMethods":{"title":"Formas de pagamento","paymentMethods":[{"alt":"pagseguro",'
              '"icon":{"icon":"pagseguro"}},{"alt":"visa","icon":{"icon":"visa"}}]}}</script>')
    assert "(confirmado)" not in _gateways(rodape).gateways
    # código de tela que escolhe a forma de pagamento não é configuração (caso distribuidoracouto)
    tela = '<button @click="checkout.payment_method = \'paypal\'">PayPal</button>'
    assert "(confirmado)" not in _gateways(tela).gateways


def test_modulo_magento_do_gateway_e_instalado():
    # caso real (vários Magento): o módulo da Pagaleve ligado põe a rota dele na configuração de seções
    html = ('<script type="text/x-magento-init">{"*":{"Magento_Customer/js/section-config":{"sections":'
            '{"stores\\/store\\/switch":["*"],"paypal\\/express\\/placeorder":["cart"],"pagaleve\\/checkout\\/approve"'
            ':["cart"],"paymentservicespaypal\\/smartbuttons\\/placeorder":["cart"]},"clientSideSections":["cart-data"]}}}'
            '</script>')
    res = _gateways(html, "Pagaleve (Pix parcelado)")
    assert (res.gateways, res.usa_alvo) == ("Pagaleve (Pix parcelado) (instalado)", "instalado")
    assert res.evidencia_alvo.startswith("módulo Magento do gateway no site (rota pagaleve/checkout/approve)")
    # os módulos do PayPal que vêm com o Magento (paypal/express/…, e o Adobe Payment Services em
    # paymentservicespaypal/…, achado em 7 lojas sem nenhum outro sinal do PayPal) não dizem nada


def test_plataforma_pelo_host_e_nao_pela_pasta_da_imagem():
    # caso real (tabsperfumes): saiu da Nuvemshop para um site próprio e guardou as fotos em "legado-nuvemshop"
    html = ('<script src="/_next/static/chunks/main-app-9a79.js"></script>'
            '<img src="https://img.tabsperfumes.com.br/legado-nuvemshop/legacy_product_2e79/ed6c.jpg">')
    assert _gateways(html).plataforma == ""
    # caso real (profeelshop, Tray): banner com "magento" no nome do arquivo
    html = '<img src="https://images.tcdn.com.br/img/img_prod/1322217/6aee1d7aa5ac4_portadabannerdtfmagento.jpg">'
    assert _gateways(html).plataforma == "Tray"
    # a imagem no servidor da plataforma continua valendo
    html = '<img src="https://dcdn-us.mitiendanube.com/stores/001/234/products/foto-1-abc.jpg">'
    assert _gateways(html).plataforma == "Nuvemshop"


def test_vitrine_da_nuvemshop_mostra_o_gateway_ativo():
    # caso real (universo3dsolucoes): o app do Asaas está instalado (o script carrega), mas a configuração de
    # pagamento que vem com cada produto da vitrine só tem o Mercado Pago → é ele que cobra
    import html as H
    import json
    metodos = {m: {"show_discount": False} for m in ("redirect", "credit_card", "pix", "boleto")}
    variantes = [{"product_id": 1, "installments_data": json.dumps({"Mercado Pago": {"1": {"without_interests": True},
                                                                                     "2": {"without_interests": False}}}),
                  "popup_discount_visibility": {"personalizado": {"tab_show_discount": False, "methods": []},
                                                "mercado-pago": {"tab_show_discount": False, "methods": metodos}}}]
    script = ("<script>window.scriptLoaderService.addScriptOnEvent('https\\u003A\\/\\/nuvemshop.asaas.com\\/asaas"
              "\\u002Dcheckout\\u002Dtransparente.js\\u003Fstore\\u003D1669235', 'onload');</script>")
    html = script + f'<div class="js-item-product" data-variants="{H.escape(json.dumps(variantes))}"></div>'
    res = _gateways(html, "Asaas")
    assert res.gateways == "Mercado Pago (confirmado); Asaas (provável)"
    assert (res.cartao_credito, res.pix, res.boleto) == ("Mercado Pago", "Mercado Pago", "Mercado Pago")
    assert res.usa_alvo == "provavel" and "não está entre os meios de pagamento da loja" in res.evidencia_alvo
    # página sem produtos: o script só prova que o app está instalado
    res = _gateways(script, "Asaas")
    assert (res.gateways, res.usa_alvo) == ("Asaas (instalado)", "instalado")
    assert res.evidencia_alvo.startswith("o site carrega nuvemshop.asaas.com/asaas-checkout-transparente.js")


def test_shopify_payments_so_quando_ligado():
    desligado = '<script>var c = {"shopifyPaymentsEnabled":false,"supportsSubscriptions":true};</script>'
    ligado = '<script>var c = {"shopifyPaymentsEnabled":true};</script>'
    no_atributo = '<div data-cfg="{&quot;countryCode&quot;:&quot;BR&quot;,&quot;shopifyPaymentsEnabled&quot;:true}"></div>'
    assert "Shopify Payments" not in _gateways(desligado).gateways
    assert _gateways(ligado).gateways == "Shopify Payments (confirmado)"
    assert _gateways(no_atributo).gateways == "Shopify Payments (confirmado)"


def test_alt_longo_que_comeca_pelo_nome_do_logo():
    html = """<div class="formas-pagamento"><img src="/img/pg_mp.png" class="img-pagamento"
      alt="Mercado Pago logo in blue and white featuring two hands shaking in a handshake"></div>"""
    assert _gateways(html).gateways == "Mercado Pago (selo)"
    descricao = '<div class="formas-pagamento"><img src="/i/a.png" alt="Imagem de uma mulher usando capinha rosa"></div>'
    assert _gateways(descricao).gateways == ""


def test_simulador_de_pagamento_da_irroba_confirma():
    # caso real (lojamegaboots, Irroba): uma aba por forma de pagamento ativa no produto
    html = """<div id="simulator_payments_board">
      <a class="accordion-toggle" data-toggle="collapse" data-parent="#simulator_payments_board"
         href="#pagarmehub_pix"><span>Pix</span> (-5%)</a><div id="pagarmehub_pix">Total: R$ 208,91</div>
      <a data-parent="#simulator_payments_board" href="#pagarmehub_card">Cartão de Crédito</a>
      <a data-parent="#simulator_payments_board" href="#pagarmehub_billet">Boleto</a></div>"""
    res = _gateways(html)
    assert res.gateways == "Pagar.me (confirmado)"
    assert (res.pix, res.cartao_credito, res.boleto) == ("Pagar.me", "Pagar.me", "Pagar.me")


def test_banner_oficial_do_gateway_e_selo():
    # caso real (lojaodomdf): banners que o PagSeguro, o Mercado Pago e o Moip dão às lojas
    html = """<div><img alt="Logotipos de meios de pagamento do PagSeguro"
      src="//assets.pagseguro.com.br/ps-integration-assets/banners/pagamento/todos_estatico_550_100.gif">
      <img alt="Mercado Pago - Meios de pagamento" src="https://imgmp.mlstatic.com/org-img/MLB/MP/BANNERS/tipo2.jpg">
      </div>"""
    assert _gateways(html).gateways == "Mercado Pago (selo); PagSeguro/PagBank (selo)"
    # descrição longa de pagamento citando a Rede não vira selo (rede é palavra comum)
    assert _gateways('<img src="/a.png" alt="Pagamento seguro pela rede bancária do seu banco">').gateways == ""


class _Resposta:
    def __init__(self, html: str):
        self.status_code, self.content, self.headers = 200, html.encode(), {"content-type": "text/html; charset=utf-8"}


class _Leitor:
    def __init__(self, html: str):
        self.html, self.urls = html, []

    def get(self, url, max_bytes=None):
        self.urls.append(url)
        return _Resposta(self.html)


def test_tabela_formas_de_pagamento_da_tray_confirma(monkeypatch):
    from prospector import scraper
    monkeypatch.setattr(scraper, "DELAY_SAME_SITE", 0)
    # caso real (capas25atacado): o tema novo usa data-tab-url; o rodapé só tem os selos Cielo e Mercado Pago
    produto = """<span data-tab-container-id="#formasPagto"
      data-tab-url="/mvc/store/product/payment_options?loja=p6nk0thk&IdProd=8226&IdVariacao=%s">Formas</span>"""
    tabela = """<ul><li id="li_1"><a>Boleto - Vindi</a><img src="/img/pag_boletotraycheckout.png" alt="Boleto - Vindi">
      <span class="item-parcela">à vista</span></li>
      <li id="li_2"><a>Pix - Vindi</a><img src="/img/pag_peqpix.png" alt="Pix - Vindi"></li></ul>"""
    rodape = """<footer><h4>Formas de pagamento</h4><img src="/settings/pg_cielo.png" alt="Cielo" class="img-pagamento">
      <img src="/settings/pg_mp.png" class="img-pagamento" alt="Mercado Pago logo in blue and white"></footer>"""
    res = Result(site="https://www.capas25atacado.com.br/")
    analyze_html(rodape, "https://www.capas25atacado.com.br/", res)
    leitor = _Leitor(tabela)
    scraper._tray_formas(leitor, produto, "https://www.capas25atacado.com.br/capinhas/capinha-8226", res)
    scraper._tray_formas(leitor, produto, "https://www.capas25atacado.com.br/outra-8227", res)  # lê uma vez só
    assert leitor.urls == ["https://www.capas25atacado.com.br/mvc/store/product/payment_options"
                           "?loja=p6nk0thk&IdProd=8226&IdVariacao="]
    classify(res, "todos")
    assert res.gateways == "Vindi/Yapay (confirmado); Cielo (selo); Mercado Pago (selo)"
    assert res.pix == "Vindi/Yapay" and res.boleto == "Vindi/Yapay"
    classify(res, "Cielo")
    assert res.usa_alvo == "selo"


def test_planilha_leitura_antiga_com_selo_vira_selo(tmp_path):
    from prospector import compilar
    linhas = [
        # leitura antiga: "confirmado" só pelo selo
        {"site": "https://a.com.br/", "status": "ok", "alvo": "Cielo", "usa_alvo": "sim",
         "gateways": "Cielo (confirmado); Mercado Pago (provável)",
         "evidencia_alvo": "selo/imagem 'pg_cielo.png img-pagamento' @ https://a.com.br/formas-de-pagamento"},
        # leitura antiga: "confirmado" só porque o site carrega o script do gateway → hoje é "instalado"
        {"site": "https://b.com.br/", "status": "ok", "alvo": "Cielo", "usa_alvo": "sim",
         "gateways": "Cielo (confirmado)",
         "evidencia_alvo": "cielo.com.br @ https://b.com.br/ | selo/imagem 'cielo.png' @ https://b.com.br/"},
        # forma de pagamento ativa (lista da plataforma): continua confirmado
        {"site": "https://c.com.br/", "status": "ok", "alvo": "Cielo", "usa_alvo": "sim",
         "gateways": "Cielo (confirmado)",
         "evidencia_alvo": "forma de pagamento ativa no checkout (cielo_credit) | cielo.com.br @ https://c.com.br/"},
    ]
    arq = tmp_path / "v.json"
    arq.write_text(compilar.json.dumps(linhas), encoding="utf-8")
    a, b, c = sorted(compilar.load([str(arq)]), key=lambda r: r["site"])
    assert (a["usa_alvo"], a["gateways"]) == ("selo", "Cielo (selo); Mercado Pago (provável)")
    assert (b["usa_alvo"], b["gateways"]) == ("instalado", "Cielo (instalado)")
    assert (c["usa_alvo"], c["gateways"]) == ("sim", "Cielo (confirmado)")
    from prospector import discover
    assert discover._usa(None)({"gateways": "Cielo (selo)"}) and not discover._usa(None)({"gateways": "Cielo (provável)"})
    assert discover._usa("Cielo")({"alvo": "Cielo", "usa_alvo": "selo"})


# ---------- parede de login (modo navegador --logar) ----------

def test_tela_de_login_detecta_parede():
    senha = '<form><input type="text" name="email"><input type="password" name="senha"></form>'
    # campo de senha + endereço de login
    assert S.tela_de_login(senha, "https://loja.com.br/customer/account/login")
    assert S.tela_de_login(senha, "https://loja.com.br/minha-conta")
    # campo de senha + palavras de login (endereço qualquer)
    assert S.tela_de_login('<h1>Acesse sua conta</h1>' + senha, "https://loja.com.br/x")
    assert S.tela_de_login('<p>Faça login para continuar</p>' + senha, "https://loja.com.br/checkout")


def test_tela_de_login_nao_confunde_loja_normal():
    # link "Entrar" no cabeçalho, sem campo de senha na página: não é parede de login
    assert not S.tela_de_login('<a href="/login">Entrar</a><h1>Ofertas</h1>', "https://loja.com.br/")
    # endereço de login mas sem campo de senha (ex.: página ainda carregando) também não
    assert not S.tela_de_login("<h1>Bem-vindo</h1>", "https://loja.com.br/login")
    # campo de senha solto, sem contexto de login (nem endereço, nem palavras)
    assert not S.tela_de_login('<input type="password">', "https://loja.com.br/produto/x")


def test_sites_para_login_pega_so_as_de_selo(tmp_path):
    from prospector import navegador as NV
    linhas = [
        {"site": "https://confirmada.com.br/", "status": "ok", "gateways": "Cielo (confirmado); PayPal (selo)"},
        {"site": "https://soselo.com.br/", "status": "ok", "gateways": "Cielo (selo); Mercado Pago (selo)"},
        {"site": "https://provavel.com.br/", "status": "ok", "gateways": "Rede (provável)"},
        {"site": "https://bloqueada.com.br/", "status": "bloqueado_antibot", "gateways": "Cielo (selo)"},
        {"site": "https://semgateway.com.br/", "status": "ok", "gateways": ""},
    ]
    arq = tmp_path / "v.json"
    arq.write_text(__import__("json").dumps(linhas), encoding="utf-8")
    assert NV.sites_para_login(str(arq)) == ["https://soselo.com.br/"]


def test_login_nao_reabre_loja_ja_lida_logada(tmp_path):
    from prospector import navegador as NV
    linhas = [
        {"site": "https://antiga.com.br/", "status": "ok", "gateways": "Cielo (selo)",
         "observacao": "lido em 15/12/2026 (varredura anterior)"},
        {"site": "https://logada.com.br/", "status": "ok", "gateways": "Cielo (selo)",
         "observacao": "lido pelo navegador depois do seu login; lido em 15/12/2026 (varredura anterior)"},
        {"site": "https://nova.com.br/", "status": "ok", "gateways": "Cielo (selo)"},
    ]
    arq = tmp_path / "v.json"
    arq.write_text(__import__("json").dumps(linhas), encoding="utf-8")
    # a lida agora vem antes; a que já foi lida depois do login (e continua com selo) não abre de novo
    assert NV.sites_para_login(str(arq)) == ["https://nova.com.br/", "https://antiga.com.br/"]
    assert len(NV.sites_para_login(str(arq), pular_logadas=False)) == 3


# ---------- progresso na tela não pode passar da largura da janela ----------
# (senão a linha quebra em duas, rola sem parar e esconde os sites — regressão do print)

def _captura(func, *args, **kwargs):
    import io
    buf = io.StringIO()
    old = sys.stderr
    sys.stderr = buf
    try:
        func(*args, **kwargs)
    finally:
        sys.stderr = old
    return buf.getvalue()


def _res(usa, vende):
    r = Result(site="loja-exemplo.com.br")
    r.usa_alvo, r.vende_produto, r.gateways = usa, vende, "Cielo (confirmado)"
    return r


def _monta_tela(monkeypatch, cols):
    import os
    import shutil
    from types import SimpleNamespace
    monkeypatch.setattr(shutil, "get_terminal_size", lambda *a: os.terminal_size((cols, 24)))
    return Tela(SimpleNamespace(alvo="Cielo"), None, Produto("filamento PLA 1,75mm 1kg transparente"))


def _linhas_do_console(saida):
    # o que fica em cada linha do console é cada trecho entre \r/\n
    return saida.replace("\r", "\n").split("\n")


def test_contador_nunca_passa_da_janela(monkeypatch):
    # janela bem estreita + nome de produto comprido (o pior caso da regressão):
    # a linha de progresso NÃO pode passar da largura, senão quebra e esconde os sites
    tela = _monta_tela(monkeypatch, 50)
    for r in [_res("sim", "sim")] * 40 + [_res("selo", "provavel")] * 20:
        tela.conta(r)
    out = _captura(tela.contador, "Verificados", 1234, 10000)
    for trecho in _linhas_do_console(out):
        assert len(trecho) < 50, f"progresso passou da janela: {len(trecho)} cols -> {trecho!r}"
    # os sites (linha com \n) continuam aparecendo, mesmo compridos
    out2 = _captura(tela.linha, _res("sim", "sim"))
    assert ">>" in out2 and "CIELO CONFIRMADA" in out2


def test_contador_mostra_os_totais_em_janela_normal(monkeypatch):
    tela = _monta_tela(monkeypatch, 120)
    for r in [_res("sim", "sim")] * 40 + [_res("selo", "sim")] * 20 + [_res("provavel", "sim")] * 10:
        tela.conta(r)
    out = _captura(tela.contador, "Verificados", 1234, 10000)
    assert "conf.: 40" in out and "selo: 20" in out and "prov.: 10" in out
    for trecho in _linhas_do_console(out):
        assert len(trecho) < 120


def _console_de_teste():
    import io
    from prospector.scraper import _Console
    estado = {"rolada": False, "titulos": []}

    def titulo(texto=None):
        if texto is None:
            return "Prospeccao de lojas"
        estado["titulos"].append(texto)
        return texto

    saida = io.StringIO()
    return _Console(rolada=lambda: estado["rolada"], titulo=titulo, saida=saida), estado, saida


def test_rolar_para_cima_nao_puxa_a_janela_e_a_varredura_continua():
    # no console do Windows, cada escrita leva a janela de volta ao fim: enquanto você olha lá em cima, as
    # linhas esperam e a contagem vai para a barra de título; ao voltar ao fim, elas aparecem na ordem
    con, estado, saida = _console_de_teste()
    con.linha("  >> CIELO CONFIRMADA: https://a.com.br/")
    estado["rolada"] = True
    con.linha("  >> CIELO só selo: https://b.com.br/")
    con.progresso("  Verificados 10/100  |  Cielo conf.: 1", forcar=True)
    con.linha("  >> CIELO CONFIRMADA: https://c.com.br/")
    escrito = saida.getvalue()
    assert "a.com.br" in escrito and "b.com.br" not in escrito and "Verificados" not in escrito
    assert estado["titulos"][-1] == "Verificados 10/100 | Cielo conf.: 1  —  Prospeccao de lojas"
    estado["rolada"] = False  # voltou ao fim da janela
    con.progresso("  Verificados 11/100  |  Cielo conf.: 2", forcar=True)
    escrito = saida.getvalue()
    assert escrito.index("b.com.br") < escrito.index("c.com.br") < escrito.index("Verificados 11/100")
    con.fim()
    assert estado["titulos"][-1] == "Prospeccao de lojas"
    assert saida.getvalue().endswith("\n")  # a última contagem fica fixa na tela


def test_titulo_de_uma_varredura_interrompida_nao_se_acumula():
    import io
    from prospector.scraper import _Console
    titulos = []
    con = _Console(rolada=lambda: False, saida=io.StringIO(),
                   titulo=lambda t=None: "Verificados 5/9 | x  —  Prospeccao de lojas" if t is None else titulos.append(t))
    con.progresso("  Verificados 1/2", forcar=True)
    assert titulos == ["Verificados 1/2  —  Prospeccao de lojas"]


def test_linha_de_progresso_no_maximo_4_vezes_por_segundo():
    con, _, saida = _console_de_teste()
    for i in range(1, 1001):
        con.progresso(f"  Verificados {i}/1000", forcar=i == 1000)
    escrito = saida.getvalue()
    assert escrito.count("Verificados") <= 3 and "Verificados 1000/1000" in escrito


def test_linhas_guardadas_tem_limite(monkeypatch):
    from prospector.scraper import _Console
    monkeypatch.setattr(_Console, "MAX_PENDENTES", 3)
    con, estado, saida = _console_de_teste()
    estado["rolada"] = True
    for i in range(5):
        con.linha(f"site{i}")
    estado["rolada"] = False
    con.despejar()
    escrito = saida.getvalue()
    assert "e mais 2 linhas" in escrito and "site0" not in escrito and escrito.index("site2") < escrito.index("site4")


def test_contagem_da_tela_troca_o_resultado_da_2a_tentativa():
    from types import SimpleNamespace
    con, _, saida = _console_de_teste()
    tela = Tela(SimpleNamespace(alvo="Cielo"), None, None, console=con)
    falhou, achou = Result(site="https://x.com.br/"), Result(site="https://x.com.br/")
    achou.usa_alvo, achou.gateways = "sim", "Cielo (confirmado)"
    tela.conta(falhou)
    tela.conta(falhou, -1)  # a 2ª tentativa troca o resultado de antes
    tela.conta(achou)
    tela.contador("2ª tentativa", 1, 1)
    assert "Cielo conf.: 1  inst.: 0  selo: 0  prov.: 0" in saida.getvalue()


def test_tela_separa_as_lojas_novas_e_avisa_quando_a_lista_fica_parada(monkeypatch):
    import time
    from types import SimpleNamespace
    from prospector import scraper
    monkeypatch.setattr(scraper, "_largura_tela", lambda: 200)
    con, _, saida = _console_de_teste()
    tela = Tela(SimpleNamespace(alvo="Getnet"), None, Produto("perfume"), console=con)

    def loja(site, usa="nao", vende="", reaproveitado=False, loja_virtual="sim"):
        r = Result(site=f"https://{site}/", status="ok", loja_virtual=loja_virtual, usa_alvo=usa, vende_produto=vende)
        if usa != "nao":
            r.gateways = "Getnet (confirmado)"
        r._reaproveitado = reaproveitado
        if reaproveitado:
            r._lido_em = "2026-12-28"
        return r

    def le(*lidos):
        for r in lidos:
            tela.conta(r)
            tela.linha(r)
            tela.contador("Verificados", 1, 10)

    # de varreduras anteriores: as do produto uma por linha, as outras com Getnet numa linha só
    antigas = [loja("antiga.com.br", "sim", "sim", reaproveitado=True),
               loja("antiga-sem.com.br", "sim", "nao", reaproveitado=True)]
    for r in antigas:
        tela.conta(r)
    tela.anteriores(antigas)
    tela.contador("Verificados", 0, 10)
    escrito = saida.getvalue()
    assert ">> GETNET CONFIRMADA: https://antiga.com.br/  — vende perfume  [lido em 28/12/2026]" in escrito
    assert "antiga-sem" not in escrito
    assert ('… e mais 1 com Getnet de varreduras anteriores, sem perfume: estão na planilha (aba "Getnet")'
            in escrito)
    assert "com perfume e Getnet: 1 (0 novas)" in escrito
    # lidos agora: a loja com Getnet sem perfume também entra na lista, sem o >> na frente
    le(loja("blog.com.br", loja_virtual="nao"), loja("semgetnet.com.br"), loja("getnet.com.br", "sim", "nao"))
    assert "\r     GETNET CONFIRMADA: https://getnet.com.br/  — sem perfume" in saida.getvalue()  # alinhada com as >>
    assert tela._lido == [0, 0, 0]  # a lista andou: a meia hora conta de novo
    le(loja("blog2.com.br", loja_virtual="nao"), loja("semgetnet2.com.br"))
    assert "sem loja nova" not in saida.getvalue()  # ainda não deu meia hora
    tela._desde = time.monotonic() - 31 * 60
    tela.contador("Verificados", 6, 10)
    assert "31 min sem loja nova para a lista: 2 sites lidos, 1 loja (nenhuma com Getnet)" in saida.getvalue()
    tela.contador("Verificados", 6, 10)
    assert saida.getvalue().count("sem loja nova") == 1  # a conta recomeça depois da linha
    le(loja("nova.com.br", "sim", "sim"))
    assert ">> GETNET CONFIRMADA: https://nova.com.br/  — vende perfume" in saida.getvalue()
    assert "com perfume e Getnet: 2 (1 nova)" in saida.getvalue()

    # sem varredura anterior, só o número
    con, _, saida = _console_de_teste()
    so_agora = Tela(SimpleNamespace(alvo="todos"), None, Produto("perfume"), console=con)
    so_agora.conta(loja("nova.com.br", "sim", "sim"))
    so_agora.contador("Verificados", 1, 1)
    assert saida.getvalue().rstrip().endswith("com perfume: 1")
    # gateway sem produto: "novas" à parte; a linha de meia hora diz que nenhuma usa o gateway
    con, _, saida = _console_de_teste()
    sem_produto = Tela(SimpleNamespace(alvo="Getnet"), None, None, console=con)
    for r in (antigas[0], loja("nova.com.br", "sim", "sim")):
        sem_produto.conta(r)
    sem_produto._lido = [5, 2, 0]
    sem_produto._desde -= 31 * 60
    sem_produto.contador("Verificados", 2, 9)
    assert "Getnet conf.: 2  inst.: 0  selo: 0  prov.: 0  |  novas: 1" in saida.getvalue()
    assert "5 sites lidos, 2 lojas (nenhuma com Getnet)" in saida.getvalue()
    # janela estreita: a linha perde os espaços duplos antes de ser cortada (o fim é o que mais interessa)
    monkeypatch.setattr(scraper, "_largura_tela", lambda: 110)
    con, _, saida = _console_de_teste()
    tela.console = con
    tela.contador("Verificados", 93060, 261266)
    assert saida.getvalue().strip() == ("Verificados 93060/261266 | Getnet conf.: 4 inst.: 0 selo: 0 prov.: 0 | "
                                        "com perfume e Getnet: 2 (1 nova)")


# ---------- fechar a janela (X) / Ctrl+C: salva tudo e abre a planilha final ----------

@pytest.fixture
def af(monkeypatch, tmp_path):
    """ao_fechar zerado a cada teste, com o registro numa pasta temporária e o 'abrir' só anotando."""
    import threading
    from prospector import ao_fechar as AF

    monkeypatch.setattr(AF, "_salvadores", {})
    monkeypatch.setattr(AF, "_planilha", None)
    monkeypatch.setattr(AF, "_concluido", False)
    monkeypatch.setattr(AF, "_estado", None)
    monkeypatch.setattr(AF, "_pronto", threading.Event())
    monkeypatch.setattr(AF, "_pid", __import__("os").getpid())
    monkeypatch.setattr(AF, "REGISTRO", tmp_path / "ultimo_fechamento.txt")
    monkeypatch.setattr(AF.time, "sleep", lambda s: None)
    abertos: list = []
    monkeypatch.setattr(AF, "abrir", lambda arquivo: abertos.append(Path(arquivo)))
    monkeypatch.setattr(AF, "abertos", abertos, raising=False)  # o que foi "aberto" (para conferir)
    return AF


def _varredura_json(caminho, sites):
    from prospector.scraper import write_outputs
    rs = []
    for s in sites:
        r = Result(site=s, status="ok", alvo="todos", gateways="Cielo (selo)", loja_virtual="sim")
        rs.append(r)
    write_outputs(rs, str(caminho), ("json",))
    return Path(str(caminho) + ".json")


def test_ctrl_c_salva_monta_e_abre_a_planilha(af, tmp_path):
    from prospector.scraper import write_outputs
    lidos = [Result(site=f"https://loja{i}.com.br/", status="ok", alvo="todos", gateways="Cielo (selo)",
                    loja_virtual="sim") for i in range(3)]
    bruto = tmp_path / "varredura"
    af.guardar("varredura", lambda: write_outputs(lidos, str(bruto), ("json",)))  # só na memória até aqui
    planilha = tmp_path / "planilha.xlsx"
    af.planilha([str(bruto) + ".json", "-o", str(planilha), "--alvo", "todos"])
    avisos = []
    assert af.terminar_aqui(avisos.append)
    assert Path(str(bruto) + ".json").exists()  # salvou o que estava na memória
    assert af.abertos == [planilha] and planilha.exists()  # montou e abriu
    assert any("PRONTO" in a for a in avisos)
    assert not af.pendente()  # concluído: fechar depois disso não faz nada


def test_ctrl_c_nas_perguntas_so_cancela(af):
    assert af.terminar_aqui(lambda m: None) is False  # nada registrado ainda: só "Cancelado"
    assert af.abertos == []


def test_x_da_janela_salva_e_deixa_a_planilha_com_processo_a_parte(af, tmp_path, monkeypatch):
    j = _varredura_json(tmp_path / "varredura", ["https://a.com.br/"])
    login = tmp_path / "login_confirmado.json"  # o login ainda não salvou nada: fica de fora
    salvou, disparou = [], []
    af.guardar("varredura", lambda: salvou.append(1))
    af.planilha([str(j), str(login), "-o", str(tmp_path / "p.xlsx"), "--alvo", "todos"])
    monkeypatch.setattr(af, "_processo_a_parte", lambda args: disparou.append(args) or True)
    af.ao_fechar_janela()
    assert salvou == [1]
    assert disparou == [[str(j), "-o", str(tmp_path / "p.xlsx"), "--alvo", "todos"]]
    assert af.fechando()
    af.esperar(0.1)  # não trava: o salvamento já terminou
    assert "Salvo" in af.REGISTRO.read_text(encoding="utf-8")
    af.ao_fechar_janela()  # o Windows pode avisar duas vezes: a segunda não faz nada
    assert len(disparou) == 1


def test_x_depois_da_planilha_aberta_nao_faz_nada(af, tmp_path, monkeypatch):
    j = _varredura_json(tmp_path / "varredura", ["https://a.com.br/"])
    af.planilha([str(j), "-o", str(tmp_path / "p.xlsx")])
    af.concluido()
    disparou = []
    monkeypatch.setattr(af, "_processo_a_parte", lambda args: disparou.append(args) or True)
    af.ao_fechar_janela()
    assert disparou == []


def test_x_antes_de_ler_algum_site_nao_abre_planilha_vazia(af, tmp_path, monkeypatch):
    vazio = tmp_path / "varredura.json"
    vazio.write_text("[]", encoding="utf-8")
    af.planilha([str(vazio), "-o", str(tmp_path / "p.xlsx")])
    disparou = []
    monkeypatch.setattr(af, "_processo_a_parte", lambda args: disparou.append(args) or True)
    af.ao_fechar_janela()
    assert disparou == []
    assert "Nada verificado" in af.REGISTRO.read_text(encoding="utf-8")


def test_processo_a_parte_monta_e_abre(af, tmp_path):
    j = _varredura_json(tmp_path / "varredura", ["https://a.com.br/", "https://b.com.br/"])
    planilha = tmp_path / "final.xlsx"
    assert af._finalizar_a_parte([str(j), "-o", str(planilha), "--alvo", "todos"]) == 0
    assert planilha.exists() and af.abertos == [planilha]


def test_tratador_do_windows_x_salva_e_ctrl_c_segue_para_o_python(af, monkeypatch):
    import ctypes

    registrado, salvou = {}, []

    class Kernel32:
        def SetConsoleCtrlHandler(self, f, ligar):
            registrado["f"] = f
            return 1

    monkeypatch.setattr(ctypes, "WINFUNCTYPE", ctypes.CFUNCTYPE, raising=False)  # stdcall só existe no Windows
    monkeypatch.setattr(ctypes, "windll", type("W", (), {"kernel32": Kernel32()})(), raising=False)
    monkeypatch.setattr(af, "ao_fechar_janela", lambda: salvou.append(1))
    monkeypatch.setattr(af.sys, "platform", "win32")
    af.instalar()
    f = registrado["f"]
    assert not f(0) and not f(1) and salvou == []  # Ctrl+C / Ctrl+Break: o Python trata (KeyboardInterrupt)
    assert f(2) and salvou == [1]  # X da janela: salva antes de o Windows fechar o programa


def test_grava_json_nao_deixa_arquivo_pela_metade(tmp_path):
    from prospector.scraper import grava_json
    import json

    arq = tmp_path / "varredura.json"
    grava_json(arq, [{"site": "a"}])
    sobra = tmp_path / "varredura.json.999.123.tmp"  # gravação cortada no meio (janela fechou)
    sobra.write_text('[{"site": "b"', encoding="utf-8")
    grava_json(arq, [{"site": "a"}, {"site": "c"}])
    assert json.loads(arq.read_text(encoding="utf-8")) == [{"site": "a"}, {"site": "c"}]
    assert not sobra.exists() and sorted(p.name for p in tmp_path.iterdir()) == ["varredura.json"]


def test_planilha_aberta_no_excel_salva_como_novo(tmp_path, monkeypatch):
    import os
    from openpyxl import Workbook
    from prospector import compilar

    real = os.replace

    def excel_travou(src, dst):  # o Excel trava o arquivo aberto: não dá para trocar por cima
        if Path(dst).name == "p.xlsx":
            raise PermissionError("aberto no Excel")
        return real(src, dst)

    monkeypatch.setattr(compilar.os, "replace", excel_travou)
    monkeypatch.setattr(compilar.time, "sleep", lambda s: None)
    wb = Workbook()
    assert compilar.salvar_planilha(wb, tmp_path / "p.xlsx").name == "p_novo.xlsx"
    assert not list(tmp_path.glob("*.salvando"))


# ---------- sites já classificados em varreduras anteriores: entram na lista sem ler de novo ----------

def _linha_nova(**kw) -> dict:
    """Linha do .json de uma leitura desta versão, com o que fica guardado para reaproveitar."""
    from prospector import nichos as N
    linha = {"site": "https://loja.com.br/", "status": "ok", "loja_virtual": "sim", "alvo": "Cielo", "usa_alvo": "sim",
             "evidencia_alvo": "forma de pagamento ativa no checkout (Cielo) @ https://loja.com.br/",
             "gateways": "Cielo (confirmado); Pagar.me (selo)", "titulo": "Loja de roupas femininas",
             "paginas_lidas": 4, "pix": "Pagar.me", "cartao_credito": "Cielo", "emails": "contato@loja.com.br",
             "lido_em": "2026-12-15", "leitura": "completa", "nichos": {"moda": "roupa"}, "nichos_v": N.VERSAO,
             "evidencias": {"Cielo": "forma de pagamento ativa no checkout (Cielo) @ https://loja.com.br/",
                            "Pagar.me": "selo/imagem 'pagarme.png' @ https://loja.com.br/"}}
    linha.update(kw)
    return linha


def test_leitura_guarda_o_necessario_para_reaproveitar():
    from prospector.scraper import _scan_site, linha_json

    res = Result(site="https://loja.com.br/", status="ok", _lido_em="2026-12-15", _leitura="completa")
    res._gw = {"Cielo": [("media", "selo/imagem 'cielo' @ x"), ("ativo", "forma de pagamento ativa (Cielo) @ x")],
               "Pagar.me": [("media", "selo/imagem 'pagarme' @ x")]}
    classify(res, "Cielo")
    linha = linha_json(res)
    # a evidência de cada gateway (a mais forte primeiro), não só a do gateway procurado
    assert linha["evidencias"] == {"Cielo": "forma de pagamento ativa (Cielo) @ x | selo/imagem 'cielo' @ x",
                                   "Pagar.me": "selo/imagem 'pagarme' @ x"}
    assert linha["evidencia_alvo"] == linha["evidencias"]["Cielo"]
    assert linha["lido_em"] == "2026-12-15" and linha["leitura"] == "completa"
    assert "nichos" not in linha and "produtos_conferidos" not in linha  # vazio não ocupa espaço no arquivo
    # uma loja de pet lida numa varredura de suplementos: só a página inicial, e guarda que ela é de pet
    pagina = ('<html><head><title>Pet Feliz - ração para cachorro e gato</title></head><body>'
              '<a href="/carrinho">carrinho</a> R$ 10,00 R$ 20,00 R$ 30,00 R$ 40,00 R$ 50,00</body></html>')
    f = _FetcherPaginas({"https://petfeliz.com.br/": _RespPagina("https://petfeliz.com.br/", pagina)})
    r = _scan_site(f, "petfeliz.com.br", "Cielo", True, NichoMatcher.from_arg("suplementos"))
    assert r.status == "ok" and r.nicho == "" and r._leitura == "inicial" and len(r._lido_em) == 10
    assert "pet" in r._nichos and "suplementos" not in r._nichos


def test_reaproveita_a_leitura_procurando_outro_gateway():
    from prospector.scraper import reaproveitar

    r = reaproveitar(_linha_nova(), "Pagar.me")
    assert r.usa_alvo == "selo" and r.evidencia_alvo == "selo/imagem 'pagarme.png' @ https://loja.com.br/"
    assert r.alvo == "Pagar.me" and r._reaproveitado and r._lido_em == "2026-12-15"
    assert r.pix == "Pagar.me" and r.emails == "contato@loja.com.br" and r.paginas_lidas == 4
    assert r.observacao == "lido em 15/12/2026 (varredura anterior)"
    assert reaproveitar(_linha_nova(), "Rede").usa_alvo == "nao"
    assert reaproveitar(_linha_nova(), "todos").gateways == "Cielo (confirmado); Pagar.me (selo)"
    # reaproveitado de novo numa terceira varredura: a nota não se repete e a data continua a da leitura
    de_novo = reaproveitar(_linha_nova(observacao=r.observacao), "Cielo")
    assert de_novo.observacao == "lido em 15/12/2026 (varredura anterior)" and de_novo.usa_alvo == "sim"
    # fora do ar e "não permite robôs" valem como estão
    assert reaproveitar({"site": "https://x.com.br/", "status": "fora_do_ar", "lido_em": "2026-12-15"},
                        "Cielo").status == "fora_do_ar"


def test_le_de_novo_quando_a_leitura_anterior_nao_basta():
    from prospector.scraper import reaproveitar

    assert reaproveitar(_linha_nova(status="erro: ReadTimeout"), "Cielo") is None  # falhou: não classificou
    assert reaproveitar(_linha_nova(status="bloqueado_antibot"), "Cielo") is None
    # só a página inicial (fora do nicho daquela varredura): sem nicho agora, toda loja é lida por inteiro
    inicial = _linha_nova(leitura="inicial", paginas_lidas=1)
    assert reaproveitar(inicial, "Cielo") is None
    # ...mas numa varredura de um nicho em que ela também não entra, a leitura seria a mesma: vale
    r = reaproveitar(inicial, "Cielo", NichoMatcher.from_arg("pet"))
    assert r is not None and r.nicho == ""
    assert reaproveitar(inicial, "Cielo", NichoMatcher.from_arg("moda")) is None  # é de moda: leria tudo
    # leitura completa: o nicho vem do que ficou guardado
    assert reaproveitar(_linha_nova(), "Cielo", NichoMatcher.from_arg("moda")).nicho == "roupa"
    assert reaproveitar(_linha_nova(), "Cielo", NichoMatcher.from_arg("pet")).nicho == ""
    # nicho com as suas palavras: o que o título diz basta; se não diz, a loja com o gateway confere o nicho
    # na página inicial (sem ler a loja inteira de novo)
    assert reaproveitar(_linha_nova(), "Cielo", NichoMatcher.from_arg("vestido,roupa")).nicho == "roupa"
    assert reaproveitar(_linha_nova(), "Cielo", NichoMatcher.from_arg("whey,creatina"))._conferir == ("nicho",)
    sem_rede = reaproveitar(_linha_nova(), "Rede", NichoMatcher.from_arg("whey,creatina"))
    assert sem_rede.nicho == "" and sem_rede._conferir == ()  # sem Rede: não entra na planilha, não precisa
    # nichos mudaram depois da leitura: o que ficou guardado não vale mais (confere na página inicial)
    assert reaproveitar(_linha_nova(nichos_v="antiga"), "Cielo", NichoMatcher.from_arg("pet"))._conferir == ("nicho",)
    # busca por produto: quem tem o gateway confere o produto (só a página inicial e a busca da loja)
    monitor = Produto("monitor")
    r = reaproveitar(_linha_nova(), "Cielo", None, monitor, "alvo")
    assert r._conferir == ("produto",) and r.vende_produto == "" and r.gateways == "Cielo (confirmado); Pagar.me (selo)"
    r = reaproveitar(_linha_nova(), "Rede", None, monitor, "alvo")
    assert r is not None and r.vende_produto == "" and r._conferir == ()  # sem Rede: o produto não importa
    assert reaproveitar(_linha_nova(), "todos", None, monitor, "todos")._conferir == ("produto",)  # todas conferem
    # leitura parcial: lê de novo por inteiro (conferir o produto não basta)
    assert reaproveitar(inicial, "Cielo", None, monitor, "alvo") is None
    ja_conferido = _linha_nova(produto_busca="monitor", vende_produto="sim", produtos_achados="Monitor 24")
    r = reaproveitar(ja_conferido, "Cielo", None, monitor, "alvo")
    assert r.vende_produto == "sim" and r.produtos_achados == "Monitor 24" and r._conferir == ()
    assert reaproveitar(ja_conferido, "Cielo", None, Produto("cadeira gamer"), "alvo")._conferir == ("produto",)
    # sem a busca por produto, o produto de uma busca antiga não aparece
    assert reaproveitar(ja_conferido, "Cielo").vende_produto == ""
    # resposta mal gravada no arquivo: ignorada (a loja confere o produto de novo)
    from prospector import discover
    assert discover.produtos_conferidos({"produtos_conferidos": {"a": [], "b": "sim", "c": ["talvez"], "d": ["sim"]}}) \
        == {"d": ["sim", "", ""]}
    # os produtos conferidos em varreduras diferentes ficam todos guardados (com a data)
    varios = _linha_nova(produtos_conferidos={"monitor": ["sim", "Monitor 24", "2026-12-15"],
                                              "whey": ["nao", "a busca da loja não achou", "2026-12-20"]})
    r = reaproveitar(varios, "Cielo", None, Produto("whey"), "alvo")
    assert r.vende_produto == "nao" and r._conferir == ()
    assert r.observacao == "lido em 15/12/2026 (varredura anterior); produto conferido em 20/12/2026"


def test_leitura_de_versao_antiga():
    import json
    import os
    import time

    from prospector import discover
    from prospector.scraper import reaproveitar

    # varredura de todas as lojas procurando Cielo, gravada pela versão anterior (sem os dados novos)
    pasta = tmp = Path(__import__("tempfile").mkdtemp())
    (pasta / "todas_lojas_cielo_20261201").mkdir()
    (pasta / "todas_lojas_cielo_20261201" / "varredura.json").write_text(json.dumps([
        {"site": "https://a.com.br/", "status": "ok", "loja_virtual": "sim", "alvo": "Cielo", "usa_alvo": "sim",
         "evidencia_alvo": "selo/imagem 'cielo.png' @ https://a.com.br/", "gateways": "Cielo (confirmado)",
         "paginas_lidas": 1},
        {"site": "https://b.com.br/", "status": "ok", "loja_virtual": "sim", "alvo": "Cielo", "usa_alvo": "nao",
         "gateways": "Pagar.me (confirmado)", "paginas_lidas": 3},
        {"site": "https://c.com.br/", "status": "ok", "loja_virtual": "sim", "alvo": "Cielo", "usa_alvo": "nao",
         "gateways": "", "paginas_lidas": 1},
        {"site": "https://d.com.br/", "status": "erro: ReadTimeout", "alvo": "Cielo"},
    ]), encoding="utf-8")
    # varredura de suplementos: a loja fora do nicho foi lida só pela página inicial
    (pasta / "suplementos_rede_20261210").mkdir()
    (pasta / "suplementos_rede_20261210" / "varredura.json").write_text(json.dumps([
        {"site": "https://e.com.br/", "status": "ok", "loja_virtual": "sim", "alvo": "Rede", "usa_alvo": "nao",
         "gateways": "", "nicho": "", "paginas_lidas": 1},
        {"site": "https://f.com.br/", "status": "ok", "loja_virtual": "sim", "alvo": "Rede", "usa_alvo": "nao",
         "gateways": "", "nicho": "whey", "paginas_lidas": 1},
    ]), encoding="utf-8")
    try:
        linhas = discover.classificados(None, pasta)
        hoje = time.strftime("%Y-%m-%d")
        assert linhas["a.com.br"]["lido_em"] == hoje and linhas["a.com.br"]["leitura"] == "completa"
        assert linhas["e.com.br"]["leitura"] == "inicial" and linhas["e.com.br"]["nichos"] == {"suplementos": ""}
        assert linhas["f.com.br"]["leitura"] == "completa"
        # o "confirmado" antigo só pelo selo vira selo, como na planilha
        assert reaproveitar(linhas["a.com.br"], "Cielo").usa_alvo == "selo"
        # procurando Pagar.me: a leitura antiga não guardou a evidência do Pagar.me, então essa loja é lida de novo
        assert reaproveitar(linhas["b.com.br"], "Pagar.me") is None
        assert reaproveitar(linhas["c.com.br"], "Pagar.me").usa_alvo == "nao"
        assert reaproveitar(linhas["d.com.br"], "Pagar.me") is None
        assert reaproveitar(linhas["e.com.br"], "Pagar.me", NichoMatcher.from_arg("suplementos")).nicho == ""
        assert reaproveitar(linhas["e.com.br"], "Pagar.me") is None  # sem nicho: leria a loja inteira
        assert reaproveitar(linhas["f.com.br"], "Pagar.me", NichoMatcher.from_arg("suplementos")).nicho == "whey"
        # leitura de mais de 6 meses não conta
        velho = time.time() - 200 * 86400
        os.utime(pasta / "suplementos_rede_20261210" / "varredura.json", (velho, velho))
        assert "e.com.br" not in discover.classificados(None, pasta)
    finally:
        __import__("shutil").rmtree(tmp)


def test_classificados_fica_com_a_leitura_mais_nova_que_classificou(tmp_path):
    import json

    from prospector import discover

    (tmp_path / "v1").mkdir()
    (tmp_path / "v1" / "varredura.json").write_text(json.dumps([
        _linha_nova(site="https://a.com.br/", lido_em="2026-12-01"),
        _linha_nova(site="https://b.com.br/", lido_em="2026-12-01"),
        _linha_nova(site="https://www.c.com.br/", lido_em="2026-12-01"),
    ]), encoding="utf-8")
    (tmp_path / "v2").mkdir()
    (tmp_path / "v2" / "varredura.json").write_text(json.dumps([
        _linha_nova(site="https://a.com.br/", status="fora_do_ar", lido_em="2026-12-20"),  # saiu do ar depois
        _linha_nova(site="https://b.com.br/", status="erro: ReadTimeout", lido_em="2026-12-20"),  # falhou depois
    ]), encoding="utf-8")
    # a cópia que uma varredura posterior gravou ao reaproveitar a leitura de d.com.br (sem o produto conferido)
    (tmp_path / "v0").mkdir()
    (tmp_path / "v0" / "varredura.json").write_text(json.dumps([
        _linha_nova(site="https://d.com.br/", lido_em="2026-12-01", vende_produto="sim", produto_busca="whey"),
    ]), encoding="utf-8")
    (tmp_path / "v3").mkdir()
    (tmp_path / "v3" / "varredura.json").write_text(json.dumps([
        _linha_nova(site="https://d.com.br/", lido_em="2026-12-01", produto_busca="whey",
                    observacao="lido em 01/12/2026 (varredura anterior)"),
    ]), encoding="utf-8")
    linhas = discover.classificados({"a.com.br", "b.com.br", "c.com.br", "d.com.br"}, tmp_path, dias=10_000)
    assert linhas["a.com.br"]["status"] == "fora_do_ar"
    assert linhas["b.com.br"]["status"] == "ok"  # uma leitura que classificou vale mais que uma falha
    assert linhas["c.com.br"]["site"] == "https://www.c.com.br/"
    # a cópia gravada depois (sem o produto conferido) e a original: o produto conferido não se perde
    assert discover.produtos_conferidos(linhas["d.com.br"])["whey"][0] == "sim"
    from prospector.scraper import reaproveitar
    assert reaproveitar(linhas["d.com.br"], "Cielo", None, Produto("whey"), "alvo").vende_produto == "sim"
    assert set(discover.classificados({"a.com.br"}, tmp_path, dias=10_000)) == {"a.com.br"}


def test_confere_so_o_produto_na_pagina_inicial():
    from prospector import scraper as SC

    vestido = Produto("vestido")
    r = SC.reaproveitar(_linha_nova(url_final="https://loja.com.br/"), "todos", None, vestido, "todos")
    assert r._conferir == ("produto",)
    pagina = ('<html><head><title>Loja de roupas femininas</title></head><body>'
              '<a href="/produto/vestido-longo-floral">Vestido Longo Floral</a> R$ 99,90</body></html>')
    f = _FetcherPaginas({"https://loja.com.br/": _RespPagina("https://loja.com.br/", pagina)})
    r = SC._conferir(f, r, "todos", None, vestido, "todos")
    assert f.pedidos == ["https://loja.com.br/"]  # só a página inicial (o link do produto já respondeu)
    assert r.vende_produto == "sim" and "Vestido Longo Floral" in r.produtos_achados
    # os gateways e os meios de pagamento continuam os da leitura anterior
    assert r.gateways == "Cielo (confirmado); Pagar.me (selo)" and r.pix == "Pagar.me" and r.paginas_lidas == 4
    assert r._conferido and r._reaproveitado and r._lido_em == "2026-12-15"
    assert r._produtos["vestido"][0] == "sim"
    hoje = SC.data_br(__import__("time").strftime("%Y-%m-%d"))
    assert r.observacao == f"lido em 15/12/2026 (varredura anterior); produto conferido em {hoje}"
    # a próxima busca do mesmo produto usa a resposta, sem conferir de novo
    de_novo = SC.reaproveitar(SC.linha_json(r), "todos", None, vestido, "todos")
    assert de_novo._conferir == () and de_novo.vende_produto == "sim"
    assert de_novo.observacao == f"lido em 15/12/2026 (varredura anterior); produto conferido em {hoje}"
    # a loja não respondeu agora: a leitura anterior continua valendo, com o produto "a conferir"
    r = SC.reaproveitar(_linha_nova(url_final="https://loja.com.br/"), "todos", None, vestido, "todos")
    r = SC._conferir(_FetcherPaginas({}), r, "todos", None, vestido, "todos")
    assert r.vende_produto == "nao_verificado" and "fora do ar" in r.produtos_achados
    assert r.gateways == "Cielo (confirmado); Pagar.me (selo)" and "vestido" not in r._produtos


def test_confere_so_o_nicho_na_pagina_inicial():
    from prospector import scraper as SC

    nicho = NichoMatcher.from_arg("vestido,saia,blusa")  # no texto da página: 3 palavras diferentes
    r = SC.reaproveitar(_linha_nova(url_final="https://loja.com.br/", titulo="Loja Bela"), "Cielo", nicho)
    assert r._conferir == ("nicho",)
    pagina = ('<html><head><title>Loja Bela</title></head><body><h2>Novidades</h2>'
              '<p>Vestido de festa, saia midi, blusa de linho</p> R$ 99,90</body></html>')
    f = _FetcherPaginas({"https://loja.com.br/": _RespPagina("https://loja.com.br/", pagina)})
    r = SC._conferir(f, r, "Cielo", nicho, None, "alvo")
    assert f.pedidos == ["https://loja.com.br/"] and r.nicho and r.usa_alvo == "sim"
    # guarda a resposta: a próxima varredura com as mesmas palavras não confere de novo
    de_novo = SC.reaproveitar(SC.linha_json(r), "Cielo", nicho)
    assert de_novo._conferir == () and de_novo.nicho == r.nicho


def test_assistente_separa_ja_classificados_dos_que_faltam():
    import iniciar

    anteriores = {
        "a.com.br": _linha_nova(site="https://a.com.br/"),  # com Cielo, leitura completa: entra direto
        "b.com.br": _linha_nova(site="https://b.com.br/", leitura="inicial"),  # com Cielo, lida só em parte
        "c.com.br": _linha_nova(site="https://c.com.br/", gateways="", evidencias={}, leitura="inicial",
                                usa_alvo="nao", evidencia_alvo=""),
        "d.com.br": _linha_nova(site="https://d.com.br/", status="erro: ReadTimeout"),
    }
    sites = ["a.com.br", "x.com.br", "b.com.br", "c.com.br", "d.com.br", "y.com.br", "z.com.br"]
    sep = iniciar._separar(sites, anteriores, "Cielo", None, None, primeiro={"z.com.br"})
    assert [r.site for r in sep.reuso] == ["https://a.com.br/"] and sep.conferir == []
    assert sep.antes == ["b.com.br", "z.com.br"]  # já usam Cielo (ou são conhecidas de planilhas): vêm primeiro
    # c.com.br foi lida só pela página inicial: vale tanto quanto um site nunca lido (não fica para o fim)
    assert sep.novos == ["x.com.br", "c.com.br", "y.com.br"]
    assert sep.fim == ["d.com.br"]  # só quem deu erro fica para o fim
    assert (sep.reler, sep.nunca) == (2, 3)
    # busca por produto: a loja com Cielo e leitura completa só confere o produto
    sep = iniciar._separar(sites, anteriores, "Cielo", None, Produto("monitor"), primeiro={"z.com.br"})
    assert sep.reuso == [] and [r.site for r in sep.conferir] == ["https://a.com.br/"]
    assert sep.sites_conferir == {"a.com.br"} and sep.antes == ["a.com.br", "b.com.br", "z.com.br"]
    assert iniciar._custo(["a.com.br", "x.com.br", "y.com.br"], sep.sites_conferir) == 2


def test_assistente_avisa_quando_os_sites_promissores_ja_foram_lidos():
    import iniciar

    nome = 'loja, distribuidora ou "perfume"'
    fila = ["getnet.com.br", "perfumaria.com.br"] + [f"site{i}.com.br" for i in range(5000)]
    def junta(linhas):  # as linhas vêm quebradas na largura da janela
        assert all(len(l) <= 110 for l in linhas)
        return " ".join(" ".join(linhas).split())

    texto = junta(iniciar._fila_da_busca_ampla(fila, {"getnet.com.br", "perfumaria.com.br"}, nome, "usam Getnet"))
    assert ('Dos sites a ler, 2 são promissores (loja, distribuidora ou "perfume" no nome, ou que já usam Getnet); '
            "os outros 5000 vêm depois.") in texto
    assert "pode passar horas sem nenhuma" in texto
    # primeira busca ampla: muitos promissores, sem o aviso
    muitos = {f"site{i}.com.br" for i in range(3000)}
    texto = junta(iniciar._fila_da_busca_ampla(fila, muitos, nome, None))
    assert "3000 são promissores" in texto and "horas" not in texto
    assert iniciar._fila_da_busca_ampla(["a.com.br"], {"a.com.br"}, nome, None) == []  # só promissores
    # "com perfume e Getnet": as mesmas lojas que a tela mostra (as que vendem perfume e usam Getnet)
    getnet = Result(site="https://g.com.br/", usa_alvo="sim", vende_produto="sim")
    outra = Result(site="https://o.com.br/", usa_alvo="nao", vende_produto="sim")
    assert iniciar._o_que_tem([getnet, outra], "Getnet", Produto("perfume")) == " (1 com Getnet, 1 com perfume e Getnet)"
    assert iniciar._o_que_tem([getnet, outra], "todos", Produto("perfume")) == (
        " (0 com gateway identificado, 2 vendem perfume)")


def test_varredura_le_so_os_sites_novos(af, tmp_path, monkeypatch):
    import json
    from concurrent.futures import ThreadPoolExecutor

    from prospector import scraper as SC

    lidos = []

    def scan_falso(site, alvo, *args):
        lidos.append(site)
        r = Result(site=site, status="ok", alvo=alvo, loja_virtual="sim", _lido_em="2026-12-22",
                   _leitura="completa", usa_alvo="sim", gateways="Pagar.me (confirmado)",
                   evidencia_alvo="forma de pagamento ativa (Pagar.me)")
        r._evidencias = {"Pagar.me": r.evidencia_alvo}
        return r

    monkeypatch.setattr(SC, "scan_site", scan_falso)
    monkeypatch.setattr(SC, "ProcessPoolExecutor", ThreadPoolExecutor)
    anterior = SC.reaproveitar(_linha_nova(site="https://a.com.br/", gateways="Pagar.me (confirmado)",
                                           evidencias={"Pagar.me": "forma de pagamento ativa (Pagar.me) @ x"}),
                               "Pagar.me")
    so_cielo = _linha_nova(site="https://c.com.br/", gateways="Cielo (confirmado)",
                           evidencias={"Cielo": "forma de pagamento ativa no checkout (Cielo) @ x"})
    sem_pagarme = SC.reaproveitar(so_cielo, "Pagar.me")
    assert sem_pagarme.usa_alvo == "nao"
    lista = tmp_path / "sites.txt"
    lista.write_text("a.com.br\nb.com.br\nc.com.br\n", encoding="utf-8")
    saida = tmp_path / "varredura"
    # a mesma busca rodou antes hoje, na mesma pasta: o arquivo dela fica guardado ao lado
    (tmp_path / "varredura.json").write_text(json.dumps([so_cielo]), encoding="utf-8")
    erros = _captura(SC.main, [str(lista), "--alvo", "Pagar.me", "--so-lojas", "--tela-so-alvo", "-w", "2",
                              "-o", str(saida), "--formatos", "json", "--sem-repetir"],
                     anteriores=[anterior, sem_pagarme])
    assert lidos == ["https://b.com.br/"]  # a.com.br e c.com.br já estavam classificados: não foram lidos de novo
    linhas = {r["site"]: r for r in json.loads((tmp_path / "varredura.json").read_text(encoding="utf-8"))}
    # c.com.br (sem Pagar.me) não entra na planilha: não é copiado, continua no arquivo em que foi lido
    assert set(linhas) == {"https://a.com.br/", "https://b.com.br/"}
    guardado = [p for p in tmp_path.glob("varredura_*.json")]
    assert len(guardado) == 1 and "c.com.br" in guardado[0].read_text(encoding="utf-8")
    a = linhas["https://a.com.br/"]
    assert a["lido_em"] == "2026-12-15" and a["observacao"] == "lido em 15/12/2026 (varredura anterior)"
    assert a["usa_alvo"] == "sim" and a["evidencias"] == {"Pagar.me": "forma de pagamento ativa (Pagar.me) @ x"}
    assert linhas["https://b.com.br/"]["lido_em"] == "2026-12-22"
    linha_a = next(x for x in erros.splitlines() if "https://a.com.br/" in x)
    assert "PAGAR.ME CONFIRMADA" in linha_a and linha_a.rstrip().endswith("[lido em 15/12/2026]")
    assert "2 lojas com Pagar.me confirmada; reaproveitados de varreduras anteriores, sem ler de novo: 2" in erros


def test_varredura_confere_so_o_produto_dos_ja_classificados(af, tmp_path, monkeypatch):
    import json
    from concurrent.futures import ThreadPoolExecutor

    from prospector import scraper as SC

    lidos, conferidos = [], []

    def scan_falso(site, alvo, *args):
        lidos.append(site)
        return Result(site=site, status="ok", alvo=alvo, loja_virtual="sim", _lido_em="2026-12-22",
                      _leitura="completa", vende_produto="nao")

    def conferir_falso(anterior, alvo, nicho, timeout, proxy, produto, quando):
        conferidos.append(anterior.site)
        anterior._conferido = True
        anterior.vende_produto = "sim" if "a.com.br" in anterior.site else "nao"
        anterior._produtos[produto.texto] = [anterior.vende_produto, "", "2026-12-22"]
        return anterior

    monkeypatch.setattr(SC, "scan_site", scan_falso)
    monkeypatch.setattr(SC, "conferir_site", conferir_falso)
    monkeypatch.setattr(SC, "ProcessPoolExecutor", ThreadPoolExecutor)
    whey = Produto("whey")
    com_gw = SC.reaproveitar(_linha_nova(site="https://a.com.br/"), "todos", None, whey, "todos")
    sem_gw = SC.reaproveitar(_linha_nova(site="https://c.com.br/", gateways="", evidencias={}, usa_alvo="nao",
                                         evidencia_alvo=""), "todos", None, whey, "todos")
    assert com_gw._conferir == sem_gw._conferir == ("produto",)
    lista = tmp_path / "sites.txt"
    lista.write_text("a.com.br\nb.com.br\nc.com.br\n", encoding="utf-8")
    erros = _captura(SC.main, [str(lista), "--alvo", "todos", "--produto", "whey", "--produto-quando", "todos",
                              "--so-lojas", "--tela-so-alvo", "-w", "2", "-o", str(tmp_path / "varredura"),
                              "--formatos", "json", "--sem-repetir"], anteriores=[com_gw, sem_gw])
    assert lidos == ["https://b.com.br/"] and sorted(conferidos) == ["https://a.com.br/", "https://c.com.br/"]
    linhas = {r["site"]: r for r in json.loads((tmp_path / "varredura.json").read_text(encoding="utf-8"))}
    # c.com.br não entra na planilha (sem gateway, não vende), mas a resposta do produto fica guardada
    assert set(linhas) == {"https://a.com.br/", "https://b.com.br/", "https://c.com.br/"}
    assert linhas["https://c.com.br/"]["produtos_conferidos"]["whey"][0] == "nao"
    linha_a = next(x for x in erros.splitlines() if "https://a.com.br/" in x)
    assert linha_a.rstrip().endswith("[lido em 15/12/2026; produto conferido agora]")
    assert "Desses, 2 já classificados em que falta só conferir se vendem whey" in erros
    assert "já classificados, conferidos só na página inicial: 2" in erros


if __name__ == "__main__":  # python tests/test_deteccao.py  (o mesmo que: python -m pytest tests)
    sys.exit(pytest.main([__file__, "-q"]))


def test_ctrl_c_de_novo_enquanto_salva_nao_mostra_erro(af, tmp_path):
    def interrompe():
        raise KeyboardInterrupt

    af.guardar("varredura", interrompe)
    af.planilha([str(tmp_path / "varredura.json"), "-o", str(tmp_path / "p.xlsx")])
    avisos = []
    assert af.terminar_aqui(avisos.append) is True
    assert any("Parado de novo" in a for a in avisos)


def test_quem_recusou_o_robo_vai_na_observacao_e_no_resumo():
    from prospector import scraper as SC

    assert S.protecao({"Server": "cloudflare", "CF-RAY": "x"}, "<title>Um momento…</title>") == "Cloudflare"
    assert S.protecao({"Server": "Varnish"}, '<div id="px-captcha"></div>') == "PerimeterX"  # a página vale mais
    assert S.protecao({"Server": "Vercel"}, "<title>Vercel Security Checkpoint</title>") == "Vercel"
    assert S.protecao({"Server": "nginx"}, "Forbidden") == ""

    class Resposta:
        def __init__(self, cabecalhos):
            self.headers = cabecalhos

    # a Tray recusa pela Azion (intermediário): na observação vai o nome da plataforma
    r = Result(site="https://loja.com.br/", plataforma="Tray")
    SC._quem_recusou(r, Resposta({"Server": "azion webserver"}), "")
    assert r.observacao == "recusou o robô (Tray)"
    r = Result(site="https://outra.com.br/", plataforma="Shopify")
    SC._quem_recusou(r, Resposta({"Server": "cloudflare"}), "<title>Attention Required! | Cloudflare</title>")
    assert r.observacao == "recusou o robô (Cloudflare)"

    navegador = 'aberto no navegador: pediu a verificação "não sou robô" (Cloudflare) e ela não passou sozinha'
    rs = [Result(site=f"https://{i}.com.br/", status=st, observacao=obs, plataforma=pl)
          for i, (st, obs, pl) in enumerate([
              ("bloqueado_antibot", "recusou o robô (Cloudflare)", ""), ("bloqueado_antibot", navegador, ""),
              ("http_403", "aberto no navegador: o site recusou também (Tray)", "Tray"), ("http_403", "", "Tray"),
              ("http_429", "", ""), ("ok", "", "")])]
    linhas = SC.resumo_falhas(rs)
    assert linhas[1].split()[0] == "5" and "recusaram o robô" in linhas[1]
    assert linhas[2].strip() == "Cloudflare 2 · Tray 2 · sem identificar 1"


def test_navegador_espalha_os_sites_pelos_servidores_e_para_num_servidor_que_recusa_tudo():
    import threading
    import time

    from prospector import navegador as NV

    srv = {f"t{i}": "1.1.1.1" for i in range(6)} | {"a": "2.2.2.2", "b": "3.3.3.3", "c": "4.4.4.4"}
    sites = ["t0", "t1", "t2", "a", "t3", "b", "t4", "c", "t5", "sem-ip"]
    # 3 abas: o mesmo servidor não aparece 2 vezes em 3 sites seguidos enquanto há outros; no fim, vai assim mesmo
    assert NV.espalha(sites, srv, 3) == ["t0", "a", "b", "t1", "c", "sem-ip", "t2", "t3", "t4", "t5"]
    assert NV.espalha(sites, srv, 1) == sites  # uma aba: a ordem não muda

    # no máximo 2 sites do mesmo servidor abertos ao mesmo tempo
    vagas = NV.Vagas({f"s{i}": "1.1.1.1" for i in range(5)}, por_servidor=2)
    abertos, pico, trava = [0], [0], threading.Lock()

    def abre(site):
        assert vagas.entra(site)
        with trava:
            abertos[0] += 1
            pico[0] = max(pico[0], abertos[0])
        time.sleep(0.05)
        with trava:
            abertos[0] -= 1
        vagas.sai(site, Result(site=site, status="ok"))

    fios = [threading.Thread(target=abre, args=(f"s{i}",)) for i in range(5)]
    for f in fios:
        f.start()
    for f in fios:
        f.join()
    assert pico[0] == 2

    # servidor de muitas lojas da lista que recusa 6 seguidas: bloqueou o IP; o resto dele fica para depois
    srv = {f"s{i}": "9.9.9.9" for i in range(10)}
    vagas = NV.Vagas(srv)
    for i in range(5):
        assert vagas.entra(f"s{i}")
        vagas.sai(f"s{i}", Result(site=f"s{i}", status="http_403", plataforma="Tray"))
    assert vagas.entra("s5")
    vagas.sai("s5", Result(site="s5", status="erro: ConnectionError", plataforma="Tray"))
    assert not vagas.entra("s6") and vagas.bloqueando == {"9.9.9.9"}
    assert "o servidor deles (Tray) recusou 6 seguidas" in vagas.aviso(4)

    def recusas(vagas, status, n, obs=""):
        for i in range(n):
            vagas.entra(f"s{i % 10}")
            vagas.sai(f"s{i % 10}", Result(site="x", status=status[i] if isinstance(status, list) else status,
                                           observacao=obs))

    vagas = NV.Vagas(srv)  # um site lido no meio zera a conta
    recusas(vagas, ["http_403"] * 5 + ["ok"] + ["http_403"] * 5, 11)
    assert not vagas.bloqueando
    vagas = NV.Vagas(srv)  # o endereço da Cloudflare atende sites de donos diferentes: não conta
    recusas(vagas, "http_403", 8, "recusou o robô (Cloudflare)")
    assert not vagas.bloqueando
    vagas = NV.Vagas({f"s{i}": "8.8.8.8" for i in range(7)})  # poucos sites no servidor: não é de plataforma
    recusas(vagas, "http_403", 7)
    assert not vagas.bloqueando


def test_navegador_separa_os_sites_que_pedem_o_clique():
    from types import SimpleNamespace

    from prospector import navegador as NV

    nav = SimpleNamespace(pulados={"b.com.br"}, logados=set(), humano=set())
    r = Result(site="https://a.com.br/", status="bloqueado_antibot", observacao="recusou o robô (Cloudflare)")
    r.observacao = NV._observacao(nav, r)
    assert r.observacao == ('aberto no navegador: pediu a verificação "não sou robô" (Cloudflare) e ela não '
                            'passou sozinha')
    r2 = Result(site="https://b.com.br/", status="bloqueado_antibot")
    r2.observacao = NV._observacao(nav, r2)
    assert r2.observacao == 'aberto no navegador: pediu a verificação "não sou robô" e ninguém clicou'
    r3 = Result(site="https://c.com.br/", status="http_403", plataforma="Tray")
    r3.observacao = NV._observacao(nav, r3)
    assert r3.observacao == "aberto no navegador: o site recusou também (Tray)"
    antigo = {"site": "https://d.com.br/", "status": "bloqueado_antibot",
              "observacao": 'aberto no navegador: o site pediu verificação "não sou robô" e ela não foi concluída'}
    so_robo = {"site": "https://e.com.br/", "status": "bloqueado_antibot", "observacao": "recusou o robô (Cloudflare)"}
    assert NV.sites_para_clique([r, r2, r3, antigo, so_robo]) == ["https://a.com.br/", "https://b.com.br/",
                                                                   "https://d.com.br/"]


def test_recuperar_so_os_recusados_que_continuam_sem_leitura(tmp_path):
    import json
    import os
    import time

    from prospector import navegador as NV

    pasta = tmp_path / "resultados" / "perfume_getnet_20261228"
    pasta.mkdir(parents=True)
    hoje = time.strftime("%Y-%m-%d")

    def linha(site, status, obs=""):
        return {"site": site, "status": status, "observacao": obs, "usa_alvo": "nao", "nicho": "", "lido_em": hoje}

    fonte = pasta / "varredura.json"
    fonte.write_text(json.dumps([
        linha("https://a.com.br/", "bloqueado_antibot"), linha("https://b.com.br/", "http_403"),
        linha("https://c.com.br/", "http_403"), linha("https://d.com.br/", "erro: ReadTimeout"),
        linha("https://e.com.br/", "ok"), linha("https://f.com.br/", "fora_do_ar")]), encoding="utf-8")
    nav = pasta / "navegador_20261229_101010.json"
    nav.write_text(json.dumps([
        linha("https://b.com.br/", "ok", "lido pelo navegador"),
        linha("https://c.com.br/", "bloqueado_antibot",
              'aberto no navegador: pediu a verificação "não sou robô" (Cloudflare) e ela não passou sozinha')]),
        encoding="utf-8")
    agora = time.time()
    os.utime(fonte, (agora - 100, agora - 100))  # a leitura do navegador é a mais nova
    os.utime(nav, (agora, agora))
    # b já foi lido pelo navegador; c só abre com o seu clique; e (lido) e f (fora do ar) não recusaram
    assert NV.pendentes([fonte], tmp_path / "resultados") == {
        fonte: (["https://a.com.br/", "https://d.com.br/"], ["https://c.com.br/"])}


def test_assistente_guarda_a_busca_e_deduz_a_das_varreduras_antigas(tmp_path):
    import json

    import iniciar

    pasta = tmp_path / "perfume_getnet_20261228"
    pasta.mkdir()
    args = [str(pasta / "varredura.json"), "-o", str(pasta / "prospeccao_perfume_getnet.xlsx"), "--alvo", "Getnet",
            "--so-alvo", "--produto", "perfume", "--nomes-site", "parfum"]
    iniciar._salvar_busca(pasta, "Getnet", Produto("perfume"), None, "parfum", args)
    busca = iniciar._busca_da_pasta(pasta)
    assert busca["planilha"] == "prospeccao_perfume_getnet.xlsx" and busca["opcoes"] == args[3:]
    assert busca["alvo"] == "Getnet" and busca["produto"] == "perfume" and busca["nomes_site"] == "parfum"
    # varredura de antes do busca.json: o gateway e o produto saem das leituras (o produto com o nome da pasta)
    (pasta / "busca.json").unlink()
    (pasta / "varredura.json").write_text(json.dumps([
        {"site": "https://a.com.br/", "alvo": "Getnet",
         "produtos_conferidos": {"perfume": ["sim", "", "2026-12-28"], "whey": ["nao", "", "2026-12-01"]}},
        {"site": "https://b.com.br/", "alvo": "Getnet", "produtos_conferidos": {"whey": ["nao", "", "2026-12-01"]}},
    ]), encoding="utf-8")
    assert iniciar._busca_da_pasta(pasta) == {"alvo": "Getnet", "produto": "perfume", "deduzida": True}
    assert iniciar._com_json(args, "x.json") == [args[0], "x.json"] + args[1:]
    (pasta / "sites.txt").write_text("c.com.br\nb.com.br\na.com.br\n", encoding="utf-8")
    assert iniciar._na_ordem_da_fila(["https://a.com.br/", "https://zz.com.br/", "https://c.com.br/"], pasta) == \
        ["https://c.com.br/", "https://a.com.br/", "https://zz.com.br/"]


def test_gravador_do_navegador_salva_aos_poucos_e_ao_fechar(af, tmp_path):
    import json

    from prospector import navegador as NV

    g = NV.Gravador(str(tmp_path / "nav"))
    for i in range(3):
        g.add(Result(site=f"https://{i}.com.br/", status="http_403"))
    assert not (tmp_path / "nav.json").exists()  # poucos sites, pouco tempo: ainda só na memória
    af.salvar_tudo()  # a janela do programa fechando
    assert len(json.loads((tmp_path / "nav.json").read_text(encoding="utf-8"))) == 3
    g.add(Result(site="https://1.com.br/", status="ok"))  # lido de novo: fica só a leitura mais nova
    res = g.fim()
    linhas = {r["site"]: r["status"] for r in json.loads((tmp_path / "nav.json").read_text(encoding="utf-8"))}
    assert linhas == {"https://0.com.br/": "http_403", "https://1.com.br/": "ok", "https://2.com.br/": "http_403"}
    assert len(res) == 3 and "navegador" not in af._salvadores


def test_planilha_aceita_caractere_invisivel_na_descricao(tmp_path):
    import json

    from openpyxl import load_workbook

    from prospector import compilar

    j = tmp_path / "v.json"
    j.write_text(json.dumps([{"site": "https://a.com.br/", "status": "ok", "titulo": "Loja\x0bA",
                              "descricao": "em\x0btratamento", "gateways": "Rede (confirmado)", "usa_alvo": "nao",
                              "nicho": "", "loja_virtual": "sim"}]), encoding="utf-8")
    compilar.main([str(j), "-o", str(tmp_path / "p.xlsx"), "--alvo", "todos", "--quieto"])
    textos = {c for ws in load_workbook(tmp_path / "p.xlsx").worksheets
              for linha in ws.iter_rows(values_only=True) for c in linha if isinstance(c, str)}
    assert "em tratamento" in textos and "Loja A" in textos


def test_frase_do_meio_nao_emenda_no_meio_seguinte():
    # lista do checkout (texto emendado, sem a divisão dos blocos): o "via" é de cada cartão, não do boleto
    checkout = ("PIX R$ 941,94 Boleto Bancário R$ 961,18 Cartão de Crédito - Via Mercado Pago R$ 1.105,49 Carteira "
                "Mercado Pago - Opção com 2 cartões R$ 1.105,49 Cartão de Crédito - Via PayPal R$ 1.105,49")
    assert M.frases(checkout) == [("cartao_credito", "Mercado Pago"), ("cartao_credito", "PayPal")]
    assert M.frases("Boleto Bancário Cartão de Crédito via Mercado Pago") == [("cartao_credito", "Mercado Pago")]
    # lista de meios com um gateway só no fim: vale para todos
    assert M.frases("Aceitamos Pix, boleto e cartão de crédito via Mercado Pago.") == [
        ("pix", "Mercado Pago"), ("boleto", "Mercado Pago"), ("cartao_credito", "Mercado Pago")]
    assert M.frases("cartões de crédito e débito processados pela Cielo") == [
        ("cartao_credito", "Cielo"), ("cartao_debito", "Cielo")]
    assert M.frases("Pix via Mercado Pago e cartão via PayPal") == [("pix", "Mercado Pago"),
                                                                     ("cartao_credito", "PayPal")]
    assert M.frases("cartão em até 12x de R$ 50,00 sem juros pelo PagSeguro") == [
        ("cartao_credito", "PagSeguro/PagBank")]


# ---------- tela de pagamento (você navega até ela; o programa só lê as opções) e Meus dados ----------

PATOLOCO = ["2. Escolha a forma de pagamento", "PIX", "R$ 941,94", "PIX R$ 941,94", "Boleto Bancário",
            "Boleto Bancário R$ 961,18", "Cartão de Crédito - Via Mercado Pago R$ 1.105,49",
            "Carteira Mercado Pago - Opção com 2 cartões R$ 1.105,49", "Cartão de Crédito - Via PayPal R$ 1.105,49"]


def test_tela_de_pagamento_com_dois_gateways():
    from prospector import navegador as NV
    tela = NV.ler_tela("https://patoloco.com.br/checkout/pagamento", PATOLOCO)
    assert tela["gateways"] == {"Mercado Pago": ["cartao_credito", "outros_meios"], "PayPal": ["cartao_credito"]}
    assert tela["nomeados"] == ["Mercado Pago", "PayPal"]
    assert not tela["completa"]  # Pix e boleto não dizem quem cobra: os outros gateways do site ficam como estão
    assert NV.resumo_tela(tela) == "Mercado Pago (cartão e carteira); PayPal (cartão)"
    assert NV.ler_tela("https://loja.com.br/checkout/#/payment", PATOLOCO)
    # carrinho, página de produto, a sua conta e a página que só conta como a loja recebe não são a tela
    for url in ("https://patoloco.com.br/carrinho", "https://loja.com.br/checkout/cart/",
                "https://loja.com.br/checkout/#/cart", "https://patoloco.com.br/produto/x",
                "https://loja.com.br/minha-conta/pedidos", "https://loja.com.br/formas-de-pagamento",
                "https://loja.com.br/pagina/formas-de-pagamento"):
        assert NV.ler_tela(url, PATOLOCO) is None, url
    # banner com um meio só ("desconto no Pix") não é a tela de pagamento
    assert NV.ler_tela("https://loja.com.br/checkout", ["10% de desconto no Pix"]) is None


def test_tela_completa_confirma_e_rebaixa_quem_nao_aparece():
    from prospector import navegador as NV
    from prospector.scraper import aplica_tela
    tela = NV.ler_tela("https://loja.com.br/checkout/pagamento",
                       ["Cartão de crédito via Getnet", "Pix via Mercado Pago", "Boleto (PagHiper)", "PayPal"])
    assert tela["completa"]
    assert tela["gateways"] == {"Getnet": ["cartao_credito"], "Mercado Pago": ["pix"], "PagHiper": ["boleto"],
                                "PayPal": ["outros_meios"]}
    res = Result(site="https://loja.com.br/")
    analyze_html('<footer><h4>Formas de pagamento</h4><img alt="Cielo" src="/c.png"><img alt="Getnet" src="/g.png">'
                 '</footer>', "https://loja.com.br/", res)
    classify(res, "todos")
    assert "Cielo (selo)" in res.gateways and "Getnet (selo)" in res.gateways
    assert aplica_tela(res, tela, "todos")
    assert "Getnet (confirmado)" in res.gateways and "PayPal (confirmado)" in res.gateways
    assert "Cielo (provável)" in res.gateways  # só o selo, e não está entre as opções da tela
    assert (res.pix, res.cartao_credito, res.boleto) == ("Mercado Pago", "Getnet", "PagHiper")
    assert "na tela de pagamento" in res._evidencias["Getnet"]
    # tela que não diz o gateway: nada muda
    sem_nome = NV.ler_tela("https://loja.com.br/checkout", ["Cartão de crédito", "Pix", "Boleto bancário"])
    assert sem_nome["tipos"] == ["pix", "boleto", "cartão"] and not sem_nome["nomeados"]
    outra = Result(site="https://loja.com.br/")
    assert not aplica_tela(outra, sem_nome, "todos")


def test_tela_de_pagamento_gateway_pelo_quadro_do_formulario():
    from prospector import navegador as NV
    tela = NV.ler_tela("https://loja.com.br/checkout/pagamento", ["Cartão de crédito", "Pix"],
                       ["https://secure-fields.mercadopago.com/x", "https://www.youtube.com/embed/y"])
    assert tela["gateways"] == {"Mercado Pago": []} and not tela["nomeados"]


def test_opcoes_da_tela_de_pagamento_no_navegador():
    import re

    sync_api = pytest.importorskip("playwright.sync_api")
    from prospector import navegador as NV
    pagina = """<html><body><header>Cartão presente? Pague com Pix!</header><main>
      <h3>2. Escolha a forma de pagamento</h3>
      <div class="panel"><a>PIX</a><span>R$ 941,94</span></div>
      <div class="panel"><a>Boleto Bancário</a><span>R$ 961,18</span></div>
      <div class="panel"><a>Cartão de Crédito - Via Mercado Pago</a><span>R$ 1.105,49</span></div>
      <div class="panel"><a>Carteira Mercado Pago - Opção com 2 cartões</a></div>
      <div class="panel"><a>Cartão de Crédito - Via PayPal</a></div>
      <div class="panel" style="display:none"><a>Cartão de Crédito - Via Cielo</a></div>
      <p>Entrega: Maria Exemplo, Avenida Paulista, 1000</p>
      </main><footer>Pague no cartão via PagSeguro</footer><div class="rodape-loja">Boleto via PagHiper</div>
      </body></html>"""
    try:
        with sync_api.sync_playwright() as p:
            nav = p.chromium.launch()
            page = nav.new_page()
            page.set_content(pagina)
            rotulos = page.evaluate(NV._OPCOES_JS)
            nav.close()
    except Exception as e:  # sem navegador nesta máquina
        pytest.skip(f"navegador indisponível: {e}")
    # nem o rodapé (PagSeguro, PagHiper), nem a opção escondida (Cielo), nem o endereço
    assert not any(re.search(r"Cielo|PagSeguro|PagHiper|Paulista", r) for r in rotulos), rotulos
    tela = NV.ler_tela("https://patoloco.com.br/checkout/pagamento", rotulos)
    assert tela["gateways"] == {"Mercado Pago": ["cartao_credito", "outros_meios"], "PayPal": ["cartao_credito"]}


def test_leitura_com_login_nao_leva_os_seus_dados():
    from prospector import meus_dados as MD
    from prospector import navegador as NV
    dados = {"nome": "Maria Exemplo da Silva", "email": "maria.exemplo@exemplo.com", "celular": "(11) 98765-4321",
             "cpf": "123.456.789-09", "cep": "01310-100", "endereco": "Avenida Paulista"}
    r = Result(site="https://loja.com.br/", titulo="Olá, Maria Exemplo da Silva | Loja",
               emails="contato@loja.com.br; maria.exemplo@exemplo.com", telefones="(11) 3333-4444; 11 98765 4321",
               observacao="tela de pagamento conferida no navegador, com você: Cielo (cartão)")
    r._evidencias = {"Cielo": "na tela de pagamento (aberta por você): Cartão de crédito Cielo - Maria Exemplo da Silva"}
    NV.sem_meus_dados(r, dados)
    assert r.emails == "contato@loja.com.br" and r.telefones == "(11) 3333-4444"
    assert "Maria" not in r.titulo and "Maria" not in r._evidencias["Cielo"]
    assert r.observacao == "tela de pagamento conferida no navegador, com você: Cielo (cartão)"
    assert MD.esconder("CPF 123.456.789-09, CEP 01310100, Avenida Paulista, 1000", dados) == "CPF …, CEP …, …, 1000"
    assert MD.esconder("nada seu aqui", {}) == "nada seu aqui"


def test_meus_dados_para_copiar_e_colar(tmp_path):
    from prospector import meus_dados as MD
    arq = tmp_path / "meus_dados.json"
    assert MD.ler(arq) == {}
    respostas = iter(["Maria Exemplo da Silva", "maria@exemplo.com", "(11) 98765-4321", "123.456.789-09"] + [""] * 8)
    MD.editar(lambda texto: next(respostas), arq)
    d = MD.ler(arq)
    assert d == {"nome": "Maria Exemplo da Silva", "email": "maria@exemplo.com", "celular": "(11) 98765-4321",
                 "cpf": "123.456.789-09"}
    itens = MD.itens(d)
    assert ("Sobrenome", "Exemplo da Silva", "Exemplo da Silva") in itens  # cadastros com nome e sobrenome separados
    assert ("CPF", "123.456.789-09", "12345678909") in itens  # copia só os números: o campo da loja põe os pontos
    respostas = iter(["", "-"] + [""] * 10)  # Enter mantém; "-" apaga
    MD.editar(lambda texto: next(respostas), arq)
    assert MD.ler(arq) == {"nome": "Maria Exemplo da Silva", "celular": "(11) 98765-4321", "cpf": "123.456.789-09"}
    assert "senha" not in arq.read_text(encoding="utf-8")


def test_tela_de_pagamento_nao_reoferece_loja_conferida(tmp_path):
    import json

    import iniciar
    from prospector import navegador as NV
    linhas = [
        {"site": "https://conferida.com.br/", "status": "ok", "gateways": "Cielo (selo)",
         "observacao": f"{NV.CONFERIDA} no navegador, com você: as opções (pix, cartão) não dizem o gateway"},
        {"site": "https://logada.com.br/", "status": "ok", "gateways": "Cielo (selo)",
         "observacao": "lido pelo navegador depois do seu login"},
        {"site": "https://nova.com.br/", "status": "ok", "gateways": "Rede (selo)"},
    ]
    v = tmp_path / "varredura.json"
    v.write_text(json.dumps(linhas), encoding="utf-8")
    assert NV.sites_para_pagamento(str(v)) == ["https://logada.com.br/", "https://nova.com.br/"]
    assert NV.sites_para_login(str(v)) == ["https://conferida.com.br/", "https://nova.com.br/"]
    # o assistente junta a varredura com as conferências feitas depois (a mais nova vale)
    pag = tmp_path / "pagamento_20261231_100000.json"
    pag.write_text(json.dumps([dict(linhas[2], observacao=f"{NV.CONFERIDA} no navegador, com você: Rede (cartão)"),
                               dict(linhas[1], observacao=f"{NV.CONFERIDA} no navegador, com você: x")]),
                   encoding="utf-8")
    (tmp_path / "outro.json").write_text("[]", encoding="utf-8")
    jsons = [str(v)] + iniciar._extras_da_pasta(tmp_path)
    assert [Path(j).name for j in jsons] == ["varredura.json", pag.name]
    assert NV.lojas_com_selo(iniciar._linhas_de(jsons).values(), pular_logadas=False, pular_conferidas=True) == []
    assert iniciar.passe_de_pagamento(jsons, "todos", None, None, "todos", tmp_path) is None  # nada a perguntar


def test_nomes_de_gateway_no_texto():
    assert M.nomes_no_texto("Carteira Mercado Pago ou PayPal") == ["Mercado Pago", "PayPal"]
    assert M.nomes_no_texto("Cartão de crédito") == []
