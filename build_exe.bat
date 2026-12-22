@echo off
cd /d "%~dp0"
pip install pyinstaller
pyinstaller --noconsole --onefile --name ScrollDebt --add-data "catalog.json;." scroll_debt.py
echo.
echo Готово! Исполняемый файл лежит в папке dist\ScrollDebt.exe
pause
