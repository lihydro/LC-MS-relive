'''
[package] route v26w40a
Handle the web route in LC-MS.
'''
from core.app.route.frontend import router as api_router
from core.app.route.upload_lcms import router as upload_lcms_router
from core.app.route.viewer_lcms import router as viewer_lcms_router
from core.app.route.compare import router as compare_router
from core.handle.file import router as file_router

__all__ = [
    "api_router",
    "compare_router",
    "file_router",
    "upload_lcms_router",
    "viewer_lcms_router",
]
