# Builds dist\ClassWidget.exe (no console window)
Set-Location $PSScriptRoot
python -m PyInstaller --noconfirm --onefile --windowed --name ClassWidget `
  --collect-all google_auth_oauthlib --collect-all google.oauth2 --collect-data certifi class_widget.py
