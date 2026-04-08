"""
Provider modules for different spreadsheet services.
"""

from spreads.providers.base import BaseProvider
from spreads.providers.google import GoogleDocsProvider
from spreads.providers.onlyoffice import OnlyOfficeProvider
from spreads.providers.nextcloud import NextcloudProvider

__all__ = [
    "BaseProvider",
    "GoogleDocsProvider",
    "OnlyOfficeProvider",
    "NextcloudProvider",
]
