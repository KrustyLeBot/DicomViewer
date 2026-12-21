# Builds a standalone dist\DicomViewer.exe
$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot
New-Item -ItemType Directory -Force build | Out-Null
python -c "from dicomviewer.icon import save_ico; save_ico('build/app.ico')"
python -m PyInstaller --distpath dist --workpath build --specpath build --noconfirm --clean --onefile --windowed `
    --name DicomViewer `
    --icon app.ico `
    --copy-metadata pydicom `
    --copy-metadata pylibjpeg `
    --copy-metadata pylibjpeg-libjpeg `
    --copy-metadata pylibjpeg-openjpeg `
    --hidden-import pylibjpeg `
    --hidden-import libjpeg `
    --hidden-import openjpeg `
    --collect-submodules pydicom.pixels `
    --exclude-module requests `
    --exclude-module urllib3 `
    --exclude-module tkinter `
    --exclude-module matplotlib `
    --exclude-module scipy `
    --exclude-module pandas `
    --exclude-module IPython `
    --exclude-module PySide6.QtQml `
    --exclude-module PySide6.QtQuick `
    --exclude-module PySide6.QtWebEngineCore `
    --exclude-module PySide6.QtPdf `
    run.py
Write-Host "Built dist\DicomViewer.exe"
