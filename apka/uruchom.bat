@echo off
setlocal
cd /d "%~dp0"
title Zgloszenia serwisowe
if "%PORT%"=="" set PORT=5000
set URL=http://127.0.0.1:%PORT%

rem --- aplikacja juz dziala? wtedy tylko otworz przegladarke ---
netstat -ano | findstr /r /c:":%PORT% .*LISTENING" >nul
if not errorlevel 1 (
  echo Aplikacja juz dziala: %URL%
  if not defined NO_BROWSER start "" %URL%
  exit /b 0
)

rem --- pierwsze uruchomienie: srodowisko Pythona i biblioteki ---
if not exist ".venv\Scripts\python.exe" (
  where python >nul 2>nul
  if errorlevel 1 (
    echo Nie znaleziono Pythona.
    echo Zainstaluj Python 3 ze strony https://www.python.org i zaznacz "Add python.exe to PATH".
    pause
    exit /b 1
  )
  echo Pierwsze uruchomienie: tworze srodowisko, to potrwa chwile...
  python -m venv .venv
  if errorlevel 1 goto :error
)
".venv\Scripts\python.exe" -m pip install -q --disable-pip-version-check -r requirements.txt
if errorlevel 1 goto :error

echo.
echo  Aplikacja:     %URL%
echo  Panel admina:  %URL%/admin
echo.
echo  Zeby zatrzymac, zamknij to okno albo nacisnij Ctrl+C.
echo.
if not defined NO_BROWSER start "" powershell -NoProfile -WindowStyle Hidden -Command "Start-Sleep -Seconds 2; Start-Process '%URL%'"
".venv\Scripts\python.exe" run.py
echo.
echo Aplikacja zostala zatrzymana.
pause
exit /b 0

:error
echo.
echo Wystapil blad podczas instalacji bibliotek. Sprawdz polaczenie z internetem i sprobuj ponownie.
pause
exit /b 1
