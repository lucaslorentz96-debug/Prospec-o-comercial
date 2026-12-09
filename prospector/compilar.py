"""Junta os .json de várias varreduras numa planilha única, com abas por interesse comercial.

Uso:
    python -m prospector.compilar antigo.json recente.json -o resultados/prospeccao_final.xlsx --alvo Rede
    (quando um site aparece em mais de um arquivo, vale o do arquivo mais à direita)

Abas geradas:
  <alvo>                 lojas que usam o gateway-alvo (confirmado e provável)
  Gateway identificado   lojas com qualquer gateway detectado (forte/média) — útil para ofertar troca de adquirente
  Verificar manualmente  lojas que bloquearam o robô (anti-bot/403), com a plataforma quando conhecida
  Todos                  tudo, sem duplicatas
"""
from __future__ import annotations

import argparse
import json
import re
from pathlib import Path

from . import signatures as S
from .discover import NAO_LOJAS

COLS = ["site", "titulo", "nicho", "usa_alvo", "evidencia_alvo", "gateways", "plataforma", "emails", "telefones",
        "whatsapp", "instagram", "cnpj", "status", "descricao", "url_final"]


def _still_valid(row: dict, alvo: str) -> bool:
    """Reaplica os filtros de falso positivo atuais à evidência (útil para resultados antigos)."""
    if row.get("usa_alvo") == "nao" or alvo != "Rede":
        return row.get("usa_alvo") != "nao"
    ev = row.get("evidencia_alvo", "")
    strong = re.search(r"plugin WordPress|woo-rede|userede|maxipago|integration-rede|integracao-erede", ev, re.I)
    if strong:
        return True
    parts = [p for p in ev.split(" | ") if p]
    return any(not S.REDE_FALSE_POSITIVE.search(p.split(" @ ")[0]) for p in parts)


def load(paths: list[str]) -> list[dict]:
    rows: dict[str, dict] = {}
    for p in paths:
        for r in json.loads(Path(p).read_text(encoding="utf-8")):
            key = re.sub(r"^https?://(www\.)?", "", r["site"]).rstrip("/")
            r.setdefault("usa_alvo", r.pop("usa_rede", "nao"))
            r.setdefault("evidencia_alvo", r.pop("evidencia_rede", ""))
            if NAO_LOJAS.search(key.split("/")[0] + "."):
                continue  # marketplaces, plataformas e os próprios gateways não são prospects
            old = rows.get(key)
            # arquivos posteriores prevalecem (passe a varredura mais recente por último),
            # exceto quando a nova leitura falhou e a antiga não
            if old is None or r.get("status") == "ok" or old.get("status") != "ok":
                if old and old.get("nicho") and not r.get("nicho"):
                    r["nicho"] = old["nicho"]
                rows[key] = r
    return list(rows.values())


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("jsons", nargs="+")
    ap.add_argument("-o", "--saida", default="resultados/prospeccao_final.xlsx")
    ap.add_argument("--alvo", default="Rede")
    ap.add_argument("--plataformas-alvo", default="Wbuy,Tray,iSET,Webstore,Fastcommerce",
                    help="plataformas com integração nativa do alvo, destacadas em 'Verificar manualmente'")
    ap.add_argument("--so-alvo", action="store_true",
                    help="planilha só com o gateway-alvo (+ sites a verificar), sem colunas de outros gateways")
    a = ap.parse_args(argv)

    from openpyxl import Workbook
    from openpyxl.styles import Font, PatternFill
    from openpyxl.utils import get_column_letter

    rows = load(a.jsons)
    for r in rows:
        if r.get("usa_alvo") != "nao" and not _still_valid(r, a.alvo):
            r["usa_alvo"], r["evidencia_alvo"] = "nao", ""
    order = {"sim": 0, "provavel": 1, "nao": 2}
    rows.sort(key=lambda r: (order.get(r.get("usa_alvo"), 3), not r.get("nicho"), r["site"]))
    plats = [p.strip() for p in a.plataformas_alvo.split(",") if p.strip()]

    abas = {
        a.alvo: [r for r in rows if r.get("usa_alvo") in ("sim", "provavel")],
        "Gateway identificado": [r for r in rows if re.search(r"\((forte|media)\)", r.get("gateways", ""))],
        "Verificar manualmente": sorted(
            [r for r in rows if r.get("status", "").startswith(("bloqueado_antibot", "http_403"))],
            key=lambda r: (not any(p in r.get("plataforma", "") for p in plats), r["site"]),
        ),
        "Todos": rows,
    }
    cols = COLS
    if a.so_alvo:
        abas = {k: v for k, v in abas.items() if k in (a.alvo, "Verificar manualmente")}
        cols = [c for c in COLS if c != "gateways"]
    wb = Workbook()
    wb.remove(wb.active)
    for nome, lista in abas.items():
        ws = wb.create_sheet(nome[:31])
        ws.append(cols)
        for c in ws[1]:
            c.font = Font(bold=True, color="FFFFFF")
            c.fill = PatternFill("solid", fgColor="1F3A5F")
        for r in lista:
            ws.append([r.get(k, "") for k in cols])
            if r.get("usa_alvo") == "sim":
                for c in ws[ws.max_row]:
                    c.fill = PatternFill("solid", fgColor="D9F2E3")
            elif r.get("usa_alvo") == "provavel":
                for c in ws[ws.max_row]:
                    c.fill = PatternFill("solid", fgColor="FFF4CE")
        widths = {"site": 34, "titulo": 40, "evidencia_alvo": 70, "gateways": 45, "plataforma": 22, "emails": 34,
                  "descricao": 50, "url_final": 34}
        for i, k in enumerate(cols, 1):
            ws.column_dimensions[get_column_letter(i)].width = widths.get(k, 16)
        ws.freeze_panes = "B2"
        ws.auto_filter.ref = ws.dimensions
    Path(a.saida).parent.mkdir(parents=True, exist_ok=True)
    wb.save(a.saida)
    for nome, lista in abas.items():
        print(f"{nome}: {len(lista)}")
    print(f"Planilha: {a.saida}")


if __name__ == "__main__":
    main()
