# Prospecção de lojas por nicho e gateway de pagamento

Acha lojas virtuais de um nicho (suplementos, pet, moda… ou qualquer nicho) e mostra **qual gateway/adquirente**
cada uma usa (Rede, Cielo, Getnet, Stone, Pagar.me, Mercado Pago…), a **plataforma** e os **contatos** (e-mail,
telefone, WhatsApp, Instagram, CNPJ). O resultado sai numa planilha Excel.

## Como usar (Windows)

1. Instale o Python: https://www.python.org/downloads/ — na instalação **marque "Add python.exe to PATH"**.
2. Baixe esta pasta e dê **dois cliques em `INICIAR.bat`**.
3. Responda as perguntas:
   - **nicho** (ou "qualquer nicho", ou digite suas palavras, ex.: `racao,petshop`);
   - **gateway** que você procura (ex.: Rede);
   - **de onde vêm as lojas**:
     - **Automática** (recomendado): sites com o nicho no nome **+ lojas e distribuidoras em geral**
       (~25 mil sites com loja, store, shop, distribuidora, atacado… no nome). O nicho de cada uma é confirmado
       pelo **conteúdo** do site: uma distribuidora/atacadista que vende whey e creatina entra em suplementos;
     - **Busca ampla**: também sites sem essas palavras no nome (centenas de milhares; você escolhe quantos);
     - **Minha lista** (`.txt`, um site por linha);
   - **quantos sites** verificar (os mais acessados vêm primeiro; o tempo estimado aparece na tela).
4. A planilha é **atualizada a cada 500 sites** (pode abrir durante a varredura) e abre sozinha no fim.
   Ela fica em `resultados\<nicho>_<gateway>_<data>\`.

A primeira execução instala as dependências e baixa a lista de sites (precisa de internet).
Velocidade: cerca de 200 sites por minuto (lojas fora do nicho são checadas só pela página inicial).

## A planilha

| Aba | O que tem |
|---|---|
| **Rede - suplementos** (gateway - nicho) | lojas do nicho que usam o gateway — verde = sim, amarelo = provável |
| **Rede - outros nichos** | lojas com o gateway que não são do nicho: prospects extras que a varredura achou |
| **Verificar manualmente** | sites que bloqueiam robôs — clique no site e olhe as formas de pagamento no rodapé |
| **Legenda** | o que significa cada coluna e cada rótulo |

### "sim" e "provável" (antes: forte / média / fraca)

- **sim / confirmado** — achamos prova técnica ou visual:
  - a Rede é **forma de pagamento ativa no checkout** (lojas WooCommerce: lido na API pública do carrinho);
  - plugin ou script da Rede no site (ex.: `woo-rede`, `loja5-woo-novo-erede`, API `userede.com.br`);
  - **logo da Rede na área "Formas de pagamento"** (como no rodapé da windistribuidora);
  - frase explícita ("transações processadas pela Rede").
- **provável** — indício que vale conferir:
  - o nome "Rede" no texto perto de palavras de pagamento;
  - plugin da Rede instalado, mas que não aparece entre as formas de pagamento ativas (pode estar desativado).

A coluna `evidencia_alvo` mostra a prova, com o endereço da página.

### Por que um site tem 2 ou mais gateways?

É normal. Muitas lojas usam:

- um adquirente para cartão (Rede, Cielo, Getnet);
- outro para Pix e boleto (Mercado Pago, PagBank, Asaas);
- e ainda botão PayPal ou Pix parcelado (Pagaleve).

Plataformas como Tray e Nuvemshop também oferecem o próprio meio de pagamento, e plugins antigos podem continuar
instalados (aparecem como "provável").

## Bom saber

- **Lojas Wbuy** (ex.: windistribuidora.com) mostram a qualquer robô a tela "Verificando acesso à loja…", e o
  programa **não contorna** essa proteção. Elas vão para **Verificar manualmente** (as plataformas com
  integração nativa com a Rede — Wbuy, Tray, iSET, Webstore, Fastcommerce — vêm primeiro). Basta abrir no
  navegador e olhar o rodapé.
- A Rede é minoria nas lojas virtuais: a maioria usa intermediadores (Mercado Pago, PagBank, Pagar.me…).
  Para achar mais lojas com Rede, verifique **mais sites** (opção automática completa ou busca ampla).
- Muitas lojas só mostram a adquirente dentro do checkout; quando não há sinal público, não dá para descobrir.
- O robô respeita `robots.txt`, lê no máximo 4 páginas por loja e, em lojas WordPress, só as APIs públicas que o
  próprio site usa (`/wp-json/` e o carrinho vazio). Rodar da sua conexão normal (não de servidor em nuvem)
  reduz os bloqueios.
- Para a abordagem comercial, siga a LGPD (legítimo interesse e opção de descadastro).

## Resultados já prontos (varreduras de exemplo)

| Arquivo | O que tem |
|---|---|
| `resultados/suplementos_rede.xlsx` | suplementos + distribuidoras/atacados (2.858 sites verificados) |
| `resultados/prospeccao_rede.xlsx` | todas as varreduras feitas até agora (~12 mil sites), com todos os gateways |
| `resultados/lojas_com_rede.csv` | só as lojas com Rede (sim e provável) |
| `resultados/lojas_wbuy.txt` | lojas na plataforma Wbuy para conferir no navegador |

## Uso avançado (linha de comando)

```bash
python -m prospector.discover crux --nicho suplementos -o sites.txt
```

```bash
python -m prospector.discover crux --nicho suplementos --amplo --limite 50000 -o sites_amplo.txt
```

```bash
python -m prospector.scraper sites.txt --nicho suplementos --alvo Rede --so-lojas -o resultados/varredura
```

```bash
python -m prospector.compilar resultados/varredura.json -o resultados/planilha.xlsx --alvo Rede --nicho suplementos
```

```bash
python tests/test_deteccao.py
```

- **`discover crux`**: sem `--nicho` lista lojas de qualquer nicho; `--amplo` inclui os demais sites;
  `--meses 2` junta os meses mais recentes da lista; a lista baixada fica em `dados/`.
- **`scraper`**: `--alvo`, `--nicho`, `--so-lojas`, `--so-alvo`, `--so-nicho`, `-w` (processos), `--timeout`,
  `--formatos csv,xlsx,json`, `--proxy http://usuario:senha@host:porta` (proxy próprio/contratado).
- **`compilar`**: `--nicho` separa "do nicho" e "outros nichos"; `--so-alvo` deixa só as abas do gateway.
- **Outras fontes do `discover`**: `tranco`, `busca` (precisa de chave de API de buscador) e `urlscan`.
- **Onde editar**: nichos e palavras ficam em `prospector/nichos.py`; gateways e assinaturas, em
  `prospector/signatures.py`.
