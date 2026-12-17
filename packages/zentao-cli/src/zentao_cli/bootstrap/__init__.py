"""Public application assembly and offline module discovery."""

from .bugs import create_bug_services
from .work import create_work_services

__all__ = ["create_bug_services", "create_work_services"]
