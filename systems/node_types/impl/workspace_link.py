"""Read the workspace parameter shared by the workspace link types."""

from pathlib import Path

from ..spec.api import NodeContext


def read_workspace_link(
    context: NodeContext, *, require_absolute: bool = False,
) -> tuple[str, Path]:
    raw = context.nodes.get(context.node_id, "param", "").strip()
    if not raw:
        raise ValueError("param must contain a .sloon path")

    path = Path(raw).expanduser()
    if require_absolute and (not path.is_absolute() or path.suffix != ".sloon"):
        raise ValueError("param must be an absolute .sloon path")
    if path.suffix != ".sloon":
        raise ValueError("param must contain a .sloon path")
    return raw, path
