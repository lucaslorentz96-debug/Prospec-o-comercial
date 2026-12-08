# Prospecção comercial — lojas que usam a Rede (e outras adquirentes)

Ferramenta para encontrar lojas virtuais e identificar **qual adquirente/gateway de pagamento** elas usam
(Rede, Cielo, Getnet, Stone, Pagar.me, PagSeguro, Mercado Pago…), em **qual plataforma** rodam
(Wbuy, Tray, VTEX, Nuvemshop, WooCommerce, Loja Integrada…) e os **contatos públicos** (e-mail, telefone,
WhatsApp, Instagram, CNPJ). Serve para vender serviços para lojistas: antifraude, outra adquirente, ERP, logística etc.

## Instalação

```bash
pip install requests beautifulsoup4 lxml openpyxl
```

## Uso

1. **Gere uma lista de domínios candidatos** (um por linha) — ou use a sua própria lista (CRM, planilha, etc.):

```bash
python -m prospector.discover tranco --sufixo .com.br -o candidatos.txt
```

```bash
URLSCAN_API_KEY=sua_chave python -m prospector.discover urlscan "domain:assets.sistemawbuy.com.br" -o wbuy.txt
```

2. **Varra os sites**:

```bash
python -m prospector.scraper candidatos.txt --so-lojas -w 16 -o resultados/prospeccao
```

Saída: `resultados/prospeccao.csv`, `.xlsx` (linhas verdes = Rede confirmada, amarelas = provável) e `.json`.

Opções úteis: `--so-rede` (só exporta quem tem Rede), `--so-lojas` (não aprofunda sites que não parecem loja),
`--timeout 12`, `-w` (paralelismo).

## Como a Rede é detectada

| Nível | O que conta | Resultado |
|---|---|---|
| forte | domínio/API `userede.com.br`, plugins `woo-rede` / `integration-rede` / `integracao-erede`, gateway **maxiPago** (da Rede) | `usa_rede = sim` |
| média | selo/imagem com `rede`, `e-rede`, `redecard` no `src`/`alt`/`title` dentro de rodapé ou área de pagamento | `usa_rede = sim` |
| fraca | a palavra "Rede"/"e.Rede" no texto perto de "pagamento", "cartão", "parcelamento" | `usa_rede = provavel` |

Falsos positivos comuns ("redes sociais", "cabo de rede", "Rede de lojas", ícones de Instagram/LinkedIn…) são filtrados
em `prospector/signatures.py`, onde também dá para acrescentar novas adquirentes e plataformas.

**Limitação importante:** muitas lojas só mostram a adquirente no checkout (ex.: VTEX, Wbuy). Se o storefront não
exibe selo nem carrega script da Rede, o scraper não tem como saber — nesses casos a coluna `plataforma` ajuda a
priorizar (Wbuy, Tray, iSET, Webstore e Fastcommerce têm integração nativa com a e.Rede).

## Boas práticas embutidas

- Respeita `robots.txt`, lê no máximo 4 páginas por site e espera entre requisições ao mesmo site.
- **Não contorna** proteções anti-bot (Cloudflare Turnstile, captchas): o site fica marcado `bloqueado_antibot`.
  Rodar a partir de uma conexão comum (não de datacenter) costuma reduzir esses bloqueios.
- Coleta só dados públicos de empresas (e-mail/telefone de contato, CNPJ). Para a abordagem comercial, siga a LGPD
  (base legal de legítimo interesse, opção de descadastro) e as regras anti-spam.
