"""YouTube Data API v3 metadata for resolve_video (design §5): availability, permission, duration, version.

Uses only the standard library. One videos.list call per video (1 quota unit; the API has a free daily quota).
Sends only the video ID. Requires YOUTUBE_API_KEY (a Google Cloud API key with the YouTube Data API enabled).
"""

from __future__ import annotations

import json
import re
import urllib.error
import urllib.parse
import urllib.request

from ..errors import ConfigurationError, OutputValidationError, ProviderError
from ..live.video_records import VideoMetadata
from .credentials import require_secret

_ENDPOINT = "https://www.googleapis.com/youtube/v3/videos"


def iso_duration_ms(value: str) -> int:
    """Convert an ISO 8601 duration such as PT1H2M3S into milliseconds."""
    match = re.fullmatch(r"P(?:(\d+)D)?T?(?:(\d+)H)?(?:(\d+)M)?(?:(\d+)S)?", value or "")
    if not match or not any(match.groups()):
        raise OutputValidationError("YouTube returned an unreadable duration.")
    days, hours, minutes, seconds = (int(part or 0) for part in match.groups())
    return (((days * 24 + hours) * 60 + minutes) * 60 + seconds) * 1000


def metadata_from_item(video_id: str, item: dict | None) -> VideoMetadata:
    """Map a videos.list item to explicit availability and permission flags."""
    if item is None:
        # Unknown, private or deleted videos are not returned by the API.
        return VideoMetadata(video_id, 1, "unavailable", False, False, False, True)
    status, details = item.get("status") or {}, item.get("contentDetails") or {}
    age_restricted = (details.get("contentRating") or {}).get("ytRating") == "ytAgeRestricted"
    return VideoMetadata(
        video_id=video_id,
        duration_ms=iso_duration_ms(details.get("duration", "")),
        source_version=str(item.get("etag") or "unknown"),
        available=status.get("uploadStatus") == "processed",
        public=status.get("privacyStatus") == "public",
        permitted=bool(status.get("embeddable")) and not age_restricted,
        supports_clipping=True,  # Gemini accepts start/end offsets for YouTube URLs
    )


class YouTubeConfigurationError(ConfigurationError):
    """No YouTube credential was provided."""


class YouTubeAccessError(ProviderError):
    """YouTube metadata access is unavailable or unconfigured."""


class YouTubeDataMetadata:
    """Resolve public video metadata. Inject `fetch` in tests; the default performs one HTTPS GET."""

    def __init__(self, *, api_key: str | None = None, fetch=None, timeout_seconds: int = 20) -> None:
        self._key = api_key
        self._needs_key = fetch is None
        self._fetch = fetch or self._http_get
        self.timeout_seconds = timeout_seconds

    def _http_get(self, url: str) -> dict:
        try:
            with urllib.request.urlopen(url, timeout=self.timeout_seconds) as response:
                return json.loads(response.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            if exc.code in (400, 403):
                raise YouTubeAccessError("YouTube Data API refused access.") from None
            raise ProviderError(f"YouTube Data API error {exc.code}.") from exc

    def resolve(self, video_id: str) -> VideoMetadata:
        if not re.fullmatch(r"[A-Za-z0-9_-]{11}", video_id or ""):
            raise ConfigurationError("Expected a canonical YouTube ID.")
        try:
            key = self._key or (require_secret("YOUTUBE_API_KEY") if self._needs_key else "")
        except ConfigurationError:
            raise YouTubeConfigurationError("YOUTUBE_API_KEY is missing.") from None
        query = urllib.parse.urlencode({"id": video_id, "part": "contentDetails,status", "key": key})
        payload = self._fetch(f"{_ENDPOINT}?{query}")
        items = payload.get("items") if isinstance(payload, dict) else None
        if not isinstance(items, list):
            raise OutputValidationError("YouTube Data API returned an unexpected payload.")
        return metadata_from_item(video_id, next((item for item in items if item.get("id") == video_id), None))
