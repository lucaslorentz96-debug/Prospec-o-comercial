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


SITES_POR_MINUTO = 200  # média medida com 24 processos (varia com a internet e com os sites)


def _tempo(n: int) -> str:
    minutos = max(1, round(n / SITES_POR_MINUTO))
    return f"{minutos} min" if minutos < 60 else f"{minutos // 60} h {minutos % 60:02d} min"


def main():
    print("=" * 64)
    print("  PROSPECÇÃO DE LOJAS POR NICHO E GATEWAY DE PAGAMENTO")
    print("=" * 64)
    print("  Responda cada pergunta digitando o número e apertando Enter.")
    print("  Só Enter = usa a opção sugerida. Para sair: feche a janela.")

    # 1) Nicho
    todos = "qualquer nicho (todas as lojas)"
    nicho = escolher("Qual nicho de lojas?", list(NICHOS) + [todos], padrao=1,
                     livre="Outro (digitar minhas palavras-chave)")
    if nicho == todos:
        nicho = None
    elif not nicho:
        nicho = perguntar("Palavras-chave separadas por vírgula (ex.: racao,petshop,aquario)")
        if not nicho:
            print("Nenhuma palavra informada. Saindo.")
            return

    # 2) Gateway
    gateways = list(S.GATEWAYS)
    alvo = escolher("Qual gateway/adquirente você procura?", gateways, padrao=gateways.index("Rede") + 1)

    # 3) Fonte das lojas
    fontes = [
        "Automática (recomendado): sites com o nicho no nome + lojas e distribuidoras em geral",
        "Busca ampla: também sites sem 'loja/store/distribuidora' no nome (muito mais sites, demora horas)",
        "Minha própria lista (.txt com um site por linha)",
    ]
    fonte = escolher("De onde vêm as lojas?", fontes)
    nome = re.sub(r"[^a-z0-9]+", "_", (nicho or "todas").lower()).strip("_")[:30]
    alvo_slug = re.sub(r"[^a-z0-9]+", "", alvo.lower())
    pasta = PASTA / "resultados" / f"{nome}_{alvo_slug}_{datetime.date.today():%Y%m%d}"
    pasta.mkdir(parents=True, exist_ok=True)
    lista = pasta / "sites.txt"

    if fonte == fontes[2]:
        caminho = perguntar("Caminho do arquivo .txt (pode arrastar o arquivo para esta janela)").strip('"')
        if not Path(caminho).is_file():
            print(f"Arquivo não encontrado: {caminho}")
            return
        sites = [l.strip() for l in Path(caminho).read_text(encoding="utf-8", errors="ignore").splitlines() if l.strip()]
        sugestao = len(sites)
    else:
        amplo = fonte == fontes[1]
        print("\nBaixando a lista de sites mais acessados no Brasil (1-2 min na primeira vez)…")
        matcher = NichoMatcher.from_arg(nicho) if nicho else None
        c0, c1, c2 = discover.crux_camadas("br", None, matcher, amplo=amplo)
        sites = c0 + c1 + c2
        print()
        if nicho:
            print(f"  {len(c0):>7} sites com o nicho no nome")
            print(f"  {len(c1):>7} lojas e distribuidoras em geral (o nicho é confirmado abrindo cada site)")
        else:
            print(f"  {len(c1):>7} lojas e distribuidoras")
        if amplo:
            print(f"  {len(c2):>7} outros sites (a maioria não é loja e é descartada rápido)")
        sugestao = min(len(sites), 20000) if amplo else len(sites)
        if not sites:
            print("Nenhum site encontrado. Tente outras palavras-chave.")
            return
    print(f"\n{len(sites)} sites no total. Os mais acessados são verificados primeiro.")
    print(f"Tempo estimado para {sugestao}: ~{_tempo(sugestao)} (referência: 1000 sites ≈ {_tempo(1000)}, "
          f"5000 ≈ {_tempo(5000)}).")
    print("A planilha vai sendo atualizada durante a varredura: dá para abrir antes de terminar.")
    limite = perguntar("Quantos sites verificar?", str(sugestao))
    if limite.isdigit() and int(limite) > 0:
        sites = sites[: int(limite)]
    lista.write_text("\n".join(sites) + "\n", encoding="utf-8")

    # 4) Varredura (a planilha é refeita a cada 500 sites; pode abrir quando quiser)
    planilha = pasta / f"prospeccao_{nome}_{alvo_slug}.xlsx"
    bruto = pasta / "varredura"
    args_planilha = [str(bruto) + ".json", "-o", str(planilha), "--alvo", alvo, "--so-alvo"]
    if nicho:
        args_planilha += ["--nicho", nicho]

    def atualizar_planilha():
        try:
            compilar.main(args_planilha + ["--quieto"])
        except Exception:  # nunca interrompe a varredura por causa da planilha
            pass

    print(f"\nVerificando {len(sites)} sites (~{_tempo(len(sites))}). Pode deixar a janela aberta.")
    print(f"Planilha (atualizada a cada 500 sites): {planilha}\n")
    args = [str(lista), "--alvo", alvo, "--so-lojas", "--tela-so-alvo", "-w", "24", "-o", str(bruto),
            "--formatos", "json"]
    if nicho:
        args += ["--nicho", nicho]
    scraper.main(args, ao_salvar=atualizar_planilha)

    # 5) Planilha final
    print()
    planilha = compilar.main(args_planilha)
    print("\n" + "=" * 64)
    print(f"  PRONTO! Planilha: {planilha}")
    print("  Abas: lojas com o gateway" + (" (no nicho e em outros nichos)" if nicho else "")
          + ", sites para verificar no navegador e Legenda.")
    print("  Colunas pix / cartao_credito / cartao_parcelado / boleto…: qual gateway faz cada meio.")
    print("=" * 64)
    abrir(planilha)


if __name__ == "__main__":
    try:
        main()
    except (KeyboardInterrupt, Cancelado):
        print("\nCancelado. Abra o INICIAR.bat de novo quando quiser.")
