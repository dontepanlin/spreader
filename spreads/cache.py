"""
Cache mechanism for spreadsheet providers.

This module provides caching to reduce API calls and prevent rate limiting.
"""

import asyncio
import hashlib
import json
import time
from typing import Any, Callable, Optional, TypeVar
from dataclasses import dataclass, field
from datetime import datetime, timedelta

T = TypeVar("T")


@dataclass
class CacheEntry:
    """Represents a cached value with metadata."""

    value: Any
    created_at: float
    expires_at: float
    hits: int = 0


class Cache:
    """
    Async cache with TTL support for spreadsheet data.

    Features:
    - Time-to-live (TTL) based expiration
    - Cache hit tracking
    - Async-safe operations
    - Memory-efficient cleanup
    """

    def __init__(
        self,
        default_ttl: int = 300,  # 5 minutes default
        max_size: int = 1000,
        cleanup_interval: int = 60,  # Cleanup every 60 seconds
    ):
        self._cache: dict[str, CacheEntry] = {}
        self.default_ttl = default_ttl
        self.max_size = max_size
        self.cleanup_interval = cleanup_interval
        self._lock = asyncio.Lock()
        self._last_cleanup = time.time()
        self._cleanup_task: Optional[asyncio.Task] = None

    def _generate_key(
        self, provider: str, spreadsheet_id: str, sheet_name: Optional[str] = None
    ) -> str:
        """Generate a unique cache key."""
        key_parts = [provider, spreadsheet_id, sheet_name or "all"]
        key_string = "|".join(key_parts)
        return hashlib.md5(key_string.encode()).hexdigest()

    async def get(
        self, provider: str, spreadsheet_id: str, sheet_name: Optional[str] = None
    ) -> Optional[Any]:
        """
        Get a value from cache.

        Args:
            provider: Provider name
            spreadsheet_id: Spreadsheet identifier
            sheet_name: Optional sheet name

        Returns:
            Cached value if found and not expired, None otherwise
        """
        key = self._generate_key(provider, spreadsheet_id, sheet_name)

        async with self._lock:
            await self._maybe_cleanup()

            entry = self._cache.get(key)
            if entry is None:
                return None

            # Check expiration
            if time.time() > entry.expires_at:
                del self._cache[key]
                return None

            # Increment hit counter
            entry.hits += 1
            return entry.value

    async def set(
        self,
        provider: str,
        spreadsheet_id: str,
        value: Any,
        sheet_name: Optional[str] = None,
        ttl: Optional[int] = None,
    ) -> None:
        """
        Set a value in cache.

        Args:
            provider: Provider name
            spreadsheet_id: Spreadsheet identifier
            value: Value to cache
            sheet_name: Optional sheet name
            ttl: Time-to-live in seconds (uses default if not specified)
        """
        key = self._generate_key(provider, spreadsheet_id, sheet_name)
        ttl = ttl or self.default_ttl

        async with self._lock:
            await self._maybe_cleanup()

            # Evict oldest entries if at max size
            while len(self._cache) >= self.max_size:
                await self._evict_oldest()

            entry = CacheEntry(
                value=value,
                created_at=time.time(),
                expires_at=time.time() + ttl,
                hits=0,
            )
            self._cache[key] = entry

    async def invalidate(
        self, provider: str, spreadsheet_id: str, sheet_name: Optional[str] = None
    ) -> bool:
        """
        Invalidate a cached entry.

        Args:
            provider: Provider name
            spreadsheet_id: Spreadsheet identifier
            sheet_name: Optional sheet name (None invalidates all sheets)

        Returns:
            True if entry was removed, False if not found
        """
        key = self._generate_key(provider, spreadsheet_id, sheet_name)

        async with self._lock:
            if key in self._cache:
                del self._cache[key]
                return True
            return False

    async def invalidate_provider(self, provider: str) -> int:
        """
        Invalidate all cache entries for a provider.

        Args:
            provider: Provider name

        Returns:
            Number of entries removed
        """
        async with self._lock:
            # Clear all entries (simple approach - could be optimized with provider tagging)
            removed = len(self._cache)
            self._cache.clear()
            return removed

    async def clear(self) -> None:
        """Clear all cache entries."""
        async with self._lock:
            self._cache.clear()

    async def _maybe_cleanup(self) -> None:
        """Perform cleanup if interval has passed."""
        current_time = time.time()
        if current_time - self._last_cleanup >= self.cleanup_interval:
            await self._cleanup()
            self._last_cleanup = current_time

    async def _cleanup(self) -> None:
        """Remove expired entries."""
        current_time = time.time()
        expired_keys = [
            key for key, entry in self._cache.items() if current_time > entry.expires_at
        ]
        for key in expired_keys:
            del self._cache[key]

    async def _evict_oldest(self) -> None:
        """Evict the oldest entry (LRU-like based on creation time)."""
        if not self._cache:
            return

        oldest_key = min(self._cache.items(), key=lambda x: x[1].created_at)[0]
        del self._cache[oldest_key]

    def get_stats(self) -> dict:
        """Get cache statistics."""
        current_time = time.time()
        active_entries = [
            entry for entry in self._cache.values() if current_time <= entry.expires_at
        ]

        return {
            "total_entries": len(self._cache),
            "active_entries": len(active_entries),
            "expired_entries": len(self._cache) - len(active_entries),
            "total_hits": sum(entry.hits for entry in active_entries),
            "max_size": self.max_size,
            "default_ttl": self.default_ttl,
        }


class CachedProvider:
    """
    Decorator class that adds caching to any provider.

    Usage:
        provider = CachedProvider(GoogleDocsProvider(api_key="..."), cache=cache)
    """

    def __init__(self, provider, cache: Cache, cache_ttl: int = 300):
        self._provider = provider
        self._cache = cache
        self._cache_ttl = cache_ttl

    @property
    def name(self) -> str:
        return self._provider.name

    async def get_spreadsheet(
        self,
        spreadsheet_id: str,
        sheet_name: Optional[str] = None,
        bypass_cache: bool = False,
        **kwargs,
    ):
        """Get spreadsheet with caching."""
        if bypass_cache:
            return await self._provider.get_spreadsheet(
                spreadsheet_id, sheet_name, **kwargs
            )

        # Try cache first
        cached = await self._cache.get(self.name, spreadsheet_id, sheet_name)
        if cached is not None:
            return cached

        # Fetch from provider
        result = await self._provider.get_spreadsheet(
            spreadsheet_id, sheet_name, **kwargs
        )

        # Cache the result
        await self._cache.set(
            self.name, spreadsheet_id, result, sheet_name, ttl=self._cache_ttl
        )

        return result

    async def list_sheets(
        self, spreadsheet_id: str, bypass_cache: bool = False
    ) -> list[str]:
        """List sheets with caching."""
        if bypass_cache:
            return await self._provider.list_sheets(spreadsheet_id)

        # Try cache first
        cached = await self._cache.get(self.name, spreadsheet_id, sheet_name=None)
        if cached is not None:
            return cached

        # Fetch from provider
        result = await self._provider.list_sheets(spreadsheet_id)

        # Cache the result
        await self._cache.set(
            self.name, spreadsheet_id, result, sheet_name=None, ttl=self._cache_ttl
        )

        return result

    def validate_spreadsheet_id(self, spreadsheet_id: str) -> bool:
        """Delegate to underlying provider."""
        return self._provider.validate_spreadsheet_id(spreadsheet_id)
