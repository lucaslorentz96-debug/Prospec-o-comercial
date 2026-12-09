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

if not exist ".instalado" (
    echo Instalando dependencias, so na primeira vez. Aguarde...
    python -m pip install --quiet --disable-pip-version-check --no-warn-script-location -r requirements.txt
    if errorlevel 1 (
        echo Falha ao instalar dependencias. Verifique sua internet e tente de novo.
        pause
        exit /b 1
    )
    echo ok> .instalado
)

cls
python iniciar.py
echo.
echo Pressione qualquer tecla para fechar.
pause >nul
