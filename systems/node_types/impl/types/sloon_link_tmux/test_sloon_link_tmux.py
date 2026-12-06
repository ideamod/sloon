from pathlib import Path
from unittest.mock import Mock

import pytest

from systems.node_types.impl.types.sloon_link_tmux import SloonLinkTmux
from systems.node_types.impl.types import sloon_link_tmux
from systems.node_types.spec.api import NodeContext


def _context(param: str) -> NodeContext:
    return NodeContext(
        node_id=1, workspace_path=Path("/test.sloon"),
        nodes=Mock(**{"get.return_value": param}),
    )


def test_workspace_delegates_name_and_commands(tmp_path, monkeypatch):
    workspace = tmp_path / "home with spaces.sloon"
    workspace.mkdir()
    launch = Mock()
    monkeypatch.setattr(sloon_link_tmux.sessions, "open_workspace", launch)
    SloonLinkTmux().execute(_context(f"  {workspace}\n"))
    prefix = (*sloon_link_tmux.SLOON_COMMAND, "--workspace", str(workspace.resolve()))
    launch.assert_called_once_with(str(workspace), (*prefix, "visualize"), (*prefix, "control"))


@pytest.mark.parametrize("param", ["relative.sloon", "/tmp/workspace.sloop"])
def test_execute_rejects_non_absolute_or_wrong_extension(param):
    with pytest.raises(ValueError, match=r"absolute \.sloon path"):
        SloonLinkTmux().execute(_context(param))
