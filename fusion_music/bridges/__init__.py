"""QML ↔ Python 桥接层。"""

from .discover import DiscoverController
from .library import LibraryController
from .search import SearchController
from .settings import SettingsController

__all__ = ["SearchController", "LibraryController", "DiscoverController", "SettingsController"]
