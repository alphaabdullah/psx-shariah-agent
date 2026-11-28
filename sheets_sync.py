"""Top-level alias exporting GoogleSheetsLedger as requested in Section 5."""

from storage.google_sheets import (
    TAB_SCHEMAS,
    GoogleSheetsLedger,
    InMemoryLedger,
    LedgerProtocol,
    SheetStorageError,
)

__all__ = [
    "GoogleSheetsLedger",
    "InMemoryLedger",
    "LedgerProtocol",
    "SheetStorageError",
    "TAB_SCHEMAS",
]
