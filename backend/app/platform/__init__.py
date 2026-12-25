"""
Cloud-agnostic platform abstraction layer.

Import ``get_platform_container`` from ``app.platform.factory`` or ``app.core.container``.
"""

from app.platform.factory import get_platform_container

__all__ = ["get_platform_container"]
