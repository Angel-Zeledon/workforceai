"""RBAC entries of the model import feature, for the central RBAC map.

The central map (route-walk classification, feat/studio-v2-platform) is not on this branch's
base; the integrator merges these two tables into it. Until then the routes enforce the same
rules themselves (``_require_access`` / ``require_workspace_writer`` /
``service.require_executable``).
"""

from __future__ import annotations

#: Permission -> who holds it. ``models.upload_executable``: upload / check / register files
#: that run code when loaded (pickle, joblib). Workspace admins always; operators add roles
#: with ``PYCARET_MODEL_UPLOAD_EXECUTABLE_ROLES`` (comma list, e.g. ``member``).
PERMISSIONS: dict[str, str] = {
    "models.upload_executable": "admin (+ PYCARET_MODEL_UPLOAD_EXECUTABLE_ROLES)",
}

#: (method, route template under /api/v1) -> minimum workspace role.
ROUTE_ROLES: dict[tuple[str, str], str] = {
    ("GET", "/workspaces/{workspace_id}/model-uploads/options"): "viewer",
    ("GET", "/workspaces/{workspace_id}/model-uploads"): "viewer",
    ("GET", "/model-uploads/{upload_id}"): "viewer",
    ("POST", "/workspaces/{workspace_id}/model-uploads"): "member",  # pickle: models.upload_executable
    ("POST", "/model-uploads/{upload_id}/check"): "member",  # pickle: models.upload_executable
    ("POST", "/model-uploads/{upload_id}/register"): "member",  # pickle: models.upload_executable
    ("DELETE", "/model-uploads/{upload_id}"): "member",
}
