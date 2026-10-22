"""Error explícito de una etapa del pipeline; el worker lo convierte en un job
`FAILED` con `error_code` y `message`."""

from __future__ import annotations


class PipelineError(Exception):
    def __init__(self, error_code: str, message: str):
        super().__init__(message)
        self.error_code = error_code
        self.message = message
