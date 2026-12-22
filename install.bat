@echo off
chcp 65001 >nul
cd /d "%~dp0"

set "INSTALL_DIR=%LOCALAPPDATA%\ScrollDebt"
if not exist "%INSTALL_DIR%" mkdir "%INSTALL_DIR%"

if exist "dist\ScrollDebt.exe" (
    copy /Y "dist\ScrollDebt.exe" "%INSTALL_DIR%\ScrollDebt.exe" >nul
    reg add "HKCU\Software\Microsoft\Windows\CurrentVersion\Run" /v "ScrollDebt" /t REG_SZ /d "\"%INSTALL_DIR%\ScrollDebt.exe\"" /f >nul
    echo Готово! Приложение установлено в %INSTALL_DIR% и добавлено в автозагрузку Windows.
    start "" "%INSTALL_DIR%\ScrollDebt.exe"
) else (
    echo Файл dist\ScrollDebt.exe не найден.
    echo Сначала запустите build_exe.bat (или скачайте готовый ScrollDebt.exe из GitHub Actions).
)
pause
