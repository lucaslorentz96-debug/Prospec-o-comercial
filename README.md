# Prospecção de lojas por nicho e gateway de pagamento

Acha lojas virtuais de um nicho (suplementos, pet, moda…) e mostra **qual gateway/adquirente** cada uma usa
(Rede, Cielo, Getnet, Stone, Pagar.me, Mercado Pago…), a **plataforma** e os **contatos** (e-mail, telefone,
WhatsApp, Instagram, CNPJ). O resultado sai numa planilha Excel.

## Como usar (Windows)

1. Instale o Python: https://www.python.org/downloads/ — na instalação **marque "Add python.exe to PATH"**.
2. Baixe esta pasta e dê **dois cliques em `INICIAR.bat`**.
3. Responda as perguntas:
   - **nicho** (ou digite suas palavras, ex.: `racao,petshop`);
   - **gateway** que você procura (ex.: Rede);
   - **de onde vêm as lojas**: busca automática ou uma lista sua (`.txt`, um site por linha);
   - **quantos sites** verificar (Enter = todos).
4. No fim, a planilha abre sozinha. Ela fica em `resultados\<nicho>_<gateway>_<data>\`.

A primeira execução instala as dependências (precisa de internet). Cerca de 60 sites por minuto.

## A planilha

| Aba | O que tem |
|---|---|
| **Rede** (ou o gateway escolhido) | lojas que usam o gateway — verde = confirmado, amarelo = provável |
| **Gateway identificado** | lojas com qualquer gateway detectado (bom para oferecer troca de adquirente) |
| **Verificar manualmente** | sites que bloquearam o robô — abra no navegador e confira |
| **Todos** | tudo o que foi verificado |

A coluna `evidencia_alvo` mostra a prova (ex.: plugin da Rede instalado, "transações processadas pela Rede").

## Bom saber

- Muitas lojas só mostram a adquirente dentro do checkout; nesses casos não dá para descobrir pelo site público.
- O robô respeita `robots.txt` e **não contorna** bloqueios anti-bot. Rodar da sua conexão normal (não de
  servidor em nuvem) reduz bastante os bloqueios.
- `resultados/lojas_wbuy.txt`: 154 lojas na plataforma Wbuy (integração nativa com a Rede) para verificar da sua máquina.
- Para a abordagem comercial, siga a LGPD (legítimo interesse e opção de descadastro).

## Uso avançado (linha de comando)

```bash
python -m prospector.discover crux --nicho suplementos -o sites.txt
```

```bash
python -m prospector.scraper sites.txt --nicho suplementos --alvo Rede --so-lojas -o resultados/varredura
```

```bash
python -m prospector.compilar resultados/varredura.json -o resultados/planilha.xlsx --alvo Rede
```

Opções do scraper: `--alvo`, `--nicho`, `--so-lojas`, `--so-alvo`, `--so-nicho`, `-w` (processos), `--timeout`,
`--proxy http://usuario:senha@host:porta` (proxy próprio/contratado). Outras fontes do `discover`: `tranco`,
`busca` (precisa de chave de API de buscador) e `urlscan`. Nichos e gateways ficam em `prospector/nichos.py` e
`prospector/signatures.py`.
