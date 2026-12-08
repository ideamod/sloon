"""Public entry point for physical workspace storage."""

from .impl.sqlite import Storage, workspace_path

__all__ = ["Storage", "workspace_path"]
