"""
Main entry point for the spreadsheet proxy server.
"""

import argparse

import uvicorn

from spreads.settings import settings


def main():
    """Run the FastAPI server."""
    # Load settings from environment variables
    
    # Import and create app with configuration
    from spreads.server import create_app
    
    app = create_app(settings=settings)
    
    # Print configuration
    print("=" * 60)
    print("Spreadsheet Proxy Server")
    print("=" * 60)
    print(f"Host: {settings.host}")
    print(f"Port: {settings.port}")
    
    providers = []
    if settings.google_api_key:
        providers.append("Google Sheets")
    if settings.onlyoffice_base_url:
        providers.append("OnlyOffice")
    if settings.nextcloud_base_url:
        providers.append("Nextcloud")
    
    if providers:
        print(f"Providers: {', '.join(providers)}")
    else:
        print("Providers: None configured")
        print("\nConfigure providers using environment variables or command-line args:")
        print("  --google-api-key <key>         Google Sheets API key")
        print("  --onlyoffice-server <url>      OnlyOffice Document Server URL")
        print("  --nextcloud-server <url>       Nextcloud server URL")
    
    print(f"Cache TTL: {settings.cache_ttl}s")
    print(f"Cache Max Size: {settings.cache_max_size}")
    print("=" * 60)
    print()
    
    # Run server
    uvicorn.run(
        "spreads.server:app",
        host=settings.host,
        port=settings.port,
        log_level="info",
    )


if __name__ == "__main__":
    main()
