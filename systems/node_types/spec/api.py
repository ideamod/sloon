"""Public API contract for the Node Types system.

Node Types provides extensible node behavior through independently
implemented node types.

Each type implements a common protocol and is discovered automatically
by the resolver.

Node Types does not own node, edge, or property persistence.
"""

from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

from systems.nodes import Nodes


@dataclass(frozen=True)
class NodeRender:
    """Presentation parameters independent of the UI framework.

    Attributes:
        title:
            Text displayed as the node title.

        border_style:
            Visual border style. Supported values:
            "solid", "dashed", "double", "tilde", and "tilde_error".

        override_title:
            Use this title even when a stored title is present. By default,
            the render title is a fallback.
    """

    title: str
    border_style: str = "solid"
    override_title: bool = False


@dataclass(frozen=True)
class NodeContext:
    """Context passed to node type operations.

    Attributes:
        node_id:
            Identifier of the current graph node.

        workspace_path:
            Absolute path to the current workspace selected by the application.

        nodes:
            Full public Nodes API. Each node type reads the stored data it
            needs and interprets missing or malformed values for its own
            behavior. Rendering remains read-only. Node types may perform
            explicit mutations during execution, and execution does not
            implicitly change status.

    The context is immutable as a container, but the APIs referenced
    by it may perform mutations.

    Node Types does not create or own these API instances.
    """

    node_id: int
    workspace_path: Path
    nodes: Nodes


class NodeType(Protocol):
    """Protocol implemented by every node type."""

    type: str

    def render(self, context: NodeContext) -> NodeRender:
        """Return presentation parameters for the current node.

        Must not modify Nodes.

        Must not execute node behavior.

        Read any required properties through ``context.nodes``.
        """
        ...

    def execute(self, context: NodeContext) -> None:
        """Execute type-specific behavior.

        Read any required properties through ``context.nodes``. May modify
        Nodes through context.

        Execution is explicitly initiated by the caller.
        """
        ...

    def get_agent_input(self, context: NodeContext) -> str:
        """Return the text this node type supplies to AI agents.

        Each type chooses its own content. An empty string is valid. Read
        node data through ``context.nodes``. This operation is read-only and
        must never execute a node or modify graph data.
        """
        ...


class NodePresentationError(ValueError):
    """Raised when a node cannot be presented correctly."""


# Built-in Copy presentation
#
# Copy interprets param as a positive ASCII decimal node ID. Leading zeroes
# are allowed. Copy delegates existence checks to Nodes for every converted
# positive ID, independent of the storage backend. An absent, malformed,
# unconvertible, nonexistent, or cyclic target ends traversal. Copy returns a
# dashed border and the first non-empty title found, starting with its own
# title, or an empty title if none was found.


def resolve_node_type(type_name: str) -> NodeType:
    """Resolve a node type by its string identifier.

    Discovery:
        Discover immediate Python packages in systems/node_types/impl/types/
        and ~/.sloon/types/. A missing user directory is allowed.

        Each package exports an object named `node_type` from its __init__.py.
        The object implements the NodeType protocol and its `type` attribute
        determines its identifier independently of the package name. Packages
        can contain supporting modules and resources and use relative imports.
        Built-in and user packages must provide callable ``render``,
        ``execute``, and ``get_agent_input`` methods.

        User packages require no registration, repository changes, or
        reinstallation. Changes take effect on the next application launch.

    Matching:
        Compare type identifiers exactly, case-sensitively.

    Fallback:
        If no matching implementation exists, return the Void type.

    Errors:
        Duplicate identifiers within or across discovery locations and
        invalid implementations are configuration errors.

    Side effects:
        Resolution must not call render(), execute(), or get_agent_input().
        Resolution must not modify Nodes.

    Caching:
        Implementations may be discovered once and cached for
        subsequent resolutions.
    """
    ...


"""Public API contract for the Node Types system.

Node Types provides extensible node behavior through independently
implemented node types.

Container
---------
The built-in "container" type returns a double border and the fallback title
"Container". Its execute method has no effect. Control owns navigation and
membership operations.

External Node
-------------
The built-in ``external_node`` always supplies the title ``tag:<param>`` and
overrides the stored title. Missing param uses the empty string. Resolve the
node's immediate container from its stored ``container_id``. A missing or
invalid container reference is unresolved. For a valid container, use the
union of its direct inputs and outputs. Compare each neighbor's stored
``tags`` string with ``param`` exactly, including commas and whitespace. An
absent ``tags`` property has no match. Exactly one distinct matching node
produces ``tilde``. Any other count produces ``tilde_error``.

Resolve on each render. Rendering never writes graph data or caches a
resolved ID. Execution has no effect.

Built-in Agent Input
--------------------
Void and Text return the stored ``note``. File and Link return ``param`` and
``note`` in that order, separated by one newline when both are non-empty.
Missing properties count as empty strings. Return property text as stored,
with no titles, IDs, labels, or other metadata. All other built-in types return
the empty string. Copy and External Node do not resolve or delegate agent input.

Testing Contract
----------------
The Node Types contract test suite must:

- Test shared infrastructure: resolver, discovery, protocol,
  context, fallback, and error handling.
- Test the behavior of void, text, copy, container, and external_node.
- Test agent input from every built-in and from a discovered user package.
- Not require other dedicated behavioral tests for file, link, agent, or
  future custom types.
- Allow custom types to maintain independent test suites.
"""
