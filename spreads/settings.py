"""
Pydantic settings for the spreadsheet proxy application.

This module centralizes all configuration using Pydantic's BaseSettings,
which automatically loads values from environment variables.
"""

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Application settings loaded from environment variables."""

    model_config = SettingsConfigDict(
        cli_parse_args=True,
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )

    debug: bool = False

    # Server settings
    host: str = "0.0.0.0"
    port: int = 8000

    # Cache settings
    cache_ttl: int = 300  # Default cache TTL in seconds
    cache_max_size: int = 1000  # Maximum number of cached items

    # Google Sheets settings
    google_api_key: str = ""
    google_use_public_export: bool = True  # Fallback to public export URLs

    # OnlyOffice settings
    onlyoffice_base_url: str = ""
    onlyoffice_secret: str = ""
    onlyoffice_conversion_timeout: int = 30  # Timeout for conversion in seconds

    # Nextcloud settings
    nextcloud_base_url: str = ""
    nextcloud_username: str = ""
    nextcloud_password: str = ""
    nextcloud_use_webdav: bool = True  # Use WebDAV for file access


# Global settings instance
settings = Settings()
