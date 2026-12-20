"""The desktop app, in Qt (the `gui` extra).

- `app`: starting it (`run_qt_app`, `prompt_for_package_path`)
- `window`: the main window, its menus and actions; `tabs`: its tabs
- `story`, `story_text`, `story_figures`: the story view, its prose and its figures
- `figures`, `tables`: interactive figures and tables, and the windows they pop out into
- `packages`: choosing a package and the recent list; `downloads`: fetching remote data
- `document_info`, `update_dialog`, `progress`: dialogs and status-bar indicators
- `common`: what the widgets share

Importing any of them sets matplotlib's backend to Qt's and loads
QtWebEngine, which has to be imported before the QApplication exists.
"""

import matplotlib

matplotlib.use("qtagg")

try:
    import PySide6.QtWebEngineWidgets  # noqa: F401 - before the QApplication exists
except ImportError:
    pass
