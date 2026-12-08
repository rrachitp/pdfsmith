"""PDFSmith engine: settings and the app folder. The tools themselves are plain functions in core/."""
from __future__ import annotations

from pathlib import Path

from ..config import Settings, app_home


class Engine:
    def __init__(self, settings: Settings | None = None, home: Path | str | None = None):
        self.home = Path(home) if home else app_home()
        self.home.mkdir(parents=True, exist_ok=True)
        self.settings_path = self.home / "settings.json"
        self.settings = settings or Settings.load(self.settings_path)

    def save_settings(self) -> None:
        self.settings.save(self.settings_path)
