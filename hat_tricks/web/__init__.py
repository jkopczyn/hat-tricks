"""The Flask application. Track D writes this module.

Gunicorn runs "hat_tricks.web:create_app()". The full signature is in section
4.10 of docs/plans/2026-12-10-python-rewrite-plan.md.
"""

from typing import Any


def create_app(settings: Any = None, **kwargs: Any) -> Any:
    raise NotImplementedError
