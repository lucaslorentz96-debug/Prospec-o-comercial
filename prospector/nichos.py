"""Nichos de mercado: palavras-chave para filtrar/descobrir lojas por segmento.

Use um nicho pré-definido (--nicho suplementos) ou passe suas próprias palavras
(--nicho "whey,creatina,pré-treino"). Acrescente nichos novos no dicionário NICHOS.

O nicho é confirmado pelo CONTEÚDO do site (título, descrição e textos da página inicial), não só
pelo endereço: uma distribuidora/atacadista que vende whey e creatina entra em "suplementos".
"""
from __future__ import annotations

import re
import unicodedata

NICHOS: dict[str, list[str]] = {
    "suplementos": [
        "suplement", "supplement", "whey", "creatina", "pre-treino", "pré-treino", "pre treino", "pré treino", "bcaa",
        "proteina", "proteína", "hipercalor", "termogenic", "termogênic", "colageno", "colágeno", "vitamina",
        "nutri", "growth", "max titanium", "integralmedica", "nutrition", "nutricao esportiva",
        "nutrição esportiva", "probiotica", "darkness", "glutamina", "multivitamin", "omega 3", "ômega 3",
        "fitness", "maromba", "academia", "albumina", "maltodextrina", "beta-alanina", "beta alanina",
    ],
    "cosmeticos": [
        "cosmetic", "cosmétic", "maquiag", "make", "beleza", "skincare", "skin care", "perfum", "batom",
        "esmalte", "cabelo", "shampoo", "dermocosm", "hidratante",
    ],
    "moda": ["moda", "roupa", "vestido", "blusa", "calça", "jeans", "lingerie", "fashion", "camiseta", "boutique", "plus size"],
    "calcados": ["calçad", "calcad", "tenis", "tênis", "sapato", "sandalia", "sandália", "bota", "chinelo"],
    "pet": ["pet", "ração", "racao", "cachorro", "gato", "petshop", "pet shop", "veterin", "aquario", "aquário"],
    "eletronicos": ["eletronic", "eletrônic", "celular", "smartphone", "informatica", "informática", "notebook",
                    "acessorios para celular", "gamer", "fone de ouvido", "carregador"],
    "casa": ["utilidades domesticas", "utilidades domésticas", "decoracao", "decoração", "cama mesa e banho",
             "moveis", "móveis", "cozinha", "enxoval"],
    "autopecas": ["autopeç", "autopec", "auto peças", "peças automotivas", "pecas automotivas", "motopeç", "pneu", "acessorios automotivos"],
    "farmacia": ["farmacia", "farmácia", "drogaria", "medicament", "manipulação", "manipulacao"],
    "bebidas": ["bebida", "vinho", "cerveja", "whisky", "destilad", "adega", "cachaça"],
    "esportes": ["esporte", "bike", "bicicleta", "ciclismo", "camping", "pesca", "surf", "skate", "corrida"],
    "infantil": ["infantil", "bebê", "bebe", "brinquedo", "enxoval de bebe", "kids"],
    "joias": ["joia", "jóia", "semijoia", "semijóia", "bijuteria", "bijoux", "relogio", "relógio", "prata 925"],
    "materiais_construcao": ["material de construção", "materiais de construcao", "ferramenta", "ferragens", "tintas", "elétrica", "hidráulica"],
    "atacado_distribuidora": ["distribuidora", "atacado", "atacadista", "revenda", "revendedor", "b2b"],
}


# Termos que sozinhos não bastam para dizer que o site é do nicho ("academia", "fitness" também aparecem
# em academias e lojas de roupa): precisam vir junto de um termo forte ("whey", "creatina"…).
FRACOS: dict[str, set[str]] = {
    "suplementos": {"academia", "fitness", "growth", "nutri", "vitamina", "proteina", "colageno", "multivitamin",
                    "omega 3"},
    "pet": {"pet"},
}

# Termos genéricos demais para filtrar pelo nome do domínio (continuam valendo no texto do site).
SO_TEXTO = {"academia", "fitness", "growth", "make", "pet", "bota", "kids", "moda", "pesca", "surf", "nutri",
            "vitamina", "proteina", "bebe", "tintas", "eletrica", "hidraulica", "cozinha", "corrida", "camping"}


def _fold(s: str) -> str:
    s = unicodedata.normalize("NFKD", s.lower())
    return "".join(c for c in s if not unicodedata.combining(c))


class NichoMatcher:
    """Decide se um site pertence ao nicho.

    Bate se um termo forte aparece no domínio, no título ou na descrição do site,
    ou se pelo menos 3 termos diferentes (2 fortes) aparecem no texto da página inicial.
    """

    def __init__(self, nome: str, termos: list[str]):
        self.nome = nome
        self.termos = sorted({_fold(t) for t in termos if t.strip()})
        self.fracos = {_fold(t) for t in FRACOS.get(nome, set())}
        self.dom_termos = sorted({t.replace(" ", "").replace("-", "") for t in self.termos
                                  if len(t) >= 4 and t not in SO_TEXTO and t not in self.fracos})

    @classmethod
    def from_arg(cls, arg: str) -> "NichoMatcher":
        key = _fold(arg).replace(" ", "_")
        if key in NICHOS:
            return cls(key, NICHOS[key])
        return cls("personalizado", [t.strip() for t in arg.split(",")])

    def match_domain(self, domain: str) -> list[str]:
        d = _fold(domain).replace("-", "")
        return [t for t in self.dom_termos if t in d]

    def _achados(self, texto: str) -> set[str]:
        return {t for t in self.termos if re.search(r"(?<![a-z])" + re.escape(t), texto)}

    def match(self, url: str, titulo: str, descricao: str, texto: str) -> str:
        found = set(self.match_domain(re.sub(r"^https?://", "", url).split("/")[0]))
        head = self._achados(_fold(f"{titulo} {descricao}"))
        if found or head - self.fracos:
            return "; ".join(sorted(found | head))
        hits = head | self._achados(_fold(texto[:30000]))
        # no texto: 3 termos diferentes, sendo 2 fortes (um menu com "Suplementos" numa loja de calçados não basta)
        return "; ".join(sorted(hits)) if len(hits) >= 3 and len(hits - self.fracos) >= 2 else ""
