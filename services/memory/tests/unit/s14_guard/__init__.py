"""S14 memory exception-message guard package."""

from .models import ScanResult
from .scan import scan

__all__ = ["ScanResult", "scan"]
