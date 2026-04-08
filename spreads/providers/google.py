"""
Google Docs/Sheets provider implementation.
"""

import csv
import io
from typing import Optional

import aiohttp

from spreads.providers.base import (
    BaseProvider,
    SpreadsheetData,
    ProviderError,
    AuthenticationError,
    RateLimitError,
    NotFoundError,
)


class GoogleDocsProvider(BaseProvider):
    """
    Google Sheets provider using the Google Sheets API.
    
    Supports:
    - Reading sheets as CSV
    - Listing all sheets in a spreadsheet
    - Public and authenticated spreadsheets
    """
    
    name = "google"
    API_BASE_URL = "https://sheets.googleapis.com/v4/spreadsheets"
    PUBLIC_EXPORT_URL = "https://docs.google.com/spreadsheets/d/{id}/export"
    
    def __init__(self, api_key: Optional[str] = None):
        """
        Initialize Google Docs provider.
        
        Args:
            api_key: Google API key for authenticated requests.
                    If not provided, uses public export URLs.
        """
        self.api_key = api_key
        self._session: Optional[aiohttp.ClientSession] = None
    
    async def _get_session(self) -> aiohttp.ClientSession:
        """Get or create aiohttp session."""
        if self._session is None or self._session.closed:
            self._session = aiohttp.ClientSession()
        return self._session
    
    async def close(self) -> None:
        """Close the session."""
        if self._session and not self._session.closed:
            await self._session.close()
    
    def validate_spreadsheet_id(self, spreadsheet_id: str) -> bool:
        """
        Validate Google Sheets ID format.
        
        Google Sheets IDs are typically 44-50 character alphanumeric strings.
        """
        if not spreadsheet_id:
            return False
        
        # Basic validation: alphanumeric with possible dashes and underscores
        import re
        pattern = r'^[a-zA-Z0-9_-]{40,60}$'
        return bool(re.match(pattern, spreadsheet_id))
    
    async def get_spreadsheet(
        self,
        spreadsheet_id: str,
        sheet_name: Optional[str] = None,
        **kwargs
    ) -> SpreadsheetData:
        """
        Fetch spreadsheet data from Google Sheets.
        
        Args:
            spreadsheet_id: Google Sheets document ID
            sheet_name: Optional specific sheet name
            **kwargs: Additional parameters
            
        Returns:
            SpreadsheetData with CSV content
        """
        if not self.validate_spreadsheet_id(spreadsheet_id):
            raise ProviderError("Invalid Google Sheets ID", self.name)
        
        session = await self._get_session()
        
        try:
            if self.api_key:
                # Use Google Sheets API
                data = await self._fetch_via_api(session, spreadsheet_id, sheet_name)
            else:
                # Use public export URL
                data = await self._fetch_public_export(session, spreadsheet_id, sheet_name)
            
            return data
            
        except aiohttp.ClientResponseError as e:
            if e.status == 401 or e.status == 403:
                raise AuthenticationError(f"Authentication failed: {e.message}", self.name)
            elif e.status == 404:
                raise NotFoundError(f"Spreadsheet not found: {spreadsheet_id}", self.name)
            elif e.status == 429:
                raise RateLimitError(f"Rate limit exceeded: {e.message}", self.name)
            else:
                raise ProviderError(f"API error: {e.status} {e.message}", self.name)
        except aiohttp.ClientError as e:
            raise ProviderError(f"Request failed: {str(e)}", self.name)
    
    async def _fetch_via_api(
        self,
        session: aiohttp.ClientSession,
        spreadsheet_id: str,
        sheet_name: Optional[str]
    ) -> SpreadsheetData:
        """Fetch data using Google Sheets API."""
        url = f"{self.API_BASE_URL}/{spreadsheet_id}/values"
        params = {
            "key": self.api_key,
        }
        
        # Get spreadsheet metadata first
        metadata_url = f"{self.API_BASE_URL}/{spreadsheet_id}"
        async with session.get(metadata_url, params={"key": self.api_key}) as resp:
            resp.raise_for_status()
            metadata = await resp.json()
            
            sheets = metadata.get("sheets", [])
            total_sheets = len(sheets)
            
            if sheet_name:
                # Find the sheet index
                sheet_index = None
                for i, sheet in enumerate(sheets):
                    if sheet.get("properties", {}).get("title") == sheet_name:
                        sheet_index = i
                        break
                
                if sheet_index is None:
                    raise NotFoundError(f"Sheet '{sheet_name}' not found", self.name)
                
                range_param = sheet_name
            else:
                # Use first sheet
                if not sheets:
                    raise NotFoundError("No sheets found in spreadsheet", self.name)
                
                sheet_name = sheets[0].get("properties", {}).get("title", "Sheet1")
                range_param = sheet_name
        
        # Fetch values
        async with session.get(url, params={**params, "range": range_param}) as resp:
            resp.raise_for_status()
            data = await resp.json()
            
            # Convert to CSV
            values = data.get("values", [])
            csv_content = self._values_to_csv(values)
            
            return SpreadsheetData(
                csv_content=csv_content,
                sheet_name=sheet_name,
                total_sheets=total_sheets,
                last_modified=metadata.get("lastModified", "")
            )
    
    async def _fetch_public_export(
        self,
        session: aiohttp.ClientSession,
        spreadsheet_id: str,
        sheet_name: Optional[str]
    ) -> SpreadsheetData:
        """Fetch data using public export URL."""
        url = self.PUBLIC_EXPORT_URL.format(id=spreadsheet_id)
        params = {
            "format": "csv",
        }
        
        if sheet_name:
            params["gid"] = await self._get_sheet_gid(session, spreadsheet_id, sheet_name)
        
        async with session.get(url, params=params) as resp:
            resp.raise_for_status()
            csv_content = await resp.text()
            
            # Try to get sheet info from URL response or use defaults
            return SpreadsheetData(
                csv_content=csv_content,
                sheet_name=sheet_name or "Sheet1",
                total_sheets=1  # Can't determine without API access
            )
    
    async def _get_sheet_gid(
        self,
        session: aiohttp.ClientSession,
        spreadsheet_id: str,
        sheet_name: str
    ) -> str:
        """Get the GID for a specific sheet name."""
        # For public sheets, we need to try to get the GID
        # This is a simplified approach - in production, you might want to cache this
        url = f"https://docs.google.com/spreadsheets/d/{spreadsheet_id}/export?format=tsv"
        
        async with session.get(url) as resp:
            resp.raise_for_status()
            # GID is typically embedded in the response or we need to use API
            # For now, return empty string which exports first sheet
            # A more robust solution would parse the HTML or use the API
            return ""
    
    async def list_sheets(self, spreadsheet_id: str) -> list[str]:
        """
        List all sheet names in a Google Spreadsheet.
        
        Args:
            spreadsheet_id: Google Sheets document ID
            
        Returns:
            List of sheet names
        """
        if not self.validate_spreadsheet_id(spreadsheet_id):
            raise ProviderError("Invalid Google Sheets ID", self.name)
        
        if not self.api_key:
            # Without API key, we can't reliably list sheets
            raise ProviderError(
                "API key required to list sheets for public spreadsheets",
                self.name
            )
        
        session = await self._get_session()
        url = f"{self.API_BASE_URL}/{spreadsheet_id}"
        
        try:
            async with session.get(url, params={"key": self.api_key}) as resp:
                resp.raise_for_status()
                data = await resp.json()
                
                sheets = data.get("sheets", [])
                return [
                    sheet.get("properties", {}).get("title", f"Sheet{i}")
                    for i, sheet in enumerate(sheets)
                ]
        except aiohttp.ClientResponseError as e:
            if e.status == 404:
                raise NotFoundError(f"Spreadsheet not found: {spreadsheet_id}", self.name)
            elif e.status == 429:
                raise RateLimitError(f"Rate limit exceeded", self.name)
            else:
                raise ProviderError(f"API error: {e.status}", self.name)
    
    @staticmethod
    def _values_to_csv(values: list[list]) -> str:
        """Convert 2D array to CSV string."""
        output = io.StringIO()
        writer = csv.writer(output)
        writer.writerows(values)
        return output.getvalue()
