"""Fechar a janela do programa (X) ou apertar Ctrl+C não perde o trabalho: salva tudo e abre a planilha final.

Como funciona:
  - a varredura registra aqui como salvar o que ainda está só na memória (guardar / soltar);
  - o assistente registra como montar a planilha final: os .json salvos até agora (varredura e, se houver,
    a releitura logada) com as mesmas opções da planilha normal (planilha / concluido);
  - ao fechar a janela (X), o Windows dá só uns 5 segundos ao programa antes de encerrá-lo: salvo os .json na
    hora (leva menos de 1 s) e deixo um processo à parte, sem janela, montando a planilha e abrindo ela no
    Excel. Ele continua depois que a janela fechou. O que ele fez fica anotado em dados/ultimo_fechamento.txt;
  - no Ctrl+C o programa continua vivo: salva, monta e abre a planilha na hora (terminar_aqui).
No Linux/macOS o "fechar a janela" chega como o sinal SIGHUP e é tratado do mesmo jeito.

Uso pelo processo à parte (o próprio programa chama; não precisa usar à mão):
    python -m prospector.ao_fechar resultados/x/varredura.json -o resultados/x/planilha.xlsx --alvo todos
"""
from __future__ import annotations

import os
import signal
import subprocess
import sys
import threading
import time
import traceback
from pathlib import Path

PASTA = Path(__file__).resolve().parent.parent
REGISTRO = PASTA / "dados" / "ultimo_fechamento.txt"

_salvadores: dict = {}  # nome -> função que grava no disco o que ainda está só na memória
_planilha: list[str] | None = None  # argumentos do compilar para a planilha final (None = nada para montar)
_concluido = False  # a planilha final já foi aberta: fechar agora não precisa fazer nada
_pid: int | None = None  # só o processo principal age (os processos da varredura herdam o tratador no Linux)
_estado: str | None = None  # None, "fechando" (X da janela) ou "terminando" (Ctrl+C, na hora)
_trava = threading.RLock()
_pronto = threading.Event()  # o tratador do X terminou: salvou e deixou a planilha sendo montada
_tratador = None  # mantém vivo o tratador do Windows (sem isso o coletor de lixo do Python apaga)


# ---------------------------------------------------------------------- registro (varredura e assistente)

def guardar(nome: str, salvar) -> None:
    """Registra como salvar `nome` se a janela fechar. Quando já estiver salvo de vez, use soltar(nome)."""
    _salvadores[nome] = salvar


def soltar(nome: str) -> None:
    _salvadores.pop(nome, None)


def planilha(args: list[str] | None) -> None:
    """Argumentos do compilar para a planilha final: .json (os que ainda não existem são ignorados) + opções."""
    global _planilha, _concluido
    _planilha = list(args) if args else None
    _concluido = False


def concluido() -> None:
    """A planilha final já está pronta e aberta: daqui em diante fechar a janela não faz nada."""
    global _concluido
    _concluido = True


def pendente() -> bool:
    """Há trabalho que se perderia ao fechar agora?"""
    return not _concluido and (_planilha is not None or bool(_salvadores))


def fechando() -> bool:
    """A janela do programa está fechando (X) e o salvamento já começou."""
    return _estado == "fechando"


def janela_fechando(espera: float = 0.5) -> bool:
    """A janela do programa está fechando? No Windows o aviso chega por outro fio e pode vir um instante depois
    do erro que o fechamento causou no programa; espero um pouco por ele antes de responder."""
    fim = time.monotonic() + espera
    while not fechando() and time.monotonic() < fim:
        time.sleep(0.05)
    return fechando()


def esperar(limite: float = 10) -> None:
    """Se a janela está fechando, segura o programa até o salvamento terminar (o Windows encerra logo depois).
    Sem isso o Python poderia terminar antes e cortar o salvamento no meio."""
    if fechando():
        _pronto.wait(limite)


# ---------------------------------------------------------------------- salvar, montar e abrir

def abrir(arquivo) -> None:
    """Abre o arquivo no programa padrão (a planilha abre no Excel)."""
    try:
        if sys.platform.startswith("win"):
            os.startfile(str(arquivo))  # type: ignore[attr-defined]
        elif sys.platform == "darwin":
            subprocess.run(["open", str(arquivo)], check=False)
        else:
            subprocess.run(["xdg-open", str(arquivo)], check=False,
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except OSError:
        pass


def _anota(texto: str, novo: bool = False) -> None:
    try:
        REGISTRO.parent.mkdir(parents=True, exist_ok=True)
        with open(REGISTRO, "w" if novo else "a", encoding="utf-8") as fh:
            fh.write(f"{time.strftime('%d/%m/%Y %H:%M:%S')}  {texto}\n")
    except OSError:
        pass


def salvar_tudo() -> None:
    """Grava no disco tudo o que está só na memória (cada parte por conta própria: uma falha não para as outras)."""
    for nome, salvar in list(_salvadores.items()):
        try:
            salvar()
        except Exception as e:  # nunca deixa de salvar o resto por causa de uma parte
            _anota(f"não consegui salvar {nome}: {e!r}")


def _args_validos(args: list[str]) -> list[str] | None:
    """Os argumentos da planilha só com os .json que existem e têm alguma loja. None = nada para montar."""
    jsons, i = [], 0
    while i < len(args) and not args[i].startswith("-"):
        jsons.append(args[i])
        i += 1
    jsons = [j for j in jsons if Path(j).is_file() and Path(j).stat().st_size > 2]  # "[]" = nada lido
    return jsons + args[i:] if jsons else None


def _montar(args: list[str]) -> Path:
    from . import compilar

    return compilar.main(args + ["--quieto"])


def _processo_a_parte(args: list[str]) -> bool:
    """Dispara `python -m prospector.ao_fechar <args>` solto desta janela: ele monta a planilha e abre."""
    cmd = [sys.executable, "-m", "prospector.ao_fechar", *args]
    try:
        log = open(REGISTRO, "a", encoding="utf-8")
    except OSError:
        log = subprocess.DEVNULL
    kw = dict(cwd=str(PASTA), stdin=subprocess.DEVNULL, stdout=log, stderr=log)
    if sys.platform.startswith("win"):
        solto = 0x00000008 | 0x00000200  # DETACHED_PROCESS (sem janela) | CREATE_NEW_PROCESS_GROUP
        for flags in (solto | 0x01000000, solto):  # + CREATE_BREAKAWAY_FROM_JOB, quando o Windows deixa
            try:
                subprocess.Popen(cmd, creationflags=flags, close_fds=True, **kw)
                return True
            except OSError:
                continue
        return False
    try:
        subprocess.Popen(cmd, start_new_session=True, close_fds=True, **kw)
        return True
    except OSError:
        return False


def ao_fechar_janela() -> None:
    """A janela do programa vai fechar (X): salva os .json agora e deixa a planilha sendo montada e aberta à
    parte. Tem que ser rápido: o Windows encerra o programa uns 5 segundos depois."""
    global _estado
    if _pid is None or os.getpid() != _pid:
        return
    with _trava:
        if _estado == "fechando":
            return
        _estado = "fechando"
    try:
        if _concluido:
            return
        _anota("A janela do programa foi fechada: salvando o que já foi feito.", novo=True)
        salvar_tudo()
        args = _args_validos(_planilha) if _planilha else None
        if not args:
            _anota("Nada verificado ainda: não há planilha para montar.")
        elif _processo_a_parte(args):
            _anota("Salvo. A planilha está sendo montada à parte e abre sozinha em alguns segundos.")
        else:
            _anota("Salvo, mas não consegui montar a planilha à parte: rode o INICIAR.bat de novo.")
    finally:
        _pronto.set()


def terminar_aqui(avisar=print) -> bool:
    """Ctrl+C (ou parada) no meio do trabalho: salva tudo, monta a planilha final e abre, na hora.
    False = não havia nada para salvar (ex.: ainda nas perguntas)."""
    try:
        return _terminar_aqui(avisar)
    except KeyboardInterrupt:  # Ctrl+C de novo enquanto salvava: o que já foi gravado fica (gravação atômica)
        avisar("Parado de novo: o que já foi salvo fica; a planilha fica para a próxima vez.")
        return True


def _terminar_aqui(avisar) -> bool:
    global _estado
    if janela_fechando(0.3):  # a parada veio da janela fechando: o tratador dela cuida de tudo
        esperar()
        return True
    if _pid is None or os.getpid() != _pid or not pendente():
        return False
    with _trava:
        if _estado is not None:
            return True
        _estado = "terminando"
    avisar("\n\nParado. Salvando o que já foi feito…")
    salvar_tudo()
    args = _args_validos(_planilha) if _planilha else None
    if not args:
        avisar("Nada verificado ainda: não há planilha para montar.")
        return True
    avisar("Montando a planilha com tudo o que já foi lido…")
    try:
        caminho = _montar(args)
    except Exception as e:
        avisar(f"O que foi lido está salvo, mas não consegui montar a planilha ({type(e).__name__}: {e}).")
        return True
    if fechando():  # a janela fechou enquanto montava: o processo à parte abre a planilha
        esperar()
        return True
    avisar(f"PRONTO! Planilha: {caminho}")
    abrir(caminho)
    concluido()
    return True


# ---------------------------------------------------------------------- ligar o tratador do "fechar"

def instalar() -> None:
    """Liga o "fechar = salvar e abrir a planilha". Chame uma vez, no processo principal do assistente."""
    global _pid, _tratador
    _pid = os.getpid()
    try:
        if sys.platform.startswith("win"):
            import ctypes
            from ctypes import wintypes

            tipo = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.DWORD)

            def tratador(evento):
                # 2 = janela fechada no X; 5 = saída da conta; 6 = desligando o Windows
                if evento in (2, 5, 6):
                    try:
                        ao_fechar_janela()
                    except BaseException:
                        pass
                    return True  # tratado: o Windows encerra o programa em seguida
                return False  # Ctrl+C e Ctrl+Break seguem para o Python (KeyboardInterrupt)

            _tratador = tipo(tratador)
            ctypes.windll.kernel32.SetConsoleCtrlHandler(_tratador, True)
        elif hasattr(signal, "SIGHUP"):
            def no_sighup(signum, frame):
                try:
                    ao_fechar_janela()
                finally:
                    os._exit(1)  # o terminal já foi embora: não há onde continuar

            signal.signal(signal.SIGHUP, no_sighup)
    except Exception:
        pass  # sem o tratador o programa funciona igual; só o X não salva antes de fechar


# ---------------------------------------------------------------------- processo à parte

def _finalizar_a_parte(args: list[str]) -> int:
    _anota("Montando a planilha final…")
    try:
        caminho = _montar(args)
    except Exception:
        _anota("Não consegui montar a planilha:\n" + traceback.format_exc())
        return 1
    _anota(f"Planilha pronta, abrindo: {caminho}")
    abrir(caminho)
    return 0


if __name__ == "__main__":
    sys.exit(_finalizar_a_parte(sys.argv[1:]))
