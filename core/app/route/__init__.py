'''
[package] route v26w39a
Handle the web route in LC-MS.
'''
from core.app.route.frontend import router as api_router
from core.handle.file import router as file_router

__all__ = ["api_router", "file_router"]
