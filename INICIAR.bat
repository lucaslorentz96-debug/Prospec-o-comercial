@echo off
chcp 65001 >nul
set PYTHONIOENCODING=utf-8
set PYTHONUTF8=1
cd /d "%~dp0"
title Prospeccao de lojas

where python >nul 2>nul
if errorlevel 1 (
    echo.
    echo  Python nao encontrado.
    echo  Instale em https://www.python.org/downloads/
    echo  IMPORTANTE: na instalacao marque "Add python.exe to PATH".
    echo  Depois feche esta janela e abra o INICIAR.bat de novo.
    echo.
    pause
    exit /b 1
)

rem instala as dependencias na primeira vez e de novo quando a lista (requirements.txt) muda
fc /b requirements.txt .instalado >nul 2>nul
if errorlevel 1 (
    echo Instalando dependencias, so na primeira vez e quando o programa muda. Aguarde...
    python -m pip install --quiet --disable-pip-version-check --no-warn-script-location -r requirements.txt
    if errorlevel 1 (
        echo Falha ao instalar dependencias. Verifique sua internet e tente de novo.
        pause
        exit /b 1
    )
    copy /y requirements.txt .instalado >nul
)

cls
python iniciar.py
echo.
echo Pressione qualquer tecla para fechar.
pause >nul
