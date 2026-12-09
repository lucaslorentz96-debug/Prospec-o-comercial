"""Prospecção de lojas virtuais: gateway de pagamento de cada meio, nicho e produto."""
import warnings

# Alguns endereços respondem um arquivo XML (feed, sitemap, erro de CDN) em vez de uma página. O aviso do
# BeautifulSoup sobre isso não muda nada no resultado e só embaralha o progresso na tela. Fica aqui para
# valer em todos os processos da varredura (no Windows cada processo importa o pacote de novo).
for _aviso in ("XMLParsedAsHTMLWarning", "MarkupResemblesLocatorWarning"):
    try:
        warnings.filterwarnings("ignore", category=getattr(__import__("bs4"), _aviso))
    except (ImportError, AttributeError):  # BeautifulSoup antigo, sem esse aviso
        pass
