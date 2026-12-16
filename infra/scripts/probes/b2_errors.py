"""Error types shared by the probe modules.

``ProbeFailure`` is a contract violation that belongs to a named leg.
``TransportError`` is the transport failing to complete an observation. They are
kept distinct so a leg can report which of the two happened without inspecting a
string.
"""

from __future__ import annotations


class ProbeFailure(Exception):
    """A leg did not observe what the contract requires."""

    def __init__(self, step: str, message: str) -> None:
        super().__init__(message)
        self.step = step
        self.message = message


class TransportError(Exception):
    """The transport could not complete the observation."""
