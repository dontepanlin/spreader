# Spreadsheet Proxy

A transparent CSV access layer for online spreadsheets. This proxy server provides unified access to different spreadsheet providers (Google Sheets, OnlyOffice, etc.) with built-in caching to prevent rate limiting.

## Features

- **Multi-provider support**: Google Sheets, OnlyOffice, and extensible architecture for more providers
- **Transparent CSV access**: All spreadsheets are served as CSV format
- **Built-in caching**: Reduces API calls and prevents rate limiting
- **FastAPI backend**: Modern, async Python web framework
- **aiohttp client**: Efficient async HTTP requests

## Architecture

```
┌─────────────────────────────────────────────────────────────┐
│                     FastAPI Server                          │
│  ┌─────────────────────────────────────────────────────┐   │
│  │                    Cache Layer                      │   │
│  │  - TTL-based expiration                             │   │
│  │  - Configurable max size                            │   │
│  │  - Async-safe operations                            │   │
│  └─────────────────────────────────────────────────────┘   │
│                          │                                  │
│  ┌───────────────────────┴───────────────────────┐         │
│  │              Provider Registry                │         │
│  │  ┌──────────────┐  ┌──────────────┐          │         │
│  │  │   Google     │  │  OnlyOffice  │  ...     │         │
│  │  │  Provider    │  │  Provider    │          │         │
│  │  └──────────────┘  └──────────────┘          │         │
│  └───────────────────────────────────────────────┘         │
└─────────────────────────────────────────────────────────────┘
```

## Installation

```bash
# Install dependencies
pip install -e .

# Or with development dependencies
pip install -e ".[dev]"
```

## Usage

### Basic Usage

```bash
# Run with environment variables
export GOOGLE_API_KEY="your-api-key"
python -m spreads.main

# Or with command-line arguments
python -m spreads.main --google-api-key "your-api-key" --port 8000
```

### Configuration Options

Configuration is managed through Pydantic settings, which automatically loads from environment variables or a `.env` file.

| Option | Environment Variable | Default | Description |
|--------|---------------------|---------|-------------|
| `--host` | `HOST` | `0.0.0.0` | Server host |
| `--port` | `PORT` | `8000` | Server port |
| `--google-api-key` | `GOOGLE_API_KEY` | - | Google Sheets API key |
| `--cache-ttl` | `CACHE_TTL` | `300` | Cache TTL in seconds |
| `--cache-max-size` | `CACHE_MAX_SIZE` | `1000` | Maximum cache entries |

#### OnlyOffice Settings

| Option | Environment Variable | Default | Description |
|--------|---------------------|---------|-------------|
| `--onlyoffice-server` | `ONLYOFFICE_BASE_URL` | - | OnlyOffice Document Server URL |
| `--onlyoffice-secret` | `ONLYOFFICE_SECRET` | - | OnlyOffice secret key |
| | `ONLYOFFICE_CONVERSION_TIMEOUT` | `30` | Conversion timeout in seconds |

#### Nextcloud Settings

| Option | Environment Variable | Default | Description |
|--------|---------------------|---------|-------------|
| `--nextcloud-server` | `NEXTCLOUD_BASE_URL` | - | Nextcloud server URL |
| | `NEXTCLOUD_USERNAME` | - | Nextcloud username |
| | `NEXTCLOUD_PASSWORD` | - | Nextcloud password/app password |
| | `NEXTCLOUD_USE_WEBDAV` | `true` | Use WebDAV for file access |

### Using a .env File

Create a `.env` file in the project root:

```env
# Server settings
HOST=0.0.0.0
PORT=8000

# Cache settings
CACHE_TTL=300
CACHE_MAX_SIZE=1000

# Google Sheets
GOOGLE_API_KEY=your-google-api-key
GOOGLE_USE_PUBLIC_EXPORT=true

# OnlyOffice
ONLYOFFICE_BASE_URL=https://docs.example.com
ONLYOFFICE_SECRET=your-secret-key
ONLYOFFICE_CONVERSION_TIMEOUT=30

# Nextcloud
NEXTCLOUD_BASE_URL=https://nextcloud.example.com
NEXTCLOUD_USERNAME=your-username
NEXTCLOUD_PASSWORD=your-app-password
NEXTCLOUD_USE_WEBDAV=true
```

## API Endpoints

### Get Spreadsheet as CSV

```
GET /csv/{provider}/{spreadsheet_id}
```

**Parameters:**
- `provider`: Provider name (`google`, `onlyoffice`)
- `spreadsheet_id`: Spreadsheet/document identifier
- `sheet` (optional): Specific sheet name
- `bypass_cache` (optional): Bypass cache (default: `false`)

**Example:**
```bash
curl "http://localhost:8000/csv/google/1BxiMVs0XRA5nFMdKvBdBZjGMUUqptlbs74OgvE2upms?sheet=Sheet1"
```

### List Sheets

```
GET /sheets/{provider}/{spreadsheet_id}
```

**Example:**
```bash
curl "http://localhost:8000/sheets/google/1BxiMVs0XRA5nFMdKvBdBZjGMUUqptlbs74OgvE2upms"
```

### Cache Management

```
GET /cache/stats          # Get cache statistics
POST /cache/clear         # Clear all cache
DELETE /cache/{provider}/{spreadsheet_id}  # Invalidate specific cache
```

## Adding New Providers

To add a new provider, create a class that implements `BaseProvider`:

```python
from spreads.providers.base import BaseProvider, SpreadsheetData

class MyProvider(BaseProvider):
    name = "myprovider"
    
    async def get_spreadsheet(self, spreadsheet_id: str, sheet_name: str = None):
        # Fetch data from your provider
        # Return SpreadsheetData with csv_content, sheet_name, total_sheets
        pass
    
    async def list_sheets(self, spreadsheet_id: str) -> list[str]:
        # Return list of sheet names
        pass
    
    def validate_spreadsheet_id(self, spreadsheet_id: str) -> bool:
        # Validate the ID format
        pass
```

Then register it in the server:

```python
from spreads.server import register_provider

my_provider = MyProvider()
register_provider("myprovider", my_provider)
```

## License

MIT
