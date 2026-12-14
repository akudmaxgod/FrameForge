"""Disabled Gemini API compatibility boundary."""
from .backend_availability import GEMINI_DISABLED


class GeminiPoolError(Exception):
    def __init__(self, message, status=None, *, state=None, job_id=None, next_at=None):
        super().__init__(message)
        self.status = status
        self.state, self.job_id, self.next_at = state, job_id, next_at


class GeminiKeyPool:
    def __init__(self, primary='', extra='', *, dispatcher=None, project_id='application', category='api', context=''):
        pass

    def json(self, url, payload=None, *, model='', timeout=25, pace=False):
        raise GeminiPoolError(GEMINI_DISABLED, status=503)
