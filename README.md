# Prospecção de lojas por produto, nicho e gateway de pagamento

Acha lojas virtuais que vendem um **produto** (ex.: monitor) ou de um **nicho** (suplementos, pet, moda… ou
qualquer nicho) e mostra **qual gateway/adquirente** cada uma usa (Rede, Cielo, Getnet, Stone, Pagar.me, Mercado
Pago…) e **para qual meio de pagamento**: Pix, cartão de crédito, cartão parcelado (com as condições, ex.: "até
12x sem juros"), débito, boleto e Pix/boleto parcelado. Mostra também a **plataforma** e os **contatos** (e-mail,
telefone, WhatsApp, Instagram, CNPJ). O resultado sai numa planilha Excel.

Funciona para **todos os gateways** (são 28: Rede, Cielo, Getnet, Stone, Pagar.me, PagBank, Mercado Pago, Vindi,
Asaas…). Exemplo: digite **monitor** e aperte Enter na pergunta do gateway. A planilha traz a aba **Resumo**
(quantas lojas usam cada gateway) e **uma aba para cada gateway** com as lojas que vendem monitor e os links dos
produtos. Para um gateway só, digite o nome dele (ex.: **REDE**): a planilha traz a aba **"Rede - monitor"**
(as lojas com Rede que vendem monitor, a prioridade) e a aba **"Rede"** com **todas** as lojas com Rede, as de
monitor primeiro: as outras também são prospects.

## Como usar (Windows)

1. Instale o Python: https://www.python.org/downloads/ — na instalação **marque "Add python.exe to PATH"**.
2. Baixe esta pasta e dê **dois cliques em `INICIAR.bat`**.
3. Responda as perguntas:
   - **como procurar**:
     - **por produto**: digite o que a loja vende (ex.: `monitor`, `filamento PLA 1,75mm 1kg`; vários:
       `monitor, notebook`). Em seguida, se quiser, palavras que costumam estar no **nome dos sites** dessas
       lojas (ex.: para filamento, `3d`): esses sites são verificados primeiro;
     - **por nicho** (suplementos, pet… ou suas palavras, ex.: `racao,petshop`);
     - **todas as lojas**;
     - **ler sozinho os sites que recusaram o robô** numa varredura anterior: o robô tenta de novo, devagar, e
       o navegador lê o resto sem você clicar em nada (veja [Sites que não abrem](#sites-que-não-abrem));
     - **conferir na tela de pagamento** as lojas que só mostram selo, de uma varredura anterior (veja
       [Conferir na tela de pagamento](#conferir-na-tela-de-pagamento-você-navega-o-programa-lê));
     - **Meus dados**: guardar ou mudar os dados que você copia e cola nos cadastros das lojas;
   - **gateway**: só Enter = **todos** (a planilha sai com uma aba para cada gateway); ou digite o número ou o
     nome de um só (ex.: `REDE`, `cielo`, `pagbank`);
   - **de onde vêm as lojas**:
     - **Automática** (recomendado): sites com o nicho no nome **+ lojas e distribuidoras em geral**
       (~19 mil sites com loja, store, shop, distribuidora, atacado… no nome). O nicho de cada uma é confirmado
       pelo **conteúdo** do site: uma distribuidora/atacadista que vende whey e creatina entra em suplementos.
       Sites que só **terminam** em `.shop` ou `.store` (ex.: `premiozone.shop`) ficam para a busca ampla: numa
       amostra, só 6% tinham gateway (contra 38% dos nomes com loja/store/shop), e quase metade estava fora do ar;
     - **Busca ampla**: também sites sem essas palavras no nome (centenas de milhares; você escolhe quantos).
       Os `.shop`/`.store` vêm primeiro. O assistente diz quantos dos sites a ler são **promissores** (loja,
       distribuidora ou o produto no nome, lojas que já usam o gateway) e quantos são os outros sites. Depois de
       algumas buscas, os promissores já foram lidos e entram direto na planilha; o que sobra são os sites menos
       acessados, em que poucos são lojas, e o assistente avisa que loja nova vai aparecer raramente (numa
       varredura real, 1 loja nova com Getnet e perfume em 93 mil sites, em cerca de 8 horas);
     - **Minha lista** (`.txt`, um site por linha);
   - **quantos sites** verificar (os mais acessados vêm primeiro; o tempo estimado aparece na tela). Os sites
     que as varreduras dos últimos 6 meses **já classificaram** não são lidos de novo: entram direto na lista e
     na planilha, com o resultado daquela leitura (a coluna `observacao` diz "lido em 15/12/2026 (varredura
     anterior)"), e o número de sites a verificar conta só os outros. Vale também procurando **outro gateway**:
     cada leitura guarda o que achou de todos os gateways, não só do procurado. Numa busca por **outro
     produto**, a loja já lida só confere o produto (página inicial e busca da loja, ~3x mais rápido). As
     varreduras anteriores são as da pasta `resultados`. Veja abaixo quando um site já lido é lido de novo.
     Digite **0** para não ler nenhum site novo: a planilha sai em segundos só com os já classificados (bom para
     refazer a planilha de uma busca que você já rodou);
   - se quer que o **navegador leia sozinho**, no fim, os sites que recusarem o robô (veja abaixo). Se algum
     pedir a verificação "não sou robô", no fim o assistente pergunta se você quer clicar neles (é opcional).
     Depois, se houver lojas que só mostram o **selo** do gateway, ele pergunta se você quer conferi-las na **tela
     de pagamento** (também opcional; veja abaixo).
4. A planilha é **atualizada a cada 500 sites** (pode abrir durante a varredura) e abre sozinha no fim.
   Ela fica em `resultados\<nicho>_<gateway>_<data>\`. Pode **rolar a janela para cima** para ver as lojas já
   achadas: enquanto você olha lá em cima, a janela não pula para baixo, as lojas novas esperam e a contagem
   aparece na barra de título; ao voltar para o fim, elas aparecem. A varredura não para. (Se você selecionar
   texto com o mouse, o Windows congela a janela até você apertar Esc ou Enter.)
   Na busca por produto com um gateway, a lista mostra **todas as lojas com o gateway**: as que vendem o produto
   vêm com `>>` na frente, as outras sem (`— sem perfume`). As de varreduras anteriores sem o produto ficam numa
   linha só ("… e mais 37 com Getnet de varreduras anteriores, sem perfume: estão na planilha"). A contagem
   embaixo diz quantas são novas: `com perfume e Getnet: 9 (1 nova)`. Se passar **meia hora sem loja nova**,
   aparece uma linha com o que foi lido nesse tempo, para você ver que a varredura segue:
   `… 21:40  30 min sem loja nova para a lista: 6010 sites lidos, 2150 lojas (nenhuma com Getnet)`.
5. **Pode parar quando quiser, sem perder nada.** Feche a janela do programa (**X**) ou aperte **Ctrl+C**: o que já
   foi verificado é salvo na hora, e a planilha com tudo até aquele momento (inclusive as lojas conferidas na
   tela de pagamento) é montada e **abre sozinha** em alguns segundos. Fechar a janela do **navegador** também salva e segue
   direto para a planilha final. Se a planilha antiga estiver aberta no Excel, a nova sai como `..._novo.xlsx`.
   O que aconteceu ao fechar fica anotado em `dados\ultimo_fechamento.txt`.

A primeira execução instala as dependências e baixa a lista de sites (precisa de internet).
Velocidade: cerca de 200 sites por minuto (lojas fora do nicho são checadas só pela página inicial). Os sites já
classificados nos últimos 6 meses não contam: entram na hora.

## Sites já classificados (não são lidos de novo)

Cada leitura fica guardada com a data, o que a loja tem de cada gateway, os meios de pagamento, os nichos em
que ela entra e se o site foi lido por inteiro. Uma varredura nova, com qualquer gateway, usa essa leitura se
ela tiver menos de 6 meses: o site entra na planilha **sem ser lido de novo**, e o tempo vai para os sites
nunca lidos. Na tela, as lojas que vieram de uma leitura anterior aparecem com `[lido em 15/12/2026]`.
Fora do ar, sem página inicial e "não permite robôs" também valem como estão.

Quando falta **só conferir o produto** (a loja já foi lida, mas nunca com esta busca) ou **só o nicho** (nicho
com as suas próprias palavras, que não aparecem no endereço, no título nem na descrição), o programa lê só a
**página inicial** e a busca da própria loja, sem ler a loja inteira de novo: cerca de 3 vezes mais rápido.
Os gateways ficam como na leitura anterior. Na tela aparece `[lido em 15/12/2026; produto conferido agora]`, e
a resposta fica guardada: uma busca futura do mesmo produto nessas lojas não confere de novo. Com "todos os
gateways", toda loja confere o produto; com um gateway só, as que usam esse gateway.

O site é **lido de novo** por inteiro quando a leitura anterior não basta para a busca de agora:

- a leitura falhou (não respondeu a tempo, recusou o robô, erro): esses vão para o **fim da fila**;
- a loja foi lida só pela página inicial (estava fora do nicho daquela varredura) e esta varredura leria as
  outras páginas (sem nicho, ou a loja é do nicho de agora). Essas lojas entram na fila junto com os sites
  nunca lidos, na mesma ordem;
- leituras feitas pela versão anterior do programa, procurando outro gateway, não guardaram a prova dos outros
  gateways: as lojas que têm o gateway de agora são lidas de novo (e vêm primeiro na fila). As outras entram
  direto. Um "confirmado" antigo que só tinha o selo ou o script do gateway entra como "só selo" ou
  "instalado", como na planilha.

No fim, o passe de login não oferece de novo as lojas que você já abriu logado numa varredura anterior e
continuaram só com o selo (abrir de novo daria o mesmo).

O arquivo de cada varredura (`varredura.json`) guarda o que ela leu e, dos reaproveitados, os que entram na
planilha e os que tiveram o produto ou o nicho conferido; os outros continuam no arquivo da varredura em que
foram lidos. Assim, varrer de novo uma lista de
centenas de milhares de sites não copia a lista inteira a cada vez. Se você roda a mesma busca de novo no
mesmo dia (mesma pasta), o arquivo da anterior fica guardado ao lado, como `varredura_<data>_<hora>.json`.
Numa lista enorme, a planilha é refeita a cada 500 sites, mas sem gastar mais de ~5% do tempo salvando.

## Busca por produto (ex.: monitor)

Para cada loja, o robô confere se ela vende o produto, sem baixar o catálogo inteiro:

1. links das páginas que já leu: vitrine, menu ("Monitores"), página de produto;
2. lojas WooCommerce: a busca da própria loja (a mesma que o site usa);
3. o **mapa do site** (`sitemap.xml`), que lista categorias e produtos;
4. sem mapa do site: a caixa de busca da loja, quando o site permite robôs nela.

`monitor` também acha "monitores", "Monitor Gamer LG" e `/monitor-lg-24-ips`. Já "monitoramento" não conta, nem
itens **para** o produto: "suporte para monitor", "luminária p/ monitor", "bicicleta com monitor". Para achar mais
de um produto, separe por vírgula: `monitor, notebook`. Com todos os gateways, o produto é conferido
em todas as lojas. Com um gateway só (ex.: Rede), apenas nas lojas que usam esse gateway, o que deixa a busca
mais rápida.

Com várias palavras (ex.: `filamento PLA 1,75mm 1kg`):

- a vírgula entre números é decimal: `1,75` não separa produtos;
- as palavras principais valem em qualquer ordem e com outras no meio: "Filamento 3D PLA", "PLA Filamento",
  `/filamento-pla-preto`; `de`, `para`, `com` não são exigidos ("cama de casal" acha "Cama Box Casal");
- **medidas não são exigidas** (1,75mm, 1kg, 500ml, 110v, 24"): cada loja escreve de um jeito ("1.75mm",
  "1,75 mm") ou nem põe a medida no nome. A busca vale para quem vende **filamento PLA**; os exemplos na coluna
  `produtos_achados` mostram os produtos achados, com link. "Filamento ABS" ou "Filamento PETG" não contam.

As lojas que já apareceram com gateway identificado em varreduras anteriores (ou com o gateway escolhido) são
verificadas primeiro, depois os sites com o produto no nome (ex.: `lojademonitores.com.br`,
`kryptonfilamentos.com.br`) e as palavras que você deu para o nome dos sites (ex.: `3d` acha `3dlab.com.br`,
`voolt3d.com.br`), e depois as lojas em geral. Vale a pena: há poucos sites com o produto no nome (13 com
"filamento" entre os sites mais acessados do Brasil), e com `3d` são mais de 800. Palavra curta como `3d` só conta
encostada em letras (`3dlab`, não `x83dk9`). As palavras derivadas do produto também contam no nome do site:
**perfume** acha `perfumaria`, `perfumista` e `perfumada` (eram 277 sites com "perfume" no nome; com as perfumarias,
459), **sapato** acha `sapataria`. Sinônimos e outras línguas (`parfum`, `fragrancia`) você digita na pergunta das
palavras do nome.

Colunas novas:

- **`vende_produto`**: `sim` (achou o produto), `provavel` (a palavra aparece no texto, sem link de produto),
  `nao` ou `nao_verificado` (a loja não deixa conferir);
- **`produtos_achados`**: quantos achou e exemplos com link, para clicar e conferir.

A palavra é procurada no nome do produto. Por isso "Monitor de Pressão" ou "Monitor Cardíaco" também contam.
Para tirar esses outros sentidos, ponha `-` na frente das palavras: `monitor -pressao -cardiaco -bebe`. Os exemplos
na planilha mostram o que foi achado.

## Sites que não abrem

No fim de cada etapa, a tela mostra quantos sites não foram lidos e por quê:

| Motivo na tela | O que o programa faz |
|---|---|
| **recusaram o robô** (verificação "não sou robô", erro 403/429) | abre no navegador, sozinho, se você ligou essa opção (veja abaixo). Embaixo, a tela diz de quem foi a recusa: `Cloudflare 700 · Tray 400 · Vercel 120 · sem identificar 421` (o serviço de proteção do site ou a plataforma da loja; a observação de cada site também diz) |
| **fora do ar** (o endereço não existe, o servidor não responde, ex.: Cloudflare 523 ou 409, ou não há página inicial) | nada a fazer: nas próximas varreduras (por 6 meses), esses sites entram como fora do ar sem tentar de novo. Uma falha momentânea do DNS (internet caiu, roteador sobrecarregado) não conta como fora do ar |
| **não responderam a tempo** / **erro no servidor** | 2ª tentativa, mais devagar; se continuar lento, o navegador tenta |
| **certificado de segurança com problema** | usa os certificados do Windows, os mesmos do Edge/Chrome; se ainda falhar, tenta o endereço sem `https` |
| **não permitem robôs** (robots.txt) | respeita; nas próximas varreduras (por 6 meses), entram assim sem tentar de novo |

As etapas, nesta ordem:

1. **Leitura normal.** Muitas lojas Nuvemshop carregam a verificação "não sou robô" só no formulário de
   newsletter, e a página da loja vem inteira. Antes elas iam por engano para "Verificar manualmente". Agora são
   lidas normalmente. Um servidor que não aceita a conexão em 10 segundos, ou que não responde nem o
   `robots.txt`, entra em "não responderam a tempo", e o programa não espera por ele duas vezes.
2. **2ª tentativa, mais devagar.** Sites lentos, com erro no servidor, com limite de velocidade ou que falharam
   no DNS são lidos de novo no fim. Não são repetidos os que a Cloudflare já respondeu que estão fora do ar.
   Com o navegador ligado, quem recusou o robô vai direto para o navegador. Insistir com o robô quase nunca
   adianta: num teste com 400 sites da lista do iPhone, a 2ª tentativa com o robô não recuperou nenhum.
3. **Navegador (opcional).** Os que recusaram o robô ou continuaram lentos abrem no **Edge ou Chrome do seu
   computador**, que trabalha **sozinho**:
   - uma janela abre e lê os sites, **6 ao mesmo tempo** (no assistente), cada um numa aba: página inicial, 1 de
     pagamento e 1 de produto. Você **não precisa clicar em nada** e pode minimizar a janela. Para parar,
     feche a janela do navegador: o que já foi lido fica salvo;
   - a análise é a mesma do robô, inclusive o que o site só mostra depois de rodar o JavaScript;
   - não abre ao mesmo tempo várias lojas do **mesmo servidor** (no máximo 2). Tray, Nuvemshop e Shopify atendem
     milhares de lojas em poucos endereços (numa amostra, 109 de 150 lojas Tray estavam no mesmo endereço), e o
     servidor recusa quem abre muitas de uma vez. Se o servidor de muitas lojas recusar **6 seguidas**, é
     bloqueio do seu IP por excesso de acessos: as lojas dele que faltam ficam para a próxima vez (insistir só
     alonga o bloqueio), e a tela avisa;
   - quando o site mostra "Verificando acesso…", o programa espera a verificação do próprio site (até 15 s).
     Se ela não passa sozinha, o site fica separado e o programa segue com os outros. **No fim**, o assistente
     diz quantos são e pergunta se você quer clicar neles: a janela traz um por vez para a frente, **você clica
     na caixa** e o programa passa sozinho para o próximo (3 abas preparando os seguintes, ~10 s por site). É
     opcional. Para pular um site, aperte Enter na tela do programa; se você não responder duas vezes, ele para
     de pedir;
   - na primeira vez, o programa instala o componente Playwright (~40 MB). Ele usa o Edge/Chrome que você já tem,
     com um perfil separado em `dados\navegador`, sem misturar com suas senhas, abas ou histórico.

   Num teste com 45 sites que recusaram o robô, o navegador leu 12 sozinho e 11 pediram o clique; os outros
   continuaram recusando ou estavam fora do ar. O teste foi feito num servidor de nuvem, que os sites recusam
   mais que um computador de casa. Numa segunda rodada, mais 4 abriram (3 lojas Tray que antes recusavam).

O que o programa **não faz**: disfarçar o robô, clicar no "não sou robô" por você, resolver CAPTCHA, usar serviço
de quebra de CAPTCHA ou trocar de IP para enganar o site. O navegador se apresenta como "controlado por software
de teste". Alguns sites recusam até assim. Nesse caso, abra o site no seu navegador normal.

**Varredura que já terminou** (ex.: 1641 sites recusaram o robô e você não respondeu "s" ao navegador): escolha
**"Ler sozinho (robô devagar + navegador) os sites que recusaram o robô…"** na primeira pergunta do assistente e
depois a varredura. O assistente:

1. conta só os sites que continuam sem leitura (sai o que já foi lido depois, por outra varredura ou pelo
   navegador) e mostra à parte os que só abrem com o seu clique;
2. usa a mesma busca da varredura (gateway, produto), guardada em `busca.json` na pasta dela. Nas varreduras de
   antes desta versão, deduz o gateway e o produto das leituras e só pede para você confirmar;
3. faz o robô tentar de novo, devagar, um site por vez em cada servidor (alguns só recusaram por excesso de
   acessos naquela hora);
4. abre no navegador, sozinho, 6 de cada vez, os que continuam recusando (~10 sites por minuto: 1641 sites
   levam quase 3 horas; pode deixar rodando com a janela minimizada);
5. refaz a planilha da própria varredura com o que foi lido. No fim, pergunta se você quer clicar nos que
   pediram a verificação (opcional).

Rodar de novo outro dia continua de onde parou: os sites já lidos não voltam, e os que pedem o clique só abrem
na rodada de cliques. Funciona também com a planilha de exemplo `resultados/prospeccao_todos_gateways.xlsx`.

## A planilha

Com **todos os gateways** (o padrão):

| Aba | O que tem |
|---|---|
| **Resumo** | quantas lojas usam cada gateway; clique no nome do gateway para abrir a aba dele |
| **Rede**, **Cielo**, **Getnet**, **Mercado Pago**… | uma aba para cada gateway, com as lojas que usam ele. A coluna `uso` diz se é confirmado (verde), instalado (verde-claro), só o selo (azul) ou provável (amarelo). Na busca por produto, só as lojas que vendem o produto; no nicho, só as do nicho |
| **monitor** (o produto) | todas as lojas que vendem o produto, com o gateway de cada uma |
| **conferir monitor** | lojas com gateway que não deixam conferir se vendem o produto |
| **Outros nichos** | lojas com gateway que não são do nicho: prospects extras que a varredura achou |
| **Gateway identificado** | todas as lojas com algum gateway confirmado, instalado ou com selo, numa aba só (as confirmadas primeiro) |
| **Verificar manualmente** | sites que bloquearam o robô e o navegador — clique no site e olhe as formas de pagamento no rodapé |
| **Legenda** | o que significa cada coluna e cada rótulo |

Escolhendo **um gateway só** (ex.: Rede), as abas principais viram **Rede - monitor** (as lojas com Rede que
vendem monitor) e **Rede** (todas as lojas com Rede, as de monitor primeiro, depois as que não deixaram conferir,
depois as outras), ou **Rede - suplementos** e **Rede - outros nichos**. As colunas `usa_alvo` e `evidencia_alvo`
mostram a prova daquele gateway, com o endereço da página.

### "confirmado", "instalado", "selo" e "provável"

São quatro níveis de certeza (na coluna `gateways`, na coluna `uso` das abas de gateway e no `usa_alvo`). A coluna
`evidencia_alvo` começa pela prova que deu o nível.

- **confirmado** (`usa_alvo` = `sim`, verde) — o gateway está **ativo** na loja. Ele aparece na lista de formas
  de pagamento que a própria plataforma monta com a configuração da loja (a mesma do checkout):
  - WooCommerce: a API pública do carrinho;
  - Nuvemshop: a janela de meios de pagamento do produto e a configuração de pagamento que vem junto de cada
    produto da vitrine (página inicial, categorias);
  - Tray: a tabela "Formas de pagamento" do produto e os ícones de pagamento que a Tray gera das formas ativas
    (ex.: "Pix - Vindi");
  - Irroba: o simulador "Mais formas de pagamento" do produto;
  - Shopify: `shopifyPaymentsEnabled: true` e o botão do PayPal ligado na loja;
  - VTEX e outras: a configuração de pagamento da página (ex.: `PaymentSystemName`), quando ela cita 1 ou 2
    gateways (uma lista com 3 ou mais é tudo o que a plataforma aceita, não o que a loja usa).

  O link ou formulário que manda o pagamento para o gateway também confirma (ex.: preferência do Mercado Pago,
  `pagseguro.uol.com.br/v2/checkout/payment.html`).
- **instalado** (`usa_alvo` = `instalado`, verde-claro) — o site **carrega** o sistema do gateway: script ou SDK
  (ex.: `sdk.mercadopago.com/js/v2`, `assets.pagar.me`), app, plugin (`woo-rede`, `woo-mercado-pago`…) ou módulo
  Magento (ex.: a rota `pagaleve/checkout/approve`). Mas a loja não mostra a lista de formas de pagamento ativas
  para conferir. Quase sempre é o gateway em uso, mas pode ser um app instalado e desligado. Exemplo real: várias
  lojas Nuvemshop carregam o app do Asaas e cobram com o Mercado Pago ou o Nuvem Pago. Quando a lista aparece e
  não tem o gateway, ele desce para "provável".
- **selo** (`usa_alvo` = `selo`, azul) — a loja **mostra o logo/selo** do gateway na área "Formas de pagamento"
  (como no rodapé da windistribuidora), põe o banner oficial dele (ex.: o do PagSeguro) ou escreve "transações
  processadas pela Cielo". É o que a loja diz, mas o selo pode estar lá sem o gateway em uso (tema antigo, selo de
  enfeite). Exemplo real: a capas25atacado (Tray) mostra os selos da Cielo e do Mercado Pago, mas a tabela de
  pagamento dela só tem Pix e boleto pela Vindi: sai **Vindi/Yapay (confirmado); Cielo (selo); Mercado Pago
  (selo)**.
- **provável** (`usa_alvo` = `provavel`, amarelo) — indício que vale conferir:
  - o nome do gateway no texto perto de palavras de pagamento;
  - o nome só citado no código do site, sem carregar nada do gateway ("o código do site cita…");
  - app ou plugin instalado que não aparece entre as formas de pagamento ativas (está desligado ou só sobrou
    instalado).

**O que não é prova.** Só valem as partes técnicas da página que carregam algo ou mandam o pagamento. Estes casos
reais davam "confirmado" antes e hoje não contam:

- aviso de pré-conexão ao navegador (`dns-prefetch`, `preconnect`): as lojas Yampi e Dooca pré-conectam no Mercado
  Pago em todas as lojas, usem ou não;
- listas de domínios: o OpenCart lista 20 gateways entre os "sites a ignorar" da estatística (o Matomo também), e
  o SDK do Facebook traz uma lista de domínios permitidos;
- modelos de página guardados como texto: uma plataforma traz no código de toda loja o modelo de pagamento de cada
  gateway (PayPal, Mercado Pago, Pagar.me…), use ou não;
- a lista de ícones do rodapé (ex.: VTEX): é selo, não configuração;
- os módulos de pagamento que já vêm com o Magento (o do PayPal e o Adobe Payment Services, que também é do
  PayPal);
- o nome dentro de imagem ou fonte embutida (base64), em textos, traduções e rotas do tema, e o nome da própria loja
  (rollingstone.com.br não é a Stone);
- link para a página comercial ou de documentação do gateway (ex.: `cielo.com.br/e-commerce/`) e logo hospedado no
  site dele;
- a política de privacidade de vários supermercados, que lista "PagarMe, MercadoPago, Cielo, GetNet, eRede,
  SafraPay": é só uma lista e não diz qual eles usam.

**Por que o robô não entra no checkout sozinho?** Ele não cria conta nem preenche dados de ninguém. A tela de
pagamento da maioria das plataformas só aparece depois de e-mail, CPF e endereço, e o carrinho e o checkout
costumam ser proibidos para robôs no `robots.txt` (na Tray, por exemplo). O robô lê a lista de formas de pagamento
que a plataforma já mostra a qualquer visitante, que é a mesma configuração do checkout. Onde ela não aparece,
fica o selo.

**Confirmar as lojas de selo:** veja [Conferir na tela de pagamento](#conferir-na-tela-de-pagamento-você-navega-o-programa-lê),
logo abaixo.

Leituras antigas chamavam de "confirmado" também o selo (antes dos três níveis) e o script ou plugin (antes dos
quatro níveis). Ao juntar arquivos antigos, o gateway-alvo é corrigido pela evidência guardada: só selo → "selo";
script, plugin ou endereço do gateway → "instalado". O "(confirmado)" de outros gateways nesses arquivos pode ser
só instalado ou selo: releia as lojas para separar.

### Conferir na tela de pagamento (você navega, o programa lê)

Tem gateway que só aparece no fim da compra. Na patoloco.com.br, por exemplo, o site mostra só o selo do
Mercado Pago, e o **PayPal** aparece apenas na tela "Escolha a forma de pagamento", depois do login. Para essas
lojas, no fim da varredura (ou pela opção do menu, para uma varredura anterior), o assistente oferece conferir
uma por uma na **tela de pagamento**:

1. A janela do navegador abre a loja. Você põe **qualquer produto no carrinho** e segue até a **forma de
   pagamento**, **sem finalizar** (o produto fica no carrinho da loja; não é pedido).
2. Se a loja pedir **login ou cadastro**, você faz ali mesmo. Para não digitar tudo de novo em cada loja, a
   janela **Meus dados** fica do lado: um clique num dado (nome, e-mail, celular, CPF, CEP, endereço…) copia; na
   loja, clique no campo e aperte **Ctrl+V**. O CPF, o celular e o CEP são copiados só com os números.
3. Quando a tela de pagamento aparece, o programa **lê as opções sozinho** e abre a **próxima loja**. Com a
   patoloco, ele anota `Mercado Pago (confirmado); PayPal (confirmado)`, e nas colunas por meio,
   `cartao_credito: Mercado Pago; PayPal` e `outros_meios: Mercado Pago` (a carteira dele). Se **todas** as opções
   dizem o gateway, quem só tinha selo e não está na tela cai para "provável".
4. Se as opções **não dizem o gateway** (só "Cartão de crédito", "Pix", "Boleto"), o programa avisa. Você pode
   clicar na opção de cartão (às vezes o formulário mostra de quem é); em 1 minuto ele segue sozinho. A loja fica
   anotada como conferida e não é oferecida de novo.

Enquanto você navega na sua aba, **outra aba do programa lê a loja** (e já vai lendo a próxima): você não
espera a leitura. **Enter** (na janela do programa) pula a loja. O **login fica guardado** no perfil do navegador
(`dados/navegador`): da próxima vez, a loja não pede de novo. Pode fechar a janela do navegador ou do programa
quando quiser: cada loja conferida já está salva e entra na planilha.

**O que o programa não faz:** não clica, não preenche e não finaliza nada na loja. Não cria conta e não entra
sozinho em lugar nenhum: quem faz tudo é você, na janela. **A senha não fica guardada** (você digita). Os seus
dados ficam **só neste computador**, em `dados\meus_dados.json`, e o programa tira deles o que anota das lojas
(o seu nome ou e-mail no topo da página logada não vira o contato da loja na planilha).

Linha de comando: `python -m prospector.navegador varredura.json --pagamento` (as lojas só com selo do arquivo) e
`python -m prospector.meus_dados` (guardar ou mudar os seus dados).

### Qual gateway faz o Pix, o cartão, o parcelado…

Cada meio tem sua coluna: `pix`, `cartao_credito`, `cartao_parcelado`, `cartao_debito`, `boleto`,
`parcelado_sem_cartao` (Pix/boleto parcelado) e `outros_meios` (PayPal, transferência…). Exemplo:

| site | pix | cartao_credito | cartao_parcelado | boleto |
|---|---|---|---|---|
| shoplaverti.com.br | Mercado Pago | Rede | Rede — até 4x sem juros | |
| lojascasadocolono.com.br | Stone | iPag | iPag — até 12x sem juros | |
| lojahospitalar.com.br | Mercado Pago | adquirente própria (provável) | … — até 6x sem juros | Mercado Pago |

- **sem marca** = visto na própria loja:
  - WooCommerce: formas de pagamento ativas no checkout (ex.: `rede_credit`, `woo-mercado-pago-pix`);
  - Nuvemshop: a janela "meios de pagamento" da página de produto, com uma aba por gateway. Atenção: a janela
    mostra **tudo** o que cada app instalado sabe fazer, mas o checkout da Nuvemshop aceita **um gateway só por
    forma de pagamento** (cartão, Pix, boleto), e o **Nuvem Pago fica com as formas que ele faz**. Os outros ficam
    com o que sobra ou aparecem como opção externa, "(checkout)". O Asaas, que só funciona dentro da loja, nem
    aparece nessas formas. Exemplo real (tjatacadao.com.br): a janela tem as abas Nuvem Pago (cartão e Pix) e
    ASAAS (boleto, cartão e Pix); no checkout, cartão e Pix são do Nuvem Pago e só o **boleto** é do Asaas. A
    planilha mostra assim, e um app que fica sem nenhuma forma de pagamento sai como "instalado";
  - Tray: a tabela "Formas de pagamento" do produto e os selos "Pix - Vindi", "Cartão de Crédito - Mercado Pago".
- **(checkout)** = o cliente vai para a página do gateway e escolhe lá (ex.: Checkout Pro do Mercado Pago).
- **(provável)** = deduzido. Exemplos: o site diz "Pix via Mercado Pago"; a Rede aparece no site e é adquirente
  de cartão; ou a loja só tem um gateway.
- **adquirente própria** = na Tray, bandeiras de cartão sem gateway no nome: a loja contratou uma adquirente
  direto (Rede, Cielo, Getnet…). É um bom sinal para quem vende adquirência.
- **vazio** = o site não mostra (muitas lojas só revelam isso dentro do checkout).

### Por que um site tem 2 ou mais gateways?

É normal. Muitas lojas usam:

- um adquirente para cartão (Rede, Cielo, Getnet);
- outro para Pix e boleto (Mercado Pago, PagBank, Asaas);
- e ainda botão PayPal ou Pix parcelado (Pagaleve).

Plataformas como Tray e Nuvemshop também oferecem o próprio meio de pagamento, e plugins antigos podem continuar
instalados: aparecem como "provável" quando a lista de formas ativas mostra que estão desligados, ou como
"instalado" quando não dá para ver a lista.

## Bom saber

- **Lojas Wbuy** (ex.: windistribuidora.com) mostram a qualquer robô a tela "Verificando acesso à loja…". Com o
  navegador ligado, elas ficam para a rodada de cliques no fim: você clica na verificação e o programa lê a
  loja. Sem isso, elas vão para **Verificar manualmente**. As plataformas com integração nativa com a Rede (Wbuy, Tray, iSET, Webstore, Fastcommerce) vêm
  primeiro nessa aba.
- Adquirentes como Rede, Cielo e Getnet são minoria nas lojas virtuais: a maioria usa intermediadores (Mercado
  Pago, PagBank, Pagar.me, Vindi…). Para achar mais lojas com um adquirente, verifique **mais sites** (opção
  automática completa ou busca ampla).
- Muitas lojas só mostram a adquirente dentro do checkout; quando não há sinal público, não dá para descobrir.
- O robô respeita `robots.txt` e lê no máximo 5 páginas por loja: a inicial, páginas de pagamento ou
  institucionais e 1 produto. Também consulta o que o próprio site já usa: nas lojas WordPress, `/wp-json/` e o
  carrinho vazio; na Tray, a tabela "Formas de pagamento" do produto; na busca por produto, o mapa do site.
  Rodar da sua conexão normal (não de servidor em nuvem) reduz os bloqueios.
- Para a abordagem comercial, siga a LGPD (legítimo interesse e opção de descadastro).

## Resultados já prontos (varreduras de exemplo)

| Arquivo | O que tem |
|---|---|
| `resultados/prospeccao_todos_gateways.xlsx` | todas as varreduras feitas até agora (~12,6 mil sites; ~4,7 mil com gateway identificado): Resumo + uma aba para cada gateway, com o gateway de cada meio (Pix, cartão, parcelado, boleto…) |
| `resultados/suplementos_todos_gateways.xlsx` | suplementos + distribuidoras/atacados (2.858 sites verificados), uma aba para cada gateway |
| `resultados/lojas_por_gateway.csv` | uma linha por loja e gateway: filtre a coluna `gateway` (ex.: Rede, Cielo, Getnet) |
| `resultados/exemplo_monitor_todos_gateways.xlsx` | exemplo da busca por produto: lojas que vendem monitor, uma aba para cada gateway (busca com `-` para tirar monitor de pressão, cardíaco, de áudio, de bebê…; a lista completa está na Legenda) |
| `resultados/lojas_wbuy.txt` | lojas na plataforma Wbuy para conferir no navegador |

Essas planilhas são de **antes dos níveis de certeza**: nelas, "confirmado" ainda inclui o selo e o script. Numa
releitura de 204 dessas lojas com três níveis, dos 212 gateways "confirmados", 70% continuaram confirmados, 22% eram
só selo e 8% eram só citação (lista na política de privacidade, ícones no CSS da plataforma, link para o site do
gateway, Shopify Payments desligado) ou a loja mudou. Depois, numa releitura de 470 lojas com os quatro níveis, dos
450 gateways que os três níveis chamavam de "confirmado": 62% continuaram confirmados (o gateway está na lista de
formas de pagamento da loja), 14% passaram a "instalado" (script, plugin ou módulo carregado, sem prova de que
cobra), 5% a "provável", 1% a "selo", e 18% sumiram por serem falsos positivos (listas de domínios do OpenCart e do
Matomo, pré-conexão da Yampi, modelos HTML da plataforma, texto em base64, logo). Outros 8 passaram a confirmados
(ícones de pagamento da Tray, vitrine da Nuvemshop, configuração da VTEX). Para ter os quatro níveis, releia as
lojas.

Nessas varreduras apareceram 26 gateways. Lojas por gateway (confirmado + provável): Mercado Pago 1.704,
Nuvem Pago 1.498, Vindi/Yapay 1.021, PagSeguro/PagBank 421, Pagar.me 379, PayPal 294, Appmax 139, Pagaleve 139,
Asaas 85, Cielo 84, Stone 60, PagHiper 58, PicPay 46, Rede 40, InfinitePay 37, Getnet 27 e outros 10 com menos lojas.
A aba **Resumo** de cada planilha traz a conta completa.

## Uso avançado (linha de comando)

```bash
python -m prospector.discover crux --nicho suplementos -o sites.txt
```

```bash
python -m prospector.discover crux --nicho suplementos --amplo --limite 50000 -o sites_amplo.txt
```

```bash
python -m prospector.scraper sites.txt --nicho suplementos --so-lojas -o resultados/varredura
```

```bash
python -m prospector.scraper sites.txt --produto monitor --so-lojas --navegador -o resultados/monitor
```

```bash
python -m prospector.scraper sites.txt --produto monitor --alvo Cielo --so-lojas -o resultados/monitor_cielo
```

```bash
python -m prospector.navegador resultados/prospeccao_todos_gateways.xlsx -o resultados/bloqueados
```

```bash
python -m prospector.navegador resultados/x/varredura.json --sozinho --alvo Getnet --produto perfume -o resultados/x/navegador_1
```

```bash
python -m prospector.compilar resultados/varredura.json -o resultados/planilha.xlsx --nicho suplementos
```

```bash
python tests/test_deteccao.py
```

- **`discover crux`**: sem `--nicho` lista lojas de qualquer nicho; `--amplo` inclui os demais sites;
  `--meses 2` junta os meses mais recentes da lista; a lista baixada fica em `dados/`.
- **`scraper`**: `--alvo` (padrão `todos`; ou um gateway, ex.: `Rede`), `--nicho`, `--produto`,
  `--produto-quando alvo|todos`, `--so-lojas`, `--so-alvo`, `--so-nicho`, `-w` (processos), `--timeout`,
  `--formatos csv,xlsx,json`, `--sem-repetir` (sem 2ª tentativa), `--navegador`, `--navegador-oculto`,
  `--navegador-espera 90` (`0` = sozinho, sem pedir clique; o assistente usa assim), `--navegador-abas 4`,
  `--proxy http://usuario:senha@host:porta` (proxy próprio/contratado),
  `--reaproveitar [DIAS]` (sites já classificados nas varreduras dos últimos DIAS dias, padrão 180, das pastas
  de `resultados/` entram na saída sem ler de novo; o assistente faz isso sempre).
- **`navegador`**: reabre os bloqueados de um `.json`, de uma planilha (aba "Verificar manualmente") ou de uma
  lista `.txt`; `--sozinho` (o robô tenta de novo, devagar, e o navegador lê o resto sem pedir clique, 6 abas),
  `--clique` (só os que pediram a verificação "não sou robô": você clica), `--pagamento` (as lojas só com selo,
  uma por vez: você vai até a tela de pagamento e o programa lê as opções; abre a janela Meus dados), `--alvo`,
  `--oculto`, `--espera` (`0` = não pede clique), `--abas`, `--limite`, `--canal msedge|chrome`, `--produto`.
- **`meus_dados`**: guarda os dados que você copia e cola nos cadastros das lojas (`--janela` abre a janela de
  copiar). Ficam só em `dados/meus_dados.json`; senha não.
- **`compilar`**: sem `--alvo`, cria o Resumo e uma aba para cada gateway; com `--alvo Rede`, as abas
  "Rede - …"; `--nicho` separa "do nicho" e "outros nichos"; `--produto` separa quem vende o produto (com
  `--alvo`, a aba do gateway continua com todas as lojas dele, as do produto primeiro);
  `--nomes-site 3d` põe em "Verificar manualmente" os sites bloqueados com essa palavra no nome;
  `--so-alvo` deixa só as abas principais e "Verificar manualmente".
- **Outras fontes do `discover`**: `tranco`, `busca` (precisa de chave de API de buscador) e `urlscan`.
- **Onde editar**: nichos e palavras ficam em `prospector/nichos.py`; gateways e assinaturas, em
  `prospector/signatures.py`; a separação por meio de pagamento (Pix, cartão, parcelas…), em
  `prospector/meios.py`; a busca por produto, em `prospector/produto.py`; o modo navegador, em
  `prospector/navegador.py`.
