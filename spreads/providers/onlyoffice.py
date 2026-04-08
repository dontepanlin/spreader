"""
OnlyOffice provider implementation.
"""

import csv
import io
import json
import re
from typing import Optional
from urllib.parse import urlparse, parse_qs

import aiohttp

from spreads.providers.base import (
    BaseProvider,
    SpreadsheetData,
    ProviderError,
    AuthenticationError,
    RateLimitError,
    NotFoundError,
)


class OnlyOfficeProvider(BaseProvider):
    """
    OnlyOffice Docs provider.
    
    Supports:
    - Reading sheets from OnlyOffice documents
    - Public and authenticated documents
    - Document Server integration
    """
    
    name = "onlyoffice"
    
    # OnlyOffice Document Server conversion API endpoint (default)
    CONVERSION_API = "/docs/api/conversion"
    
    def __init__(
        self,
        server_url: Optional[str] = None,
        secret: Optional[str] = None,
        token: Optional[str] = None
    ):
        """
        Initialize OnlyOffice provider.
        
        Args:
            server_url: OnlyOffice Document Server URL
            secret: Secret key for token generation (for Document Server)
            token: Pre-generated access token for public documents
        """
        self.server_url = server_url or "http://localhost"
        self.secret = secret
        self.token = token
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
        Validate OnlyOffice document ID.
        
        Can be a URL or a document ID.
        """
        if not spreadsheet_id:
            return False
        
        # Check if it's a URL
        if spreadsheet_id.startswith(("http://", "https://")):
            return True
        
        # Check if it looks like a document ID (alphanumeric with possible special chars)
        pattern = r'^[a-zA-Z0-9_-]+$'
        return bool(re.match(pattern, spreadsheet_id))
    
    async def get_spreadsheet(
        self,
        spreadsheet_id: str,
        sheet_name: Optional[str] = None,
        **kwargs
    ) -> SpreadsheetData:
        """
        Fetch spreadsheet data from OnlyOffice.
        
        Args:
            spreadsheet_id: Document URL or ID
            sheet_name: Optional specific sheet name
            **kwargs: Additional parameters
            
        Returns:
            SpreadsheetData with CSV content
        """
        if not self.validate_spreadsheet_id(spreadsheet_id):
            raise ProviderError("Invalid OnlyOffice document ID", self.name)
        
        session = await self._get_session()
        
        try:
            # Determine if spreadsheet_id is a URL or requires Document Server
            if self._is_url(spreadsheet_id):
                # Direct URL access
                data = await self._fetch_from_url(session, spreadsheet_id, sheet_name)
            elif self.server_url and self.secret:
                # Document Server access
                data = await self._fetch_via_document_server(
                    session, spreadsheet_id, sheet_name
                )
            else:
                raise ProviderError(
                    "Either provide a document URL or configure Document Server",
                    self.name
                )
            
            return data
            
        except aiohttp.ClientResponseError as e:
            if e.status in (401, 403):
                raise AuthenticationError(f"Authentication failed: {e.message}", self.name)
            elif e.status == 404:
                raise NotFoundError(f"Document not found: {spreadsheet_id}", self.name)
            elif e.status == 429:
                raise RateLimitError(f"Rate limit exceeded: {e.message}", self.name)
            else:
                raise ProviderError(f"API error: {e.status} {e.message}", self.name)
        except aiohttp.ClientError as e:
            raise ProviderError(f"Request failed: {str(e)}", self.name)
    
    async def _fetch_from_url(
        self,
        session: aiohttp.ClientSession,
        document_url: str,
        sheet_name: Optional[str]
    ) -> SpreadsheetData:
        """Fetch spreadsheet from a direct URL."""
        # OnlyOffice documents can be exported via their web interface
        # This requires the document to be publicly accessible
        
        # Try to get the document as CSV directly if it's an export URL
        if "export" in document_url or "format=csv" in document_url:
            async with session.get(document_url) as resp:
                resp.raise_for_status()
                csv_content = await resp.text()
                
                return SpreadsheetData(
                    csv_content=csv_content,
                    sheet_name=sheet_name or "Sheet1",
                    total_sheets=1
                )
        
        # For regular URLs, we need to use the Document Server
        # or convert the URL to a format we can process
        raise ProviderError(
            "Direct URL access requires Document Server configuration",
            self.name
        )
    
    async def _fetch_via_document_server(
        self,
        session: aiohttp.ClientSession,
        document_id: str,
        sheet_name: Optional[str]
    ) -> SpreadsheetData:
        """Fetch spreadsheet via OnlyOffice Document Server."""
        # Generate token for document access
        token = self._generate_token(document_id)
        
        # Build the edit URL
        edit_url = f"{self.server_url}/docs/api/?url={document_id}&token={token}"
        
        # Request conversion to CSV
        conversion_url = f"{self.server_url}{self.CONVERSION_API}"
        
        payload = {
            "url": document_id,
            "token": token,
            "format": "csv",
        }
        
        try:
            async with session.post(conversion_url, json=payload) as resp:
                if resp.status == 200:
                    result = await resp.json()
                    
                    if result.get("error"):
                        raise ProviderError(
                            f"Conversion failed: {result.get('error')}",
                            self.name
                        )
                    
                    # Get the converted file
                    download_url = result.get("url")
                    if not download_url:
                        raise ProviderError("No download URL in conversion response", self.name)
                    
                    async with session.get(download_url) as download_resp:
                        download_resp.raise_for_status()
                        csv_content = await download_resp.text()
                        
                        return SpreadsheetData(
                            csv_content=csv_content,
                            sheet_name=sheet_name or "Sheet1",
                            total_sheets=1
                        )
                else:
                    raise ProviderError(
                        f"Document Server returned status {resp.status}",
                        self.name
                    )
        except aiohttp.ContentTypeError:
            # Some servers return the CSV directly
            csv_content = await session.get(conversion_url, json=payload)
            return SpreadsheetData(
                csv_content=csv_content,
                sheet_name=sheet_name or "Sheet1",
                total_sheets=1
            )
    
    async def list_sheets(self, spreadsheet_id: str) -> list[str]:
        """
        List all sheet names in an OnlyOffice document.
        
        Args:
            spreadsheet_id: Document URL or ID
            
        Returns:
            List of sheet names
        """
        if not self.validate_spreadsheet_id(spreadsheet_id):
            raise ProviderError("Invalid OnlyOffice document ID", self.name)
        
        # OnlyOffice doesn't have a direct API to list sheets
        # We need to fetch the document metadata or parse the file
        # For now, return a default implementation
        
        if not self.server_url or not self.secret:
            raise ProviderError(
                "Document Server required to list sheets",
                self.name
            )
        
        session = await self._get_session()
        token = self._generate_token(spreadsheet_id)
        
        # Request document info
        info_url = f"{self.server_url}/docs/api/info"
        
        payload = {
            "url": spreadsheet_id,
            "token": token,
        }
        
        try:
            async with session.post(info_url, json=payload) as resp:
                resp.raise_for_status()
                data = await resp.json()
                
                # Extract sheet names from the response
                # The structure depends on the Document Server version
                sheets = data.get("sheets", [])
                if isinstance(sheets, list):
                    return [
                        sheet.get("name", f"Sheet{i}")
                        for i, sheet in enumerate(sheets)
                    ]
                
                return ["Sheet1"]  # Default fallback
                
        except Exception:
            # Fallback: return default sheet name
            return ["Sheet1"]
    
    def _generate_token(self, document_id: str) -> str:
        """
        Generate a JWT token for document access.
        
        In production, use proper JWT library with HMAC-SHA256.
        """
        import hmac
        import hashlib
        import time
        
        # Simple token generation (for demonstration)
        # In production, use PyJWT or similar
        payload = {
            "docId": document_id,
            "exp": int(time.time()) + 3600,  # 1 hour expiry
            "iat": int(time.time()),
        }
        
        # Create a simple HMAC-based token
        payload_str = json.dumps(payload, sort_keys=True)
        signature = hmac.new(
            self.secret.encode(),
            payload_str.encode(),
            hashlib.sha256
        ).hexdigest()
        
        return f"{payload_str}.{signature}"
    
    @staticmethod
    def _is_url(s: str) -> bool:
        """Check if string is a URL."""
        try:
            result = urlparse(s)
            return all([result.scheme, result.netloc])
        except Exception:
            return False
    
    @staticmethod
    def _values_to_csv(values: list[list]) -> str:
        """Convert 2D array to CSV string."""
        output = io.StringIO()
        writer = csv.writer(output)
        writer.writerows(values)
        return output.getvalue()
