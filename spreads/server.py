"""
FastAPI server for spreadsheet proxy.
"""
import csv
from typing import Optional, Any
from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException, Query, Header
from fastapi.responses import PlainTextResponse, Response
from fastapi.middleware.cors import CORSMiddleware

from spreads.providers.base import (
    BaseProvider,
    ProviderError,
    AuthenticationError,
    RateLimitError,
    NotFoundError,
)
from spreads.providers.google import GoogleDocsProvider
from spreads.providers.onlyoffice import OnlyOfficeProvider
from spreads.providers.nextcloud import NextcloudProvider
from spreads.cache import Cache, CachedProvider
from spreads.settings import Settings


class CsvResponse(Response):
    media_type="text/csv"

    def render(self, content: Any) -> bytes:
        csv.DictWriter
        csv.dump

# Provider registry
PROVIDERS: dict[str, BaseProvider] = {}


def register_provider(name: str, provider: BaseProvider) -> None:
    """Register a provider."""
    PROVIDERS[name] = provider


def get_provider(name: str) -> Optional[BaseProvider]:
    """Get a provider by name."""
    return PROVIDERS.get(name)


def get_all_providers() -> list[str]:
    """Get all registered provider names."""
    return list(PROVIDERS.keys())


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Application lifespan handler for cleanup."""
    # Startup
    yield
    # Shutdown - close provider sessions
    for provider in PROVIDERS.values():
        if hasattr(provider, "close"):
            await provider.close()


def create_app(settings: Settings) -> FastAPI:
    """
    Create and configure the FastAPI application.
    
    Args:
        settings: Application settings from Pydantic
        
    Returns:
        Configured FastAPI application
    """
    # Initialize cache
    cache = Cache(default_ttl=settings.cache_ttl, max_size=settings.cache_max_size)
    
    # Initialize providers
    providers_config = []
    
    if settings.google_api_key:
        google_provider = GoogleDocsProvider(
            api_key=settings.google_api_key,
            use_public_export=settings.google_use_public_export,
        )
        cached_google = CachedProvider(google_provider, cache, settings.cache_ttl)
        register_provider("google", cached_google)
        providers_config.append("google")
    
    if settings.onlyoffice_base_url:
        onlyoffice_provider = OnlyOfficeProvider(
            server_url=settings.onlyoffice_base_url,
            secret=settings.onlyoffice_secret,
            conversion_timeout=settings.onlyoffice_conversion_timeout,
        )
        cached_onlyoffice = CachedProvider(onlyoffice_provider, cache, settings.cache_ttl)
        register_provider("onlyoffice", cached_onlyoffice)
        providers_config.append("onlyoffice")
    
    if settings.nextcloud_base_url:
        nextcloud_provider = NextcloudProvider(
            server_url=settings.nextcloud_base_url,
            username=settings.nextcloud_username,
            password=settings.nextcloud_password,
            access_token=settings.nextcloud_password,  # Use password as access token for backward compatibility
            use_webdav=settings.nextcloud_use_webdav,
        )
        cached_nextcloud = CachedProvider(nextcloud_provider, cache, settings.cache_ttl)
        register_provider("nextcloud", cached_nextcloud)
        providers_config.append("nextcloud")
    
    # Create FastAPI app
    app = FastAPI(
        title="Spreadsheet Proxy",
        description="Transparent CSV access to online spreadsheets",
        version="0.1.0",
        lifespan=lifespan,
    )
    
    # Add CORS middleware
    app.add_middleware(
        CORSMiddleware,
        allow_origins=["*"],
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )
    
    @app.get("/")
    async def root():
        """Root endpoint with API info."""
        return {
            "name": "Spreadsheet Proxy",
            "version": "0.1.0",
            "providers": providers_config,
            "endpoints": [
                "/csv/{provider}/{spreadsheet_id}",
                "/sheets/{provider}/{spreadsheet_id}",
                "/providers",
                "/cache/stats",
                "/cache/clear",
            ],
        }
    
    @app.get("/providers")
    async def list_providers():
        """List all available providers."""
        return {"providers": get_all_providers()}
    
    @app.get(
        "/csv/{provider}/{spreadsheet_id}",
        response_class=CsvResponse,
    )
    async def get_csv(
        provider_name: str,
        spreadsheet_id: str,
        sheet: Optional[str] = Query(None, description="Specific sheet name"),
        bypass_cache: bool = Query(False, description="Bypass cache"),
        x_provider_key: Optional[str] = Header(None, description="Provider API key"),
    ):
        """
        Get spreadsheet data as CSV.
        
        Args:
            provider_name: Provider name (google, onlyoffice, etc.)
            spreadsheet_id: Spreadsheet/document identifier
            sheet: Optional specific sheet name
            bypass_cache: Whether to bypass cache
            x_provider_key: Optional API key override
            
        Returns:
            CSV content of the spreadsheet
        """
        provider = get_provider(provider_name)
        if not provider:
            raise HTTPException(
                status_code=404,
                detail=f"Provider '{provider_name}' not found. Available: {get_all_providers()}",
            )
        
        try:
            # Check for API key override
            if x_provider_key and provider_name == "google":
                # Create a temporary provider with the provided key
                temp_provider = GoogleDocsProvider(api_key=x_provider_key)
                cached_temp = CachedProvider(temp_provider, cache, settings.cache_ttl)
                data = await cached_temp.get_spreadsheet(
                    spreadsheet_id, sheet, bypass_cache=bypass_cache
                )
            else:
                data = await provider.get_spreadsheet(
                    spreadsheet_id, sheet, bypass_cache=bypass_cache
                )
            
            # Set CSV filename header
            return PlainTextResponse(
                content=data.csv_content,
                headers={
                    "Content-Disposition": f'attachment; filename="{data.sheet_name}.csv"',
                },
            )
            
        except AuthenticationError as e:
            raise HTTPException(status_code=401, detail=str(e))
        except NotFoundError as e:
            raise HTTPException(status_code=404, detail=str(e))
        except RateLimitError as e:
            raise HTTPException(status_code=429, detail=str(e))
        except ProviderError as e:
            raise HTTPException(status_code=502, detail=str(e))
    
    @app.get("/sheets/{provider}/{spreadsheet_id}")
    async def list_sheets(
        provider_name: str,
        spreadsheet_id: str,
        bypass_cache: bool = Query(False, description="Bypass cache"),
    ):
        """
        List all sheets in a spreadsheet.
        
        Args:
            provider_name: Provider name
            spreadsheet_id: Spreadsheet/document identifier
            bypass_cache: Whether to bypass cache
            
        Returns:
            List of sheet names
        """
        provider = get_provider(provider_name)
        if not provider:
            raise HTTPException(
                status_code=404,
                detail=f"Provider '{provider_name}' not found. Available: {get_all_providers()}",
            )
        
        try:
            sheets = await provider.list_sheets(spreadsheet_id, bypass_cache=bypass_cache)
            return {
                "provider": provider_name,
                "spreadsheet_id": spreadsheet_id,
                "sheets": sheets,
            }
        except AuthenticationError as e:
            raise HTTPException(status_code=401, detail=str(e))
        except NotFoundError as e:
            raise HTTPException(status_code=404, detail=str(e))
        except RateLimitError as e:
            raise HTTPException(status_code=429, detail=str(e))
        except ProviderError as e:
            raise HTTPException(status_code=502, detail=str(e))
    
    @app.get("/cache/stats")
    async def cache_stats():
        """Get cache statistics."""
        return cache.get_stats()
    
    @app.post("/cache/clear")
    async def clear_cache():
        """Clear all cache entries."""
        await cache.clear()
        return {"message": "Cache cleared"}
    
    @app.delete("/cache/{provider}/{spreadsheet_id}")
    async def invalidate_cache(
        provider_name: str,
        spreadsheet_id: str,
        sheet: Optional[str] = Query(None, description="Specific sheet name"),
    ):
        """
        Invalidate cache for a specific spreadsheet.
        
        Args:
            provider_name: Provider name
            spreadsheet_id: Spreadsheet/document identifier
            sheet: Optional specific sheet name
        """
        provider = get_provider(provider_name)
        if not provider:
            raise HTTPException(
                status_code=404,
                detail=f"Provider '{provider_name}' not found",
            )
        
        await cache.invalidate(provider_name, spreadsheet_id, sheet)
        return {"message": "Cache invalidated"}
    
    return app


# Default app instance (configured via environment variables)
app = create_app(settings=Settings())
