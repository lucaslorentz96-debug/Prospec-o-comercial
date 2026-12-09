"""Assistente simples: pergunta nicho e gateway, acha as lojas, varre e abre a planilha.

Rode com dois cliques em INICIAR.bat (Windows) ou:  python iniciar.py
"""
from __future__ import annotations

import datetime
import os
import re
import subprocess
import sys
from pathlib import Path

from prospector import compilar, discover, scraper
from prospector import signatures as S
from prospector.nichos import NICHOS, NichoMatcher

PASTA = Path(__file__).resolve().parent


class Cancelado(Exception):
    pass


def perguntar(texto: str, padrao: str = "") -> str:
    sufixo = f" (Enter = {padrao})" if padrao else ""
    try:
        resp = input(f"{texto}{sufixo}: ")
    except EOFError:  # Ctrl+Z / Ctrl+D
        raise Cancelado
    resp = resp.replace("\x04", "").replace("\x1a", "").strip()  # ignora ^D / ^Z digitados
    return resp or padrao


def escolher(titulo: str, opcoes: list[str], padrao: int = 1, livre: str | None = None) -> str:
    print(f"\n{titulo}")
    for i, op in enumerate(opcoes, 1):
        print(f"  {i:>2}) {op}")
    if livre:
        print(f"   0) {livre}")
    while True:
        r = perguntar("Digite o número e aperte Enter", str(padrao))
        if r.isdigit() and 1 <= int(r) <= len(opcoes):
            return opcoes[int(r) - 1]
        if livre and r == "0":
            return ""
        print(f"  Opção inválida. Digite um número de {0 if livre else 1} a {len(opcoes)} e aperte Enter.")


def abrir(arquivo: Path):
    try:
        if sys.platform.startswith("win"):
            os.startfile(arquivo)  # type: ignore[attr-defined]
        elif sys.platform == "darwin":
            subprocess.run(["open", str(arquivo)], check=False)
        else:
            subprocess.run(["xdg-open", str(arquivo)], check=False)
    except OSError:
        pass


def main():
    print("=" * 60)
    print("  PROSPECÇÃO DE LOJAS POR NICHO E GATEWAY DE PAGAMENTO")
    print("=" * 60)
    print("  Responda cada pergunta digitando o número e apertando Enter.")
    print("  Só Enter = usa a opção sugerida. Para sair: feche a janela.")

    # 1) Nicho
    nicho = escolher("Qual nicho de lojas?", list(NICHOS), padrao=1,
                     livre="Outro (digitar minhas palavras-chave)")
    if not nicho:
        nicho = perguntar("Palavras-chave separadas por vírgula (ex.: racao,petshop,aquario)")
        if not nicho:
            print("Nenhuma palavra informada. Saindo.")
            return

    # 2) Gateway
    gateways = list(S.GATEWAYS)
    alvo = escolher("Qual gateway/adquirente você procura?", gateways, padrao=gateways.index("Rede") + 1)

    # 3) Fonte das lojas
    fonte = escolher("De onde vêm as lojas?", [
        "Buscar automaticamente na internet (sites mais acessados no Brasil)",
        "Usar minha própria lista (.txt com um site por linha)",
    ])
    nome = re.sub(r"[^a-z0-9]+", "_", nicho.lower()).strip("_")[:30]
    pasta = PASTA / "resultados" / f"{nome}_{re.sub(r'[^a-z0-9]+', '', alvo.lower())}_{datetime.date.today():%Y%m%d}"
    pasta.mkdir(parents=True, exist_ok=True)
    lista = pasta / "sites.txt"

    if fonte.startswith("Usar"):
        caminho = perguntar("Caminho do arquivo .txt (pode arrastar o arquivo para esta janela)").strip('"')
        if not Path(caminho).is_file():
            print(f"Arquivo não encontrado: {caminho}")
            return
        sites = [l.strip() for l in Path(caminho).read_text(encoding="utf-8", errors="ignore").splitlines() if l.strip()]
    else:
        print("\nBaixando a lista de sites mais acessados no Brasil e filtrando pelo nicho (1-2 min)…")
        sites = discover.crux("br", None, NichoMatcher.from_arg(nicho), None)
        if not sites:
            print("Nenhum site encontrado para esse nicho. Tente outras palavras-chave.")
            return
    print(f"{len(sites)} sites encontrados.")

    limite = perguntar("Quantos sites verificar? (Enter = todos)", "")
    if limite.isdigit():
        sites = sites[: int(limite)]
    lista.write_text("\n".join(sites) + "\n", encoding="utf-8")

    # 4) Varredura
    minutos = max(1, len(sites) // 60)
    print(f"\nVerificando {len(sites)} sites (estimativa: ~{minutos} min). Pode deixar a janela aberta.\n")
    bruto = pasta / "varredura"
    scraper.main([str(lista), "--nicho", nicho, "--alvo", alvo, "--so-lojas", "--tela-so-alvo", "-w", "16", "-o", str(bruto)])

    # 5) Planilha final
    planilha = pasta / f"prospeccao_{nome}_{re.sub(r'[^a-z0-9]+', '', alvo.lower())}.xlsx"
    print()
    compilar.main([str(bruto) + ".json", "-o", str(planilha), "--alvo", alvo, "--so-alvo"])
    for ext in (".csv", ".xlsx"):  # deixa só a planilha final (o .json fica para reaproveitar)
        Path(str(bruto) + ext).unlink(missing_ok=True)
    print("\n" + "=" * 60)
    print(f"  PRONTO! Planilha: {planilha}")
    print("=" * 60)
    abrir(planilha)


if __name__ == "__main__":
    try:
        main()
    except (KeyboardInterrupt, Cancelado):
        print("\nCancelado. Abra o INICIAR.bat de novo quando quiser.")
