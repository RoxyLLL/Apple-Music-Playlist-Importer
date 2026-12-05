"""
Base extractor interface for playlist sources.
"""

from abc import ABC, abstractmethod
from typing import Optional
import re
from applemusic.models import Playlist


class BaseExtractor(ABC):
    """Abstract base class for music platform playlist extractors."""

    source_name: str = "base"

    @abstractmethod
    def can_handle(self, source_input: str) -> bool:
        """Check whether this extractor can parse the given input (URL/path/ID)."""
        pass

    @abstractmethod
    def extract(self, source_input: str) -> Playlist:
        """Extract playlist metadata and tracks from the source."""
        pass


class FallbackExtractor(BaseExtractor):
    """Tries primary extractor first; falls back to secondary extractor if primary fails."""

    def __init__(self, primary: BaseExtractor, fallback: BaseExtractor):
        self.primary = primary
        self.fallback = fallback
        self.source_name = f"{primary.source_name} / {fallback.source_name}"

    def can_handle(self, source_input: str) -> bool:
        return self.primary.can_handle(source_input) or self.fallback.can_handle(source_input)

    def extract(self, source_input: str) -> Playlist:
        try:
            return self.primary.extract(source_input)
        except Exception as primary_err:
            try:
                return self.fallback.extract(source_input)
            except Exception:
                raise primary_err


def get_extractor_for(source_input: str) -> Optional[BaseExtractor]:
    """Factory function to auto-detect and instantiate the appropriate extractor."""
    from applemusic.extractors.netease import NetEaseExtractor
    from applemusic.extractors.qqmusic import QQMusicExtractor
    from applemusic.extractors.spotify import SpotifyExtractor
    from applemusic.extractors.local_file import LocalFileExtractor

    s = source_input.strip()

    # Ambiguous purely numeric ID: try NetEase first, fallback to QQ Music
    if s.isdigit() and len(s) >= 6:
        return FallbackExtractor(NetEaseExtractor(), QQMusicExtractor())

    extractors = [
        NetEaseExtractor(),
        QQMusicExtractor(),
        SpotifyExtractor(),
        LocalFileExtractor(),
    ]

    for ext in extractors:
        if ext.can_handle(s):
            return ext

    return None
