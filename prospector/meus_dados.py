"""Meus dados: os seus dados de cadastro, para COPIAR E COLAR quando uma loja pedir conta.

O programa não cadastra nem entra sozinho em loja nenhuma: quem preenche o cadastro é você, na página da loja.
A janela só poupa a digitação: clique num dado e ele vai para a área de transferência; na loja, clique no campo e
aperte Ctrl+V.

Os dados ficam só neste computador, em dados/meus_dados.json (texto simples). A senha não fica guardada: você
digita. O programa não manda esses dados para lugar nenhum; só esconde eles do que anota das lojas lidas com o
seu login (ex.: o seu e-mail no topo da página não vira o e-mail da loja na planilha).

Uso:
    python -m prospector.meus_dados            (preencher ou mudar os dados, aqui no console)
    python -m prospector.meus_dados --janela   (a janela de copiar)
"""
from __future__ import annotations

import atexit
import html
import json
import os
import re
import subprocess
import sys
import webbrowser
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
ARQUIVO = RAIZ / "dados" / "meus_dados.json"
PAGINA = RAIZ / "dados" / "meus_dados.html"  # reserva, quando o Python não tem a janela (tkinter)

CAMPOS = [
    ("nome", "Nome completo"),
    ("email", "E-mail"),
    ("celular", "Celular com DDD"),
    ("cpf", "CPF"),
    ("nascimento", "Data de nascimento (dd/mm/aaaa)"),
    ("cep", "CEP"),
    ("endereco", "Endereço (rua, avenida…)"),
    ("numero", "Número"),
    ("complemento", "Complemento"),
    ("bairro", "Bairro"),
    ("cidade", "Cidade"),
    ("estado", "Estado (sigla, ex.: SP)"),
]
SO_NUMEROS = {"celular", "cpf", "cep"}  # copiados só com os números: o campo da loja põe os pontos e traços


def ler(arquivo: Path | None = None) -> dict:
    """Os dados guardados ({} se ainda não há, ou se o arquivo estiver estragado)."""
    try:
        d = json.loads((arquivo or ARQUIVO).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return {k: str(d.get(k) or "").strip() for k, _ in CAMPOS if str(d.get(k) or "").strip()}


def salvar(dados: dict, arquivo: Path | None = None) -> Path:
    arquivo = arquivo or ARQUIVO
    arquivo.parent.mkdir(parents=True, exist_ok=True)
    tmp = arquivo.with_suffix(".tmp")
    tmp.write_text(json.dumps({k: dados.get(k, "") for k, _ in CAMPOS}, ensure_ascii=False, indent=1),
                   encoding="utf-8")
    os.replace(tmp, arquivo)
    return arquivo


def editar(perguntar=None, arquivo: Path | None = None) -> dict:
    """Pergunta cada dado no console. Enter = mantém o que já está; '-' = apaga.
    perguntar(texto) -> resposta (o assistente passa o dele); sem ele, input."""
    perguntar = perguntar or (lambda texto: input(texto + ": "))
    atual = ler(arquivo)
    print("\nSeus dados para COPIAR E COLAR nos cadastros das lojas (quem preenche a loja é você).")
    print("Ficam só neste computador, em dados\\meus_dados.json. A senha não fica guardada: você digita.")
    print("Enter = deixa como está (ou em branco); - = apaga.\n")
    novo = {}
    for chave, rotulo in CAMPOS:
        tinha = atual.get(chave, "")
        r = perguntar(f"  {rotulo}{' [' + tinha + ']' if tinha else ''}").strip()
        valor = "" if r == "-" else (r or tinha)
        if valor:
            novo[chave] = valor
    salvar(novo, arquivo)
    print(f"\n  Guardado ({len(novo)} {'dado' if len(novo) == 1 else 'dados'}).")
    return novo


def _numeros(t: str) -> str:
    return re.sub(r"\D", "", t)


def itens(dados: dict) -> list[tuple[str, str, str]]:
    """(rótulo, o que aparece, o que é copiado) de cada dado, na ordem dos cadastros."""
    out = []
    for chave, rotulo in CAMPOS:
        v = dados.get(chave, "")
        if not v:
            continue
        rotulo = rotulo.split(" (")[0]
        if chave == "nome":
            out.append(("Nome completo", v, v))
            partes = v.split(None, 1)
            if len(partes) == 2:  # cadastros que pedem nome e sobrenome separados
                out += [("Nome", partes[0], partes[0]), ("Sobrenome", partes[1], partes[1])]
            continue
        out.append((rotulo, v, _numeros(v) if chave in SO_NUMEROS and _numeros(v) else v))
    return out


def esconder(texto: str, dados: dict) -> str:
    """Tira do texto os seus dados (nome completo, e-mail, celular, CPF, CEP, rua): o que o programa anota das
    lojas lidas com o seu login não pode levar os seus dados para a planilha."""
    if not texto or not dados:
        return texto
    for chave in ("nome", "email", "endereco"):
        v = dados.get(chave, "")
        if len(v) >= 5 and (chave != "nome" or " " in v.strip()):
            texto = re.sub(re.escape(v), "…", texto, flags=re.I)
    for chave in ("celular", "cpf", "cep"):
        n = _numeros(dados.get(chave, ""))
        if len(n) >= 8:  # o número com ou sem pontos, traços, parênteses e espaços entre os dígitos
            texto = re.sub(r"[\s.()+-]*".join(n[-9:] if chave == "celular" else n), "…", texto)
    return texto


# ---------------------------------------------------------------------------- a janela de copiar
def janela(dados: dict | None = None):
    """Janela pequena, sempre na frente: clique num dado para copiar."""
    import tkinter as tk

    dados = ler() if dados is None else dados
    root = tk.Tk()
    root.title("Meus dados — clique para copiar")
    root.attributes("-topmost", True)
    root.resizable(False, False)
    tk.Label(root, text="Clique num dado para copiar.\nNa loja: clique no campo e aperte Ctrl+V.",
             justify="left").pack(padx=10, pady=(8, 4), anchor="w")
    quadro = tk.Frame(root)
    quadro.pack(padx=10, pady=2)
    aviso = tk.StringVar(value="A senha você digita: ela não fica guardada aqui.")

    def copia(rotulo: str, valor: str):
        root.clipboard_clear()
        root.clipboard_append(valor)
        root.update()  # no Windows, o texto fica na área de transferência enquanto a janela estiver aberta
        aviso.set(f"Copiado: {rotulo}. Na loja: Ctrl+V.")

    linhas = itens(dados)
    for i, (rotulo, mostra, valor) in enumerate(linhas):
        tk.Label(quadro, text=rotulo + ":", anchor="e").grid(row=i, column=0, sticky="e", padx=(0, 6), pady=1)
        tk.Button(quadro, text=mostra, anchor="w", width=32, relief="groove",
                  command=lambda r=rotulo, v=valor: copia(r, v)).grid(row=i, column=1, sticky="w", pady=1)
    if not linhas:
        tk.Label(quadro, text="Nenhum dado guardado. No assistente, escolha \"Meus dados\".").grid(row=0, column=0)
    tk.Label(root, textvariable=aviso, fg="#1f5f8b").pack(padx=10, pady=(4, 10), anchor="w")
    root.update_idletasks()
    root.geometry(f"+{max(0, root.winfo_screenwidth() - root.winfo_width() - 24)}+90")  # canto direito da tela
    root.mainloop()


def _pagina(dados: dict) -> Path:
    """Reserva sem tkinter: a mesma lista numa página do computador, com um botão de copiar em cada dado."""
    linhas = "\n".join(
        f'<tr><th>{html.escape(r)}</th><td><button data-v="{html.escape(v, quote=True)}">{html.escape(m)}</button>'
        "</td></tr>" for r, m, v in itens(dados))
    PAGINA.parent.mkdir(parents=True, exist_ok=True)
    PAGINA.write_text(f"""<!DOCTYPE html><html lang="pt-BR"><meta charset="utf-8"><title>Meus dados</title>
<style>body{{font:15px sans-serif;margin:16px}}th{{text-align:right;padding:2px 8px;font-weight:normal}}
button{{min-width:260px;text-align:left;padding:4px 8px;cursor:pointer}}#ok{{color:#1f5f8b;margin-top:10px}}</style>
<p>Clique num dado para copiar. Na loja: clique no campo e aperte Ctrl+V.</p><table>{linhas}</table>
<p id="ok">A senha você digita: ela não fica guardada aqui.</p>
<script>for (const b of document.querySelectorAll('button')) b.onclick = async () => {{
  try {{ await navigator.clipboard.writeText(b.dataset.v); }} catch (e) {{
    const t = document.createElement('textarea'); t.value = b.dataset.v; document.body.appendChild(t);
    t.select(); document.execCommand('copy'); t.remove(); }}
  document.getElementById('ok').textContent = 'Copiado: ' + b.closest('tr').querySelector('th').textContent
    + '. Na loja: Ctrl+V.';
}};</script></html>""", encoding="utf-8")
    return PAGINA


def _tem_janela() -> bool:
    import importlib.util

    return importlib.util.find_spec("tkinter") is not None


def abrir_janela(dados: dict | None = None):
    """Abre a janela de copiar ao lado do programa (num processo à parte, para não travar a leitura).
    Sem tkinter, abre a página de reserva no navegador do computador. Devolve o processo (ou None)."""
    dados = ler() if dados is None else dados
    if not dados:
        return None
    if not _tem_janela():
        webbrowser.open(_pagina(dados).as_uri())
        return None
    exe = sys.executable
    if os.name == "nt" and Path(exe).with_name("pythonw.exe").exists():
        exe = str(Path(exe).with_name("pythonw.exe"))  # sem janela de console
    try:
        p = subprocess.Popen([exe, "-m", "prospector.meus_dados", "--janela"], cwd=str(RAIZ),
                             stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except OSError:
        webbrowser.open(_pagina(dados).as_uri())
        return None
    atexit.register(fechar_janela, p)
    return p


def fechar_janela(p) -> None:
    if p is not None and p.poll() is None:
        try:
            p.terminate()
        except OSError:
            pass


def main(argv=None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    if "--janela" in argv:
        janela()
    else:
        editar()
    return 0


if __name__ == "__main__":
    sys.exit(main())
