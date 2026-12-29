"""Assinaturas para detectar adquirentes/gateways de pagamento e plataformas de e-commerce.

Cada assinatura tem um nível de evidência (na planilha: ativo = "confirmado", forte = "instalado", média = "selo",
fraca = "provável"):
  - "ativo": o gateway está na lista de pagamentos ATIVOS que a própria plataforma monta a partir da configuração
    da loja (ícones de pagamento da Tray, Shopify Payments ligado, botão PayPal do Shopify). As outras listas
    (checkout do WooCommerce, janela de parcelas e vitrine da Nuvemshop, tabela da Tray, simulador da Irroba,
    configuração de pagamento da página) e o link/formulário de pagamento do gateway são vistos no scraper.
  - "forte": o site CARREGA o sistema do gateway (script, SDK, iframe, plugin). Prova que ele está instalado, mas
    não que cobra: um app instalado pode estar desligado (ex.: app do Asaas na Nuvemshop com o Mercado Pago
    cobrando).
  - "media": selo/logo na área de formas de pagamento, ou frase explícita ("processado pela Rede"): é o que a
    loja diz, mas não prova que o gateway está em uso.
  - "fraca": só o nome citado perto de palavras como "pagamento" / "cartão", ou no código sem carregar nada.
"""
import re

# ---------------------------------------------------------------------------
# Gateways / adquirentes
# Padrões "ativo" e "forte" são procurados no que a página carrega (endereços de scripts, iframes, formulários,
# plugins, SDKs chamados pelo código); o nome só citado no código (listas de domínios, textos, rotas) vale "fraca".
# Padrões "media" são procurados em atributos de imagem (src, alt, title, class).
# ---------------------------------------------------------------------------
GATEWAYS = {
    "Rede": {
        "ativo": [r"pag_peq\w*?(?:e?rede|redecard)\.(?:png|gif|jpe?g|svg)"],  # ícones de pagamento da Tray
        # Só tokens técnicos inequívocos (domínio da API, plugins, gateway maxiPago da Rede).
        "forte": [
            r"userede\.com\.br",
            r"api\.userede",
            r"woo-rede",
            r"integration-rede",
            r"integracao-erede",
            r"rede-woocommerce",
            r"wc[_-]rede",
            r"rede[_-](?:credit|debit)[_-]?(?:card|gateway)",
            r"maxipago",
        ],
        # Em selos/imagens (src, alt, title, class) dentro de contexto de pagamento:
        # rede.png, bandeira-rede.svg, alt="Rede", e-rede, redecard — mas não "redes", "telefone-e-rede".
        # o token precisa terminar ali (rede.png, logo-rede.svg, alt="Rede") ou seguir com logo/ícone/itaú;
        # "rede-bahia", "rede-tv" etc. não contam.
        "media": [r"(?<![a-z])(?:e-?rede|redecard|rede)(?=$|[\s._0-9]|-(?:logo|icon|icone|pagamento|itau|card|cartao|credito|bandeira)\b)"],
        "texto": [r"\b(?:e\.Rede|e-Rede|eRede|Redecard|Itaú Rede|Rede Itaú)\b", r"(?<![A-Za-zÀ-ú.-])Rede(?![A-Za-zÀ-ú])(?! (?!Itaú)[A-ZÀ-Ú][a-zà-ú]+)(?! [&e] )"],
        # frases inequívocas no texto (contam como evidência média = "sim")
        "texto_forte": [
            # o nome tem de vir com maiúscula: "realizado através da rede bancária/pública" não conta
            r"(?:processad[ao]s?|intermediad[ao]s?|realizad[ao]s?|feit[ao]s?)(?: [\wÀ-ú]+){0,3} (?:pel[ao]|via|através d[ao]) (?:adquirente )?(?-i:e\.?Rede|Rede|REDE|Redecard|REDECARD)\b",
            r"\b(?:adquirente|credenciadora|gateway)(?: de pagamento)?:? (?-i:e\.?Rede|Rede|REDE|Redecard|REDECARD)\b",
            r"\bportal (?:da )?(?-i:Rede|REDE)\b(?! (?-i:[A-ZÀ-Ú]))", r"\bmaxiPago\b",  # não "Portal Rede Vitória" (TV)
            r"por intermédio d[ao] (?:plataforma |empresa |adquirente )?(?:[\wÀ-ú.]+ e )?(?-i:e\.?Rede|Rede|REDE|Redecard|REDECARD)\b",
        ],
    },
    "Cielo": {
        "ativo": [r"pag_peq\w*?(?:cielo)\.(?:png|gif|jpe?g|svg)"], "forte": [r"cielo\.com\.br", r"cieloecommerce", r"braspag\.com\.br"],
        "media": [r"(?<![a-z])cielo(?![a-z])"],
        "texto": [r"\bCielo\b"],
    },
    "Getnet": {
        "ativo": [r"pag_peq\w*?(?:getnet)\.(?:png|gif|jpe?g|svg)"], "forte": [r"getnet\.com\.br", r"globalgetnet"],
        "media": [r"(?<![a-z])getnet(?![a-z])"],
        "texto": [r"\bGetnet\b"],
    },
    "Stone": {
        "ativo": [r"pag_peq\w*?(?:stone)\.(?:png|gif|jpe?g|svg)"], "forte": [r"stone\.com\.br", r"(?<![a-z0-9-])stone\.co\b"],
        "media": [r"(?<![a-z])stone[_-]?(?:pagamentos|logo|pay)?(?![a-z])"],
        "texto": [r"\bStone Pagamentos\b"],
    },
    "Pagar.me": {
        "ativo": [r"pag_peq\w*?(?:pagarme)\.(?:png|gif|jpe?g|svg)"], "forte": [r"(?<![a-z0-9])pagar\.me\b", r"pagarme"],
        "media": [r"(?<![a-z])pagar[\.-]?me(?![a-z])"],
        "texto": [r"\bPagar\.me\b"],
    },
    "PagSeguro/PagBank": {
        "ativo": [r"pag_peq\w*?(?:pagseguro|pagbank)\.(?:png|gif|jpe?g|svg)"], "forte": [r"pagseguro\.uol\.com\.br", r"pagseguro\.com", r"pagbank\.com\.br", r"stc\.pagseguro"],
        "media": [r"(?<![a-z])(?:pagseguro|pagbank)(?![a-z])"],
        "texto": [r"\b(?:PagSeguro|PagBank)\b"],
    },
    "Mercado Pago": {
        "ativo": [r"pag_peq\w*?(?:mercadopago)\.(?:png|gif|jpe?g|svg)"], "forte": [r"mercadopago\.com", r"sdk\.mercadopago", r"mercadopago\.js"],
        "media": [r"(?<![a-z])mercado[_ -]?pago(?![a-z])"],
        "texto": [r"\bMercado ?Pago\b"],
    },
    "Nuvem Pago": {"forte": [r"nuvempago", r"nuvem-pago", r"pago\.nuvemshop"], "media": [r"(?<![a-z])nuvem[-_ ]?pago(?![a-z])"], "texto": [r"\bNuvem Pago\b"]},
    # a configuração do botão de pagamento existe em toda loja Shopify; só vale quando diz que está ligado
    "Shopify Payments": {"ativo": [r"shopifypaymentsenabled(?:\\?\"|&quot;)?\s*:\s*true"], "forte": [], "media": [],
                         "texto": []},
    "Yampi Pay": {"forte": [r"yampi-?pay", r"checkout\.yampi"], "media": [], "texto": []},
    "Adyen": {"forte": [r"adyen\.com", r"(?<![a-z0-9])adyen(?![a-z0-9])"], "media": [r"(?<![a-z])adyen(?![a-z])"], "texto": [r"\bAdyen\b"]},
    "EBANX": {"forte": [r"ebanx\.com", r"(?<![a-z0-9])ebanx(?![a-z0-9])"], "media": [r"(?<![a-z])ebanx(?![a-z])"], "texto": [r"\bEBANX\b"]},
    "PayPal": {"ativo": [r"pag_peq\w*?(?:paypal)\.(?:png|gif|jpe?g|svg)",
                         # botão "PayPal" do Shopify: carteira ligada na loja (wallet-configs / recommended)
                         r'"name"\s*:\s*"paypal"\s*,\s*"wallet_params"'],
               "forte": [r"paypal\.com/sdk", r"paypalobjects\.com"], "media": [r"(?<![a-z])paypal(?![a-z])"], "texto": [r"\bPayPal\b"]},
    "Asaas": {"forte": [r"asaas\.com"], "media": [r"(?<![a-z])asaas(?![a-z])"], "texto": [r"\bAsaas\b"]},
    "Iugu": {"forte": [r"iugu\.com", r"js\.iugu"], "media": [r"(?<![a-z])iugu(?![a-z])"], "texto": [r"\bIugu\b"]},
    "Vindi/Yapay": {"ativo": [r"pag_peq(?!boleto)\w*?(?:traycheckout|yapay|vindi)\.(?:png|gif|jpe?g|svg)"], "forte": [r"vindi\.com\.br", r"yapay\.com\.br", r"intermediador\.yapay"], "media": [r"(?<![a-z])(?:vindi|yapay)(?![a-z])"], "texto": [r"\b(?:Vindi|Yapay)\b"]},
    "Appmax": {"forte": [r"appmax\.com\.br"], "media": [r"(?<![a-z])appmax(?![a-z])"], "texto": [r"\bAppmax\b"]},
    "PagHiper": {"forte": [r"paghiper\.com"], "media": [r"(?<![a-z])paghiper(?![a-z])"], "texto": [r"\bPagHiper\b"]},
    "Safrapay": {"forte": [r"safrapay"], "media": [r"(?<![a-z])safrapay(?![a-z])"], "texto": [r"\bSafrapay\b"]},
    "Zoop": {"forte": [r"(?<![a-z0-9])zoop\.ws\b", r"(?<![a-z0-9])zoop\.com\.br"], "media": [], "texto": []},
    "Moip/Wirecard": {"forte": [r"moip\.com\.br", r"wirecard"], "media": [r"(?<![a-z])(?:moip|wirecard)(?![a-z])"], "texto": [r"\b(?:Moip|Wirecard)\b"]},
    "Pagaleve (Pix parcelado)": {"forte": [r"pagaleve"], "media": [r"(?<![a-z])pagaleve(?![a-z])"], "texto": [r"\bPagaleve\b"]},
    "Koin": {"forte": [r"koin\.com\.br"], "media": [], "texto": []},
    "InfinitePay": {"forte": [r"infinitepay"], "media": [r"(?<![a-z])infinite-?pay(?![a-z])"], "texto": [r"\bInfinitePay\b"]},
    "Stripe": {"forte": [r"js\.stripe\.com", r"checkout\.stripe\.com"], "media": [], "texto": []},
    "Efí (Gerencianet)": {"forte": [r"gerencianet\.com\.br", r"sejaefi\.com\.br", r"(?<![a-z0-9])efipay"],
                          "media": [r"(?<![a-z])(?:gerencianet|efi-?bank|efi-?pay)(?![a-z])"],
                          "texto": [r"\b(?:Gerencianet|Efí Bank|Efí Pay)\b"]},
    "PicPay": {"forte": [r"ecommerce\.picpay\.com", r"appws\.picpay\.com"], "media": [r"(?<![a-z])picpay(?![a-z])"], "texto": [r"\bPicPay\b"]},
    "iPag": {"forte": [r"api\.ipag\.com\.br", r"js\.ipag\.com\.br"], "media": [r"(?<![a-z])ipag(?![a-z])"], "texto": [r"\biPag\b"]},
}
# Domínio do gateway só vale inteiro: "rollingstone.com.br" (a loja) não é "stone.com.br", nem "bitkoin.com.br" é
# a Koin. Os padrões "forte" que são domínio ganham a borda da esquerda.
for _sig in GATEWAYS.values():
    _sig["forte"] = [p if p.startswith("(?") or "\\." not in p or not p[0].isalpha() else r"(?<![a-z0-9-])" + p
                     for p in _sig["forte"]]

# Trechos que a plataforma põe em TODA loja e que não indicam uso do gateway (removidos antes da análise):
#   Nuvemshop: <meta name="nuvempay-logo" …nuvempago@2x.png> aparece até em lojas que usam Stone ou Mercado Pago.
RUIDO_HTML = re.compile(r'<meta\s+name="nuvempay-logo"[^>]*>', re.I)

# Todos os padrões de selo/logo juntos: filtro rápido antes de analisar o contexto de cada imagem.
ANY_MEDIA = re.compile("|".join(f"(?:{p})" for sig in GATEWAYS.values() for p in sig["media"]))

# Namespaces da API REST do WordPress (/wp-json/) registrados por plugins de pagamento.
# Lojas WooCommerce expõem essa lista publicamente — é evidência forte de qual gateway está instalado.
WP_NAMESPACES = {
    "Rede": r"(?:^|[/_-])(?:woo)?rede(?:pro|integration|-?itau)?(?:[/_-]|$)|erede|maxipago",
    "Cielo": r"cielo|braspag",
    "Getnet": r"getnet",
    "Stone": r"(?:^|[/_-])stone(?:[/_-]|$)",
    "Pagar.me": r"pagarme|pagar-me",
    "PagSeguro/PagBank": r"pagseguro|pagbank",
    "Mercado Pago": r"mercadopago|mercado-pago",
    "PayPal": r"ppcp|paypal",
    "Asaas": r"asaas",
    "Iugu": r"iugu",
    "Vindi/Yapay": r"vindi|yapay",
    "Appmax": r"appmax",
    "PagHiper": r"paghiper",
    "EBANX": r"ebanx",
    "Adyen": r"adyen",
    "Safrapay": r"safrapay",
    "Pagaleve (Pix parcelado)": r"pagaleve",
    "InfinitePay": r"infinitepay",
    "Stripe": r"stripe",
    "Efí (Gerencianet)": r"gerencianet|(?:^|[/_-])efi(?:pay|bank)?(?:[/_-]|$)",
    "PicPay": r"picpay",
    "iPag": r"(?:^|[/_-])ipag",
}

# IDs das formas de pagamento ATIVAS no checkout do WooCommerce, lidas na API pública do carrinho
# (/wp-json/wc/store/v1/cart → "payment_methods"), a mesma que o site usa na página do carrinho.
# Ex.: rede_credit, integration_rede_pix, loja5_woo_novo_erede, woo-mercado-pago-pix, woo-pagarme-payments-pix.
WC_PAYMENT_IDS = {
    "Rede": r"(?:^|[_-])e?rede(?:[_-]|$)|erede|maxipago|redecard",
    "Cielo": r"cielo|braspag",
    "Getnet": r"getnet",
    "Stone": r"(?:^|[_-])stone(?:[_-]|$)",
    "Pagar.me": r"pagarme|pagar[_-]me",
    "PagSeguro/PagBank": r"pagseguro|pagbank",
    "Mercado Pago": r"mercado[_-]?pago",
    "PayPal": r"ppcp|paypal",
    "Asaas": r"asaas",
    "Iugu": r"iugu",
    "Vindi/Yapay": r"vindi|yapay",
    "Appmax": r"appmax",
    "PagHiper": r"paghiper",
    "EBANX": r"ebanx",
    "Adyen": r"adyen",
    "Safrapay": r"safrapay",
    "Pagaleve (Pix parcelado)": r"pagaleve",
    "Moip/Wirecard": r"moip|wirecard",
    "Koin": r"(?:^|[_-])koin",
    "Zoop": r"zoop",
    "InfinitePay": r"infinitepay",
    "Stripe": r"stripe",
    "Efí (Gerencianet)": r"gerencianet|(?:^|[_-])efi(?:pay|bank)?(?:[_-]|$)",
    "PicPay": r"picpay",
    "iPag": r"(?:^|[/_-])ipag",
}

# Contextos que tornam um match de "rede" falso positivo.
REDE_FALSE_POSITIVE = re.compile(
    r"rede[s]?[\s_-]*(?:sociai?s|social)|nossa[s]? rede|rede de (?:lojas|parceiros|revend|distrib|farm|supermerc|assist)|"
    r"rede[\s_-]*(?:wifi|wi-fi|lan|ethernet|el[eé]trica|de pesca|de dormir|de prote)|cabo[s]? de rede|"
    r"placa de rede|redeneural|lojasrede|redeloja|switch(?:es|s)? de rede|adaptador(?:es)? de rede|"
    r"roteador|repetidor|rede \d+/\d+|mbps|gigabit|rj-?45|cat ?\d|keystone|tomada|\busb\b|hdmi|bluetooth|wi-?fi|duplex|impressora|lga ?\d+|ddr\d|rede (?:wireless|sem fio|mesh|lan|ethernet)|conector(?:es)? de rede|rack|patch|"
    r"linkedin|instagram|facebook|twitter|youtube|tiktok|whatsapp|pinterest|telegram|share|compartilh|enviar|"
    r"rede[\s_-]?(?:globo|bahia|tv|record|vida|minas|amaz[oô]nica|sul|bandeirantes|clube|gazeta|massa|anhanguera|"
    r"vit[oó]ria|mundial|de computadores)|"
    r"\brede[s]? d[aeo]s?\b|\bem rede\b|\bna rede\b|\bsua rede\b|\bnossa rede\b|rede credenciada|trabalho em rede|"
    r"contato[\s_-]*(?:e[\s_-]*)?rede|atendimento[\s_-]*rede|"
    r"rede[\s_-]*(?:banc[aá]ria|p[uú]blica|de telefonia|de internet|de dados|de telecomunica|de esgoto|de [aá]gua)|"
    r"cabeamento|cabos?[\s_-]+rede",
    re.I,
)

# Outras adquirentes/gateways: "Rede" no meio de uma lista delas ("Cielo, Stone, Rede", "PagarMe, Braspag, eRede…")
# é texto genérico (política de privacidade, artigo), não prova de uso.
OUTRAS_ADQUIRENTES = re.compile(
    r"cielo|stone|getnet|elavon|braspag|safra ?pay|pagar\.?me|mercado ?pago|pagseguro|pagbank|adyen|ebanx|"
    r"global ?payments|first ?data|vero\b|sipag|banrisul|granito",
    re.I,
)

# Nomes de arquivo de produtos de informática/elétrica com "rede" (cabo-de-rede.jpg, placa_rede.png…).
REDE_FP_ARQUIVO = re.compile(
    r"(?:cabos?|cabeamento|placas?|switch(?:es|s)?|adaptador(?:es)?|conector(?:es)?|tomadas?|roteador(?:es)?|"
    r"alicate|testador|crimpador|patch)[\s_-]+(?:de[\s_-]+)?rede",
    re.I,
)

# ---------------------------------------------------------------------------
# Plataformas de e-commerce
# ---------------------------------------------------------------------------
PLATFORMS = {
    "Wbuy": [r"sistemawbuy", r"wbuy\.com\.br", r"wbuy-store"],
    "Tray": [r"tcdn\.com\.br", r"tray\.com\.br", r"traycorp", r"commercesuite\.com\.br"],
    "Nuvemshop": [r"nuvemshop", r"tiendanube", r"mitiendanube"],
    "VTEX": [r"vtexassets\.com", r"vteximg\.com\.br", r"vtexcommercestable", r"\.vtex\.com"],
    "Shopify": [r"cdn\.shopify\.com", r"shopify\.theme", r"myshopify\.com"],
    "WooCommerce": [r"woocommerce", r"wc-ajax"],
    "Loja Integrada": [r"awsli\.com\.br", r"lojaintegrada"],
    "Magazord": [r"magazord"],
    "Bagy": [r"bagy\.com\.br", r"cdn\.bagy"],
    "Yampi": [r"yampi"],
    "iSET": [r"iset\.com\.br", r"cdn\.iset"],
    "Webstore": [r"webstore\.net\.br"],
    "Fastcommerce": [r"fastcommerce"],
    "Irroba": [r"irroba"],
    "Dooca": [r"dooca"],
    "Xtech Commerce": [r"xtechcommerce"],
    "Linx Commerce": [r"linximpulse", r"linxcommerce", r"chaordic"],
    "Magento/Adobe": [r"mage/cookies", r"magento", r"requirejs-config"],
    "OpenCart": [r"route=common/home", r"catalog/view/theme"],
    "PrestaShop": [r"prestashop"],
    "Wix": [r"wixstatic\.com", r"wix\.com"],
    "Loja Virtual (lojavirtual.com.br)": [r"lojavirtual\.com\.br"],
    "Oruc": [r"oruc\.com\.br"],
}

# Plataforma pelo DNS (CNAME do domínio da loja) — funciona até quando o site bloqueia bots.
CNAME_PLATFORMS = {
    "Wbuy": r"sistemawbuy\.com\.br",
    "Nuvemshop": r"lojavirtualnuvem\.com\.br|tiendanube|nuvemshop",
    "VTEX": r"vtex\.com|vtexcommercestable",
    "Tray": r"tcdn\.com\.br|tray\.com\.br|commercesuite",
    "Shopify": r"myshopify\.com|shops\.myshopify",
    "Loja Integrada": r"lojaintegrada|awsli",
    "Wix": r"wixdns\.net",
    "Dooca": r"dooca\.store",
    "Bagy": r"bagy\.com\.br",
    "Magazord": r"magazord",
    "iSET": r"iset\.com\.br",
    "Webstore": r"webstore\.net\.br",
    "Fastcommerce": r"fastcommerce",
    "Irroba": r"irroba",
    "Yampi": r"yampi",
    "Agile E-commerce": r"agileecommerce",
}

# Bloqueios anti-bot: o scraper NÃO tenta contornar; apenas marca o site.
# Marcadores de proteção anti-robô. Sozinhos NÃO provam bloqueio: muitas lojas (ex.: Nuvemshop) carregam o
# Turnstile só no formulário de newsletter, e o Incapsula põe um script no fim da página completa.
ANTIBOT = re.compile(
    r"cf-turnstile|challenges\.cloudflare\.com|cf-browser-verification|__cf_chl_|cf_chl_opt|"
    r"<title>\s*just a moment|attention required! \| cloudflare|wbuy-store-check|"
    r"_incapsula_resource|px-captcha|captcha-delivery\.com|g-recaptcha[^>]+data-size=\"invisible\"[^>]*challenge",
    re.I,
)
# Título de tela de verificação ("Loja X - Verificando acesso...", "Just a moment...", "Um momento…").
DESAFIO_TITULO = re.compile(
    r"just a moment|^\s*um momento|attention required|verificando (?:o )?acesso|checking (?:your |the )?browser|"
    r"verify(?:ing)? (?:that )?you are (?:a )?human|security check|pardon our interruption|request unsuccessful|"
    r"ddos-guard|you have been blocked|are you a robot|verifica[cç][aã]o de seguran[cç]a",
    re.I,
)
_TITULO = re.compile(r"<title[^>]*>([^<]{0,300})", re.I)


def tela_de_verificacao(html: str) -> bool:
    """True quando a página é só a tela "verificando acesso / não sou robô" (a loja em si não veio).

    Página completa da loja com o script do Turnstile num formulário, ou com o _Incapsula_Resource no fim,
    NÃO é bloqueio: o conteúdo veio inteiro e é lido normalmente.
    """
    m = _TITULO.search(html[:300_000])
    titulo = m.group(1) if m else ""
    marcador = ANTIBOT.search(html)
    pequena = len(html) < 60_000 and len(re.findall(r"<a\s", html[:60_000], re.I)) < 15
    if titulo and DESAFIO_TITULO.search(titulo):
        return bool(marcador) or pequena
    return bool(marcador) and pequena


# Quem recusou o robô (serviço de proteção), pela página de recusa e pelos cabeçalhos. Só informa: aparece na
# observação ("recusou o robô (Cloudflare)") e no resumo das falhas. A página vem antes porque um serviço pode
# estar atrás de outro (ex.: PerimeterX atrás da CloudFront).
_PROTECAO_PAGINA = (
    ("PerimeterX", re.compile(r"px-captcha|perimeterx|/px/client|_pxappid", re.I)),
    ("DataDome", re.compile(r"captcha-delivery\.com|datadome", re.I)),
    ("Imperva", re.compile(r"_incapsula_resource|incapsula incident", re.I)),
    ("Sucuri", re.compile(r"sucuri website firewall|cloudproxy@sucuri", re.I)),
    ("Wbuy", re.compile(r"wbuy-store-check", re.I)),
    ("DDoS-Guard", re.compile(r"ddos-guard", re.I)),
    ("Vercel", re.compile(r"vercel security checkpoint", re.I)),
    ("Cloudflare", re.compile(r"challenges\.cloudflare\.com|cdn-cgi/challenge-platform|__cf_chl_|"
                              r"cf-browser-verification|attention required! \| cloudflare", re.I)),
    ("AWS WAF", re.compile(r"awswaf|aws-waf-token", re.I)),
)
_PROTECAO_CABECALHO = (  # (serviço, cabeçalho, trecho do valor; "" = basta o cabeçalho existir)
    ("Cloudflare", "cf-ray", ""), ("Cloudflare", "server", "cloudflare"),
    ("Vercel", "x-vercel-id", ""), ("Vercel", "x-vercel-mitigated", ""), ("Vercel", "server", "vercel"),
    ("Akamai", "server", "akamaighost"), ("Akamai", "akamai-grn", ""),
    ("Sucuri", "x-sucuri-id", ""), ("Imperva", "x-iinfo", ""), ("DataDome", "x-datadome", ""),
    ("AWS WAF", "x-amzn-waf-action", ""), ("Azion", "server", "azion"), ("CloudFront", "server", "cloudfront"),
)


# Intermediários (CDN) que ficam na frente da plataforma da loja: a recusa é da plataforma (ex.: a Tray recusa
# pela Azion). Na observação vale o nome da plataforma, quando ela é conhecida.
SO_INTERMEDIARIO = {"Azion", "CloudFront", "Akamai"}


def protecao(cabecalhos, html: str = "") -> str:
    """Serviço que recusou o robô ("Cloudflare", "Vercel", "PerimeterX"…); "" quando não dá para saber."""
    corpo = (html or "")[:300_000]
    for nome, rx in _PROTECAO_PAGINA:
        if rx.search(corpo):
            return nome
    h = {str(k).lower(): str(v).lower() for k, v in dict(cabecalhos or {}).items()}
    for nome, chave, trecho in _PROTECAO_CABECALHO:
        if chave in h and trecho in h[chave]:
            return nome
    return ""


# Parede de login: a página pede e-mail/senha para seguir (ex.: o carrinho/checkout só abre logado). Não é a
# loja em si nem bloqueio de robô; no modo navegador, com --logar, o programa pausa e VOCÊ entra na janela.
_LOGIN_URL = re.compile(
    r"/(?:login|entrar|acessar|signin|sign-?in|auth|customer/account(?:/login)?|minha-?conta|conta/(?:entrar|login)|"
    r"cliente/(?:login|acesso)|account/login|usuario/login|checkout/(?:login|identif))",
    re.I,
)
_LOGIN_PALAVRAS = re.compile(
    r"fa[cç]a (?:o )?login|fazer login|entrar na (?:sua )?conta|acesse (?:a )?sua conta|acessar (?:a )?sua conta|"
    r"e-?mail e senha|esqueci (?:a |minha )?senha|login de cliente|identifique-se|digite sua senha|"
    r"j[aá] (?:sou|tenho) cadastr|entre com (?:seu|sua) (?:e-?mail|conta|login)|fa[cç]a login para continuar",
    re.I,
)
_CAMPO_SENHA = re.compile(r'<input\b[^>]*\btype\s*=\s*["\']?password\b', re.I)


def tela_de_login(html: str, url: str = "") -> bool:
    """True quando a página é uma parede de login: tem campo de senha e ou está num endereço de login/conta,
    ou traz palavras de login. Conservador (pede campo de senha) para não confundir com um link "Entrar" comum."""
    if not _CAMPO_SENHA.search(html):
        return False
    return bool(_LOGIN_URL.search(url) or _LOGIN_PALAVRAS.search(html[:300_000]))

# Títulos curtos de seção que anunciam os selos de pagamento ("FORMAS DE PAGAMENTO", "Pague com", "Bandeiras"…).
# Uma imagem dentro do bloco desse título está em contexto de pagamento, mesmo que as classes do HTML sejam genéricas.
PAY_HEADING = re.compile(
    r"formas? de pag|meios? de pag|pague com|aceitamos|bandeiras|pagamento seguro|pagamentos?\b|payment|parcele",
    re.I,
)
# Pastas de imagem que indicam selo de pagamento: /img/bandeiras/rede.png, /pagamentos/rede.svg…
PAY_PATH = re.compile(r"pagamento|bandeira|payment|flags?\b|selos?\b|cart[oõ]es|formas?[-_]?de[-_]?pag", re.I)

# Páginas internas que costumam listar formas de pagamento.
PAYMENT_PAGE_HINTS = re.compile(
    r"pagamento|pagar|como-comprar|como_comprar|comocomprar|seguranca|segurança|"
    r"politica|política|duvidas|dúvidas|faq|ajuda|institucional",
    re.I,
)

EMAIL_RE = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
CNPJ_RE = re.compile(r"\b\d{2}\.?\d{3}\.?\d{3}/?\d{4}-?\d{2}\b")
PHONE_RE = re.compile(r"(?:\+?55\s?)?\(?\b[1-9]{2}\)?\s?(?:9\s?)?\d{4}[\s.-]?\d{4}\b")
WHATSAPP_RE = re.compile(r"(?:wa\.me/|api\.whatsapp\.com/send\?phone=|whatsapp\.com/send\?phone=)(\+?\d{10,14})", re.I)
INSTAGRAM_RE = re.compile(r"instagram\.com/([A-Za-z0-9_.]{2,30})", re.I)
