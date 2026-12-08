# Sloon

Sloon is an interactive graph-based workspace for humans, tools, and AI agents.

It provides a shared, editable graph that can be manipulated both by humans through an interactive interface and by external programs through a command-line interface.

Rather than imposing a predefined workflow, Sloon allows users to build and evolve their own structures, connect information with actions, and extend the behavior of nodes.

## Features

- Interactive graph visualization and navigation.
- Persistent nodes, directed edges, and properties.
- Expandable and collapsible graph structures.
- Command-line access to the graph.
- Extensible node types.
- Integration with external tools and AI agents.
- Independent, local workspaces.

## Getting started

Clone the repository:

```sh
git clone https://github.com/ideamod/sloon.git
cd sloon
```

Create a Python virtual environment and install dependencies:

```sh
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
```

Create a workspace:

```sh
./sloon init example
```

Open the interactive workspace:

```sh
./sloon example.sloon
```

The graph fills the application by default. Press Tab to show or hide the
Control sidebar. Navigation, `:` commands, `/` search, and property editing
work with the sidebar either open or closed.

Use `:h_weight` to edit the selected node's horizontal weight.
Higher values take priority when choosing a Mind Map root. Ties favor nodes
with no incoming connections in their component, then the smallest node ID.
Enter `0` to clear the property. Use `:weight` for vertical ordering of
components and branches.

Use `:layout free` to switch the active container to Free Layout and
`:layout mind-map` to switch it back. The root graph and each container save
their layout independently and default to Mind Map.

| Control shortcut | Mind Map | Free Layout |
| --- | --- | --- |
| Left Arrow / Right Arrow | Increase / decrease `h_weight` by 1 | Move the selected node one cell left / right |
| Up Arrow / Down Arrow | Increase / decrease `weight` by 1 | Move the selected node one cell up / down |
| `h` / `j` / `k` / `l` | Move selection left / down / up / right | Move selection left / down / up / right |

When open, the selected-node panel updates as the selection or its
properties change. Scroll the panel to read longer text.

| Control command | Action |
| --- | --- |
| `:agent_input` | View the selected node's current full Agent Input in read-only Vim |
| `:note` | Edit the selected node's stored note in Vim |

Press Enter on a selected container to execute its one immediate member whose
stored `tags` value is exactly `execute`. Control reports an error if zero or
multiple members match, or if the member's execution fails. Press `g` to enter
the container.

### Interactive sessions in tmux

Run Sloon in tmux or open a workspace through a `sloon-link-tmux` node.
Executing a `cmd-session` or `ai-runner` node opens a full-height Session
pane to the right of the application. Executing another interactive node
reuses that pane and displays its worker. Keyboard focus stays in Sloon.
The workers stay in `sloon-sessions` when you close the Session pane or
workspace window. Execute the node again to reattach. Use `:kill` to
terminate the selected node's worker.

Press `s` in normal navigation to find existing workers across workspaces on
the current tmux server. Use j/k or Up/Down to move, Enter to open the
highlighted worker, and Escape to close the switcher. Press / to filter by
node title, workspace name, or container path. Enter applies the filter and
Escape restores the previous one. In normal mode, Ctrl+x immediately
terminates the highlighted worker and keeps the switcher open. Both running
and exited workers are available. For legacy workers
whose workspace path is unknown, the switcher displays their stored workspace
label and node ID. `:kill` still targets the selected graph node or its
execution delegate.

- To focus Session from Sloon, use your outer tmux prefix followed by
  Right Arrow. The default prefix is Ctrl+B. Use Left Arrow to return.
- With Sloon focused, open the tmux command prompt with prefix then `:`
  and enter `kill-pane -t '{right-of}'` to close Session. Targeting the
  active Session with prefix then `x` uses tmux's normal focus fallback.
- To send the outer prefix to the running application, use the outer
  `send-prefix` binding or enter `send-prefix` at the tmux command prompt.
  The nested client has its prefixes disabled and uses an empty key table.

The embedded view requires the `destroy-unattached keep-last` support
introduced in [tmux 3.4](https://github.com/tmux/tmux/blob/3.4/CHANGES).
It was verified on tmux 3.7b. Compatibility with older versions has not
been verified. No global bindings or settings are added. Custom outer
bindings still apply, and clients sharing a worker share its input and
terminal sizing under tmux's configured policy. Existing two-pane workspace
windows are reopened as they are. When ready to switch to the unified layout,
close that workspace window and reopen it through `sloon-link-tmux`.
Its workers remain available.

## CLI and agent integration

To see available command-line options:

```sh
./sloon --help
```

Sloon also provides built-in instructions for interacting with the graph through its command-line interface. These instructions can be used by both humans and AI agents.

To learn how to read and modify the graph:

```sh
./sloon skill readwrite
```

To learn how to inspect the graph without modifying it:

```sh
./sloon skill readonly
```

## Development

Sloon is organized into systems with explicit contracts, implementations, declared dependencies, and tests.

The project aims to keep graph storage, layout, visualization, interaction, and node behavior separate.

To run the tests:

```sh
python -m pip install pytest
python -m pytest
```

### External Node References

Set a node inside a container to type `external_node` and put the exact tag
text in `param`. It matches a direct neighbor of the immediate container
whose stored `tags` value equals `param`, including whitespace and commas.
Connections in either direction count, and two connections to the same
neighbor count once.

The node displays `tag:<param>` with square corners, `~` across the top and
bottom, and `│` on the sides.
The border is bold red when there is no container or the reference has zero
or multiple matches.
Edits to tags and connections take effect automatically. Executing an
`external_node` has no effect.

For agent input, a unique match supplies an `External node:` header with the
expected tag and resolved node ID, followed by any text from the target's
`get_agent_input()`. Unresolved or ambiguous references supply no text.
External node chains stop when they revisit a node.

### Custom Node Types

Create a package with an `__init__.py` under `~/.sloon/types/` and export
`node_type` with a unique, case-sensitive `type` identifier. Set that
identifier as the node's stored `type` to use the package.

```python
from systems.node_types import NodeContext, NodeRender


class ExampleType:
    type = "example"

    def render(self, context: NodeContext) -> NodeRender:
        title = context.nodes.get(context.node_id, "title", "")
        return NodeRender(title=title)

    def execute(self, context: NodeContext) -> None:
        note = context.nodes.get(context.node_id, "param", "")
        context.nodes.set(context.node_id, "note", note)

    def get_agent_input(self, context: NodeContext) -> str:
        return context.nodes.get(context.node_id, "note", "")


node_type = ExampleType()
```

The context carries `node_id`, `workspace_path`, and `nodes`. Read the
properties each method needs through Nodes and choose defaults and fallbacks
in the Node Type. To distinguish a missing key from a stored empty string,
check for the key in `context.nodes.get_all(context.node_id)`. Keep
`render()` and `get_agent_input()` read-only. `execute()` may explicitly update Nodes.
Each type decides what text it provides to agents. Existing packages must
add `get_agent_input()` to pass discovery. Return an empty string when the
type has no agent input to provide.

## Project status

Sloon is in early development. Its interfaces, architecture, and workspace format may change.


## License

Sloon is licensed under the [MIT License](LICENSE).
