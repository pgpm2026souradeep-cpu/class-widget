# Class Widget

A Windows desktop widget that shows upcoming classes from Google Calendar (read-only access).

- `class_widget.py`: the widget
- `build.ps1`: builds `dist\ClassWidget.exe` with PyInstaller
- `install_autostart.ps1`: starts the widget at Windows login (`-Remove` to undo)
- `SETUP.md`: one-time Google Calendar setup

`credentials.json` and `token.json` are Google login files. They are git-ignored and must never be committed.
