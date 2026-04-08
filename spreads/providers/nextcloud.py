"""
Nextcloud provider implementation.

Nextcloud stores files via WebDAV and can integrate with Collabora Online
or OnlyOffice for spreadsheet editing. This provider accesses spreadsheets
stored in Nextcloud.
"""

import csv
import io
import re
from typing import Optional
from urllib.parse import urljoin

import aiohttp

from spreads.providers.base import (
    BaseProvider,
    SpreadsheetData,
    ProviderError,
    AuthenticationError,
    RateLimitError,
    NotFoundError,
)


class NextcloudProvider(BaseProvider):
    """
    Nextcloud provider using WebDAV API.
    
    Supports:
    - Reading spreadsheet files stored in Nextcloud
    - Access via WebDAV or Nextcloud API
    - Collabora Online integration for conversion
    """
    
    name = "nextcloud"
    
    # Nextcloud API endpoints
    OCS_API = "/ocs/v2.php/apps/files/api/v1"
    PUBLIC_WEBDAV = "/public.php/webdav"
    PRIVATE_WEBDAV = "/remote.php/dav/files"
    
    def __init__(
        self,
        server_url: str,
        username: Optional[str] = None,
        password: Optional[str] = None,
        access_token: Optional[str] = None,
        collabora_url: Optional[str] = None,
        collabora_secret: Optional[str] = None,
    ):
        """
        Initialize Nextcloud provider.
        
        Args:
            server_url: Nextcloud server URL (e.g., https://nextcloud.example.com)
            username: Nextcloud username for authentication
            password: Nextcloud password
            access_token: App password or access token (alternative to username/password)
            collabora_url: Collabora Online server URL for conversion
            collabora_secret: Collabora secret for authenticated requests
        """
        self.server_url = server_url.rstrip("/")
        self.username = username
        self.password = password
        self.access_token = access_token
        self.collabora_url = collabora_url
        self.collabora_secret = collabora_secret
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
        Validate Nextcloud file path.
        
        spreadsheet_id should be a file path like /path/to/file.ods
        """
        if not spreadsheet_id:
            return False
        
        # Should start with / and end with a spreadsheet extension
        if not spreadsheet_id.startswith("/"):
            return False
        
        spreadsheet_extensions = (".ods", ".xls", ".xlsx", ".csv", ".gsheet")
        return spreadsheet_id.lower().endswith(spreadsheet_extensions)
    
    async def get_spreadsheet(
        self,
        spreadsheet_id: str,
        sheet_name: Optional[str] = None,
        **kwargs
    ) -> SpreadsheetData:
        """
        Fetch spreadsheet data from Nextcloud.
        
        Args:
            spreadsheet_id: File path in Nextcloud (e.g., /Spreadsheets/data.ods)
            sheet_name: Optional specific sheet name
            **kwargs: Additional parameters
            
        Returns:
            SpreadsheetData with CSV content
        """
        if not self.validate_spreadsheet_id(spreadsheet_id):
            raise ProviderError(
                "Invalid Nextcloud file path. Use format: /path/to/file.ods",
                self.name
            )
        
        session = await self._get_session()
        
        try:
            # Check if file is CSV (can be read directly)
            if spreadsheet_id.lower().endswith(".csv"):
                data = await self._fetch_csv_file(session, spreadsheet_id)
            else:
                # For ODS/XLSX files, try to convert via Collabora or download
                data = await self._fetch_spreadsheet_file(
                    session, spreadsheet_id, sheet_name
                )
            
            return data
            
        except aiohttp.ClientResponseError as e:
            if e.status in (401, 403):
                raise AuthenticationError(f"Authentication failed: {e.message}", self.name)
            elif e.status == 404:
                raise NotFoundError(f"File not found: {spreadsheet_id}", self.name)
            elif e.status == 429:
                raise RateLimitError(f"Rate limit exceeded: {e.message}", self.name)
            else:
                raise ProviderError(f"API error: {e.status} {e.message}", self.name)
        except aiohttp.ClientError as e:
            raise ProviderError(f"Request failed: {str(e)}", self.name)
    
    async def _get_auth_headers(self) -> dict:
        """Get authentication headers."""
        headers = {
            "OCS-APIRequest": "true",
            "Accept-Charset": "utf-8",
        }
        
        if self.access_token:
            # Use access token (app password)
            headers["Authorization"] = f"Basic {self._encode_auth(self.username or 'admin', self.access_token)}"
        elif self.username and self.password:
            headers["Authorization"] = f"Basic {self._encode_auth(self.username, self.password)}"
        
        return headers
    
    def _encode_auth(self, username: str, password: str) -> str:
        """Encode username:password for Basic auth."""
        import base64
        credentials = f"{username}:{password}"
        return base64.b64encode(credentials.encode()).decode()
    
    async def _fetch_csv_file(
        self,
        session: aiohttp.ClientSession,
        file_path: str
    ) -> SpreadsheetData:
        """Fetch a CSV file directly from Nextcloud."""
        # Use WebDAV to download the file
        webdav_path = self._get_webdav_path(file_path)
        url = urljoin(self.server_url, webdav_path)
        
        headers = await self._get_auth_headers()
        
        async with session.get(url, headers=headers) as resp:
            resp.raise_for_status()
            csv_content = await resp.text()
            
            return SpreadsheetData(
                csv_content=csv_content,
                sheet_name=self._extract_filename(file_path),
                total_sheets=1
            )
    
    async def _fetch_spreadsheet_file(
        self,
        session: aiohttp.ClientSession,
        file_path: str,
        sheet_name: Optional[str]
    ) -> SpreadsheetData:
        """Fetch and convert a spreadsheet file (ODS, XLSX, etc.)."""
        # First, get the file info
        file_info = await self._get_file_info(session, file_path)
        
        if not file_info:
            raise NotFoundError(f"File not found: {file_path}", self.name)
        
        # Try to convert via Collabora if available
        if self.collabora_url:
            try:
                return await self._convert_via_collabora(
                    session, file_path, sheet_name
                )
            except Exception as e:
                # Fallback to direct download
                self._log_warning(f"Collabora conversion failed: {e}")
        
        # Download the file and try to parse
        return await self._download_and_parse(session, file_path, sheet_name)
    
    async def _get_file_info(
        self,
        session: aiohttp.ClientSession,
        file_path: str
    ) -> Optional[dict]:
        """Get file information from Nextcloud."""
        url = urljoin(self.server_url, f"{self.OCS_API}/files/{self._encode_path(file_path)}")
        
        headers = await self._get_auth_headers()
        
        async with session.get(url, headers=headers) as resp:
            if resp.status == 404:
                return None
            resp.raise_for_status()
            
            data = await resp.json()
            return data.get("ocs", {}).get("data", [{}])[0] if data else None
    
    async def _convert_via_collabora(
        self,
        session: aiohttp.ClientSession,
        file_path: str,
        sheet_name: Optional[str]
    ) -> SpreadsheetData:
        """Convert spreadsheet via Collabora Online."""
        # Get the file URL for Collabora
        file_info = await self._get_file_info(session, file_path)
        
        # Create a download URL
        download_url = urljoin(
            self.server_url,
            f"/index.php/apps/ricochet/download?file={self._encode_path(file_path)}"
        )
        
        # Request conversion from Collabora
        convert_url = f"{self.collabora_url}/cool/wopi/discover"
        
        # For CSV export, we need to use the WOPI interface
        wopi_url = urljoin(
            self.server_url,
            f"/index.php/apps/onlyoffice/wopi/files/{file_info.get('id', 0)}"
        )
        
        # Build Collabora request
        collabora_request_url = f"{self.collabora_url}/proxy/download"
        
        payload = {
            "url": wopi_url,
            "access_token": self.collabora_secret or "",
        }
        
        if self.collabora_secret:
            payload["access_token"] = self.collabora_secret
        
        async with session.post(collabora_request_url, data=payload) as resp:
            resp.raise_for_status()
            csv_content = await resp.text()
            
            return SpreadsheetData(
                csv_content=csv_content,
                sheet_name=sheet_name or self._extract_filename(file_path),
                total_sheets=1
            )
    
    async def _download_and_parse(
        self,
        session: aiohttp.ClientSession,
        file_path: str,
        sheet_name: Optional[str]
    ) -> SpreadsheetData:
        """Download file and parse it locally."""
        webdav_path = self._get_webdav_path(file_path)
        url = urljoin(self.server_url, webdav_path)
        
        headers = await self._get_auth_headers()
        
        async with session.get(url, headers=headers) as resp:
            resp.raise_for_status()
            content = await resp.read()
            
            # Parse based on file extension
            if file_path.lower().endswith(".ods"):
                csv_content = await self._parse_ods(content)
            elif file_path.lower().endswith((".xls", ".xlsx")):
                csv_content = await self._parse_xlsx(content)
            else:
                raise ProviderError(
                    f"Unsupported file format: {file_path}",
                    self.name
                )
            
            return SpreadsheetData(
                csv_content=csv_content,
                sheet_name=sheet_name or self._extract_filename(file_path),
                total_sheets=1
            )
    
    async def _parse_ods(self, content: bytes) -> str:
        """Parse ODS file content to CSV."""
        # ODS is a ZIP file containing XML
        # For simplicity, we'll use a basic approach
        # In production, use odfpy or similar library
        
        import zipfile
        import xml.etree.ElementTree as ET
        
        try:
            with zipfile.ZipFile(io.BytesIO(content)) as zf:
                # Read content.xml which contains the spreadsheet data
                with zf.open("content.xml") as xml_file:
                    xml_content = xml_file.read()
                    
                    root = ET.fromstring(xml_content)
                    
                    # Extract table data
                    csv_rows = []
                    namespace = {"table": "urn:oasis:names:tc:opendocument:xmlns:table:1.0"}
                    
                    tables = root.findall(".//table:table", namespace)
                    if not tables:
                        # Try without namespace
                        tables = root.findall(".//{http://www.openoffice.org/2000/xml}table")
                    
                    for table in tables:
                        rows = table.findall(".//table:table-row", namespace)
                        if not rows:
                            rows = table.findall(".//{http://www.openoffice.org/2000/xml}table-row")
                        
                        for row in rows:
                            cells = row.findall(".//table:table-cell", namespace)
                            if not cells:
                                cells = row.findall(".//{http://www.openoffice.org/2000/xml}table-cell")
                            
                            csv_row = [
                                cell.text or ""
                                for cell in cells
                            ]
                            csv_rows.append(csv_row)
                    
                    # Convert to CSV
                    output = io.StringIO()
                    writer = csv.writer(output)
                    writer.writerows(csv_rows)
                    return output.getvalue()
                    
        except Exception as e:
            raise ProviderError(f"Failed to parse ODS file: {e}", self.name)
    
    async def _parse_xlsx(self, content: bytes) -> str:
        """Parse XLSX file content to CSV."""
        # XLSX is also a ZIP file containing XML
        import zipfile
        import xml.etree.ElementTree as ET
        
        try:
            with zipfile.ZipFile(io.BytesIO(content)) as zf:
                # Read shared strings
                shared_strings = []
                try:
                    with zf.open("xl/sharedStrings.xml") as xml_file:
                        root = ET.fromstring(xml_file.read())
                        for si in root.findall(".//si"):
                            text = "".join(si.itertext())
                            shared_strings.append(text)
                except KeyError:
                    pass
                
                # Read first worksheet
                with zf.open("xl/worksheets/sheet1.xml") as xml_file:
                    root = ET.fromstring(xml_file.read())
                    
                    csv_rows = []
                    for row in root.findall(".//row"):
                        csv_row = []
                        for cell in row.findall(".//c"):
                            cell_type = cell.get("t", "")
                            cell_value = ""
                            
                            if cell_type == "s":
                                # Shared string reference
                                idx = int(cell.find("v").text) if cell.find("v") is not None else 0
                                cell_value = shared_strings[idx] if idx < len(shared_strings) else ""
                            elif cell.find("v") is not None:
                                cell_value = cell.find("v").text or ""
                            
                            csv_row.append(cell_value)
                        csv_rows.append(csv_row)
                    
                    output = io.StringIO()
                    writer = csv.writer(output)
                    writer.writerows(csv_rows)
                    return output.getvalue()
                    
        except Exception as e:
            raise ProviderError(f"Failed to parse XLSX file: {e}", self.name)
    
    async def list_sheets(self, spreadsheet_id: str) -> list[str]:
        """
        List all sheet names in a spreadsheet.
        
        Args:
            spreadsheet_id: File path in Nextcloud
            
        Returns:
            List of sheet names
        """
        if not self.validate_spreadsheet_id(spreadsheet_id):
            raise ProviderError("Invalid Nextcloud file path", self.name)
        
        session = await self._get_session()
        
        # Download and parse the file to get sheet names
        webdav_path = self._get_webdav_path(spreadsheet_id)
        url = urljoin(self.server_url, webdav_path)
        
        headers = await self._get_auth_headers()
        
        async with session.get(url, headers=headers) as resp:
            resp.raise_for_status()
            content = await resp.read()
            
            if spreadsheet_id.lower().endswith(".ods"):
                return await self._list_ods_sheets(content)
            elif spreadsheet_id.lower().endswith((".xls", ".xlsx")):
                return await self._list_xlsx_sheets(content)
            else:
                return [self._extract_filename(spreadsheet_id)]
    
    async def _list_ods_sheets(self, content: bytes) -> list[str]:
        """Extract sheet names from ODS file."""
        import zipfile
        import xml.etree.ElementTree as ET
        
        with zipfile.ZipFile(io.BytesIO(content)) as zf:
            with zf.open("content.xml") as xml_file:
                root = ET.fromstring(xml_file.read())
                
                namespace = {"table": "urn:oasis:names:tc:opendocument:xmlns:table:1.0"}
                tables = root.findall(".//table:table", namespace)
                
                if not tables:
                    tables = root.findall(".//{http://www.openoffice.org/2000/xml}table")
                
                sheets = []
                for table in tables:
                    name = table.get("table:name", f"Sheet{len(sheets) + 1}")
                    sheets.append(name)
                
                return sheets if sheets else ["Sheet1"]
    
    async def _list_xlsx_sheets(self, content: bytes) -> list[str]:
        """Extract sheet names from XLSX file."""
        import zipfile
        import xml.etree.ElementTree as ET
        
        with zipfile.ZipFile(io.BytesIO(content)) as zf:
            with zf.open("xl/workbook.xml") as xml_file:
                root = ET.fromstring(xml_file.read())
                
                sheets = []
                for sheet in root.findall(".//sheet"):
                    name = sheet.get("name", f"Sheet{len(sheets) + 1}")
                    sheets.append(name)
                
                return sheets if sheets else ["Sheet1"]
    
    def _get_webdav_path(self, file_path: str) -> str:
        """Get WebDAV path for a file."""
        # URL encode the file path
        import urllib.parse
        encoded_path = urllib.parse.quote(file_path, safe="/")
        return f"{self.PRIVATE_WEBDAV}/{self.username}/{encoded_path}"
    
    def _encode_path(self, file_path: str) -> str:
        """URL encode a file path."""
        import urllib.parse
        return urllib.parse.quote(file_path, safe="/")
    
    def _extract_filename(self, file_path: str) -> str:
        """Extract filename from path."""
        import os
        name = os.path.basename(file_path)
        # Remove extension
        return os.path.splitext(name)[0]
    
    def _log_warning(self, message: str) -> None:
        """Log a warning message."""
        import logging
        logging.warning(f"[{self.name}] {message}")
