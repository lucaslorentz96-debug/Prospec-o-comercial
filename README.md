# Prospecção comercial — lojas por nicho e por gateway de pagamento

Ferramenta para **achar lojas virtuais de qualquer nicho** (suplementos, pet, moda, cosméticos…) e identificar
**qual adquirente/gateway de pagamento** elas usam (Rede, Cielo, Getnet, Stone, Pagar.me, PagSeguro, Mercado Pago,
Nuvem Pago, Vindi…), em **qual plataforma** rodam (Wbuy, Tray, VTEX, Nuvemshop, Shopify, WooCommerce…) e os
**contatos públicos** (e-mail, telefone, WhatsApp, Instagram, CNPJ).

Serve para vender serviços para lojistas: antifraude, outra adquirente, ERP, logística etc.

## Instalação

```bash
pip install -r requirements.txt
```

## Uso rápido (exemplo: suplementos que usam a Rede)

1. **Descobrir lojas do nicho** — a fonte `crux` usa a lista pública dos ~1 milhão de sites mais acessados no Brasil
   (Chrome UX Report) e filtra pelo nome do domínio. Grátis e sem chave:

```bash
python -m prospector.discover crux --nicho suplementos -o suplementos.txt
```

2. **Varrer as lojas**:

```bash
python -m prospector.scraper suplementos.txt --nicho suplementos --alvo Rede -o resultados/suplementos
```

Saída: `resultados/suplementos.csv`, `.xlsx` (verde = usa o gateway-alvo, amarelo = provável) e `.json`.
A coluna `gateways` mostra **todos** os gateways detectados, não só o alvo.

### Outros nichos e gateways

Nichos prontos (em `prospector/nichos.py`): `suplementos`, `cosmeticos`, `moda`, `calcados`, `pet`, `eletronicos`,
`casa`, `autopecas`, `farmacia`, `bebidas`, `esportes`, `infantil`, `joias`, `materiais_construcao`,
`atacado_distribuidora`. Ou use palavras livres:

```bash
python -m prospector.discover crux --nicho "racao,petshop,aquario" -o pet.txt
```

```bash
python -m prospector.scraper pet.txt --nicho "racao,petshop,aquario" --alvo Cielo --so-alvo -o resultados/pet_cielo
```

`--alvo` aceita qualquer gateway de `prospector/signatures.py` (Rede, Cielo, Getnet, Stone, Pagar.me,
PagSeguro/PagBank, Mercado Pago, Nuvem Pago, Vindi/Yapay, Appmax…).

### Outras fontes de descoberta

| Fonte | Comando | Observação |
|---|---|---|
| CrUX (recomendada) | `discover crux --nicho X` | sites acessados no Brasil; pega lojas pequenas |
| Tranco | `discover tranco --nicho X` | top 1M mundial; poucos sites .com.br |
| Buscador | `discover busca --nicho X --cidades` | precisa `BRAVE_API_KEY`, `SERPAPI_KEY` ou `GOOGLE_API_KEY`+`GOOGLE_CSE_ID` |
| urlscan.io | `discover urlscan "domain:assets.sistemawbuy.com.br"` | lojas de uma plataforma; use `URLSCAN_API_KEY` |
| Sua lista | qualquer `.txt` com um domínio por linha | CRM, planilha, lista de feira etc. |

### Opções do scraper

`--alvo GATEWAY` · `--nicho NICHO` · `--so-lojas` (só aprofunda o que parece loja) · `--so-alvo` (exporta só quem usa
o alvo) · `--so-nicho` · `-w 16` (processos paralelos) · `--timeout 12` · `--proxy http://usuario:senha@host:porta`
(proxy próprio/contratado; a variável `HTTPS_PROXY` também funciona).

> Evite proxies gratuitos/públicos: costumam registrar ou alterar o tráfego e muitos são máquinas abertas sem
> autorização do dono. A ferramenta não faz rotação de IP para driblar bloqueios — sites com desafio anti-bot ficam
> marcados como `bloqueado_antibot` para você checar manualmente.

## Como a detecção funciona

Por site: página inicial + até 3 páginas de pagamento/institucionais + 1 página de produto + `/wp-json/` (WordPress).

| Nível | O que conta | Resultado |
|---|---|---|
| forte | domínio de API (`userede.com.br`), plugins (`woo-rede`, namespaces `redeIntegration`/`woorede` no `/wp-json/`), gateway **maxiPago** (da Rede), scripts do gateway | `usa_alvo = sim` |
| média | selo/imagem do gateway (nome do arquivo, `alt` curto ou classe) em área de pagamento | `usa_alvo = sim` |
| fraca | nome do gateway no texto perto de "pagamento", "cartão", "parcelamento" | `usa_alvo = provavel` |

Falsos positivos comuns ("redes sociais", "cabo de rede", "Rede de lojas", "Rede Bahia", ícones de compartilhar…)
são filtrados em `prospector/signatures.py`, onde também dá para acrescentar gateways e plataformas.

**Limitação:** muitas lojas só mostram a adquirente dentro do checkout (com carrinho e login). Se o site não exibe
selo, não carrega script e não expõe plugin, o scraper não tem como saber — a coluna `plataforma` ajuda a priorizar
(ex.: Wbuy, Tray, iSET, Webstore e Fastcommerce têm integração nativa com a e.Rede).

## Boas práticas embutidas

- Respeita `robots.txt`, lê poucas páginas por site e espera entre requisições ao mesmo site.
- **Não contorna** proteções anti-bot (Cloudflare Turnstile, captchas): o site fica marcado `bloqueado_antibot`.
  Rodar de uma conexão comum (não de datacenter) costuma reduzir esses bloqueios.
- Coleta só dados públicos de empresas. Para a abordagem comercial, siga a LGPD (legítimo interesse,
  opção de descadastro) e as regras anti-spam.
