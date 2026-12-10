@echo off
chcp 65001 >nul
cd /d "%~dp0"
echo Building 정산알림.exe ...
python -X utf8 -m PyInstaller --noconfirm --onefile --windowed --name 정산알림 ^
    --icon app.ico ^
    --add-data "ui.html;." ^
    --add-data "app.ico;." ^
    --add-data "..\work_photo_rename\tessdata;tessdata" ^
    --collect-all webview ^
    --paths "..\work_photo_rename" --hidden-import ledger --hidden-import rxmonth ^
    --paths "..\work_rx_rawdata_converter" --hidden-import capture --hidden-import compare --hidden-import managers --hidden-import reader --hidden-import total_stats --hidden-import baseline --hidden-import total_check --hidden-import total_status --hidden-import xlwings ^
    --exclude-module torch --exclude-module torchvision --exclude-module scipy ^
    --exclude-module pandas --exclude-module matplotlib --exclude-module sklearn ^
    --exclude-module IPython --exclude-module numba --exclude-module sympy --exclude-module tensorflow ^
    run.pyw
echo Done. dist\정산알림.exe
