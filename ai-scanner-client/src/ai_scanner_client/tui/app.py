"""Compatibility imports; implementation lives under interfaces/textual."""

from ai_scanner_client.interfaces.textual.app import (
    AiScannerTui,
    NavigableButton,
    NavigableDataTable,
)

__all__ = ["AiScannerTui", "NavigableButton", "NavigableDataTable"]
