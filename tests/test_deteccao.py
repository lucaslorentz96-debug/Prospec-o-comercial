"""Testes do detector (rode com:  python -m pytest tests   ou   python tests/test_deteccao.py)."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from prospector.nichos import NichoMatcher  # noqa: E402
from prospector.scraper import Result, analyze_html, classify  # noqa: E402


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
    assert _rede(html) == "sim"


def test_selo_so_com_alt_e_titulo_em_span():
    html = """<div class="col"><div class="tt"><span>Formas de Pagamento</span></div>
      <div class="ct"><img src="https://cdn.x.com/i/a8f3.webp" alt="Rede"></div></div>"""
    assert _rede(html) == "sim"


def test_selo_pela_pasta_da_imagem():
    assert _rede('<div class="x"><img src="/assets/bandeiras/rede.svg"></div>') == "sim"


def test_selo_sprite_svg_e_background():
    assert _rede('<div class="formas-pagamento"><svg class="icon"><use href="/i.svg#icon-rede"></use></svg></div>') == "sim"
    assert _rede('<ul><li class="bandeira" style="background-image:url(/img/b/rede.png)"></li></ul>') == "sim"
    assert _rede('<div class="pagamentos"><span class="bandeira-rede"></span></div>') == "sim"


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
    assert _rede("<p>Pagamento processado com segurança pela Rede. Os dados do cartão não ficam no site.</p>") == "sim"
    assert _rede("<p>Segurança: Transações processadas pela Rede.</p>") == "sim"
    assert _rede("<p>Fale conosco Portal Rede Vitória Fechar Cotidiano</p>") == "nao"
    assert _rede("<p>transações financeiras realizadas pela rede de computadores com cartão</p>") == "nao"
    assert _rede("<p>processamento de pagamentos: PagarMe, MercadoPago, Braspag, Cielo, GetNet, eRede, SafraPay</p>") == "nao"
    assert _rede("<p>pagamento entre o Gateway e o Adquirente (Cielo, Redecard, Elavon, etc)</p>") == "nao"


def test_plugin_wordpress_no_html():
    html = '<link rel="stylesheet" href="/wp-content/plugins/loja5-woo-novo-erede/assets/css/x.css">'
    assert _rede(html) == "sim"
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
    assert res.usa_alvo == "sim"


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


if __name__ == "__main__":
    falhas = 0
    for nome, fn in list(globals().items()):
        if nome.startswith("test_"):
            try:
                fn()
                print(f"ok    {nome}")
            except AssertionError as e:
                falhas += 1
                print(f"FALHA {nome} {e}")
    sys.exit(1 if falhas else 0)
