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

# Certificados de segurança: usa os do sistema (no Windows, os mesmos do Edge/Chrome). Assim abrem os sites com
# a cadeia de certificados incompleta (o Windows completa sozinho) e os que passam por antivírus que inspeciona
# https. Sem o pacote truststore (Python antigo), fica a lista de certificados do próprio Python.
try:
    import truststore

    truststore.inject_into_ssl()
except Exception:
    pass
