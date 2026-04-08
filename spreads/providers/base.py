"""
Base provider interface for spreadsheet services.
"""

from abc import ABC, abstractmethod
from typing import Optional
from dataclasses import dataclass


@dataclass
class SpreadsheetData:
    """Represents spreadsheet data with metadata."""
    csv_content: str
    sheet_name: str
    total_sheets: int
    last_modified: Optional[str] = None


class BaseProvider(ABC):
    """
    Abstract base class for spreadsheet providers.
    
    All providers must implement this interface to ensure consistent
    behavior across different spreadsheet services.
    """
    
    name: str = "base"
    
    @abstractmethod
    async def get_spreadsheet(
        self,
        spreadsheet_id: str,
        sheet_name: Optional[str] = None,
        **kwargs
    ) -> SpreadsheetData:
        """
        Fetch spreadsheet data and return it as CSV.
        
        Args:
            spreadsheet_id: The unique identifier of the spreadsheet
            sheet_name: Optional specific sheet name to fetch
            **kwargs: Additional provider-specific parameters
            
        Returns:
            SpreadsheetData containing CSV content and metadata
            
        Raises:
            ProviderError: When the provider fails to fetch data
        """
        pass
    
    @abstractmethod
    async def list_sheets(self, spreadsheet_id: str) -> list[str]:
        """
        List all available sheet names in a spreadsheet.
        
        Args:
            spreadsheet_id: The unique identifier of the spreadsheet
            
        Returns:
            List of sheet names
            
        Raises:
            ProviderError: When the provider fails to list sheets
        """
        pass
    
    @abstractmethod
    def validate_spreadsheet_id(self, spreadsheet_id: str) -> bool:
        """
        Validate if a spreadsheet ID is valid for this provider.
        
        Args:
            spreadsheet_id: The ID to validate
            
        Returns:
            True if valid, False otherwise
        """
        pass


class ProviderError(Exception):
    """Base exception for provider errors."""
    
    def __init__(self, message: str, provider: str = None):
        self.provider = provider
        super().__init__(f"[{provider}] {message}" if provider else message)


class AuthenticationError(ProviderError):
    """Raised when authentication fails."""
    pass


class RateLimitError(ProviderError):
    """Raised when rate limit is exceeded."""
    pass


class NotFoundError(ProviderError):
    """Raised when the requested resource is not found."""
    pass
