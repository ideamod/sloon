"""Public API contract for the Node Types system.

Node Types provides extensible node behavior through independently
implemented node types.

Each type implements a common protocol and is discovered automatically
by the resolver.

Node Types does not own node, edge, or property persistence.
"""

from collections.abc import Callable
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

        open_workspace_tab:
            Optional execution capability supplied by a workspace application.
            Pass a workspace path to open and activate a new tab. Relative
            paths use the caller's working directory. Opening failures raise
            an exception without changing the existing tabs. The default is
            None. Rendering and agent-input contexts leave it unset.

    The context is immutable as a container, but the APIs referenced
    by it may perform mutations.

    Node Types does not create or own these API instances.
    """

    node_id: int
    workspace_path: Path
    nodes: Nodes
    open_workspace_tab: Callable[[Path], None] | None = None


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
        On the first registry access, discover and validate immediate Python
        packages in systems/node_types/impl/types/ and ~/.sloon/types/.
        A missing user directory is allowed.

        Each package exports an object named `node_type` from its __init__.py.
        The object implements the NodeType protocol and its `type` attribute
        determines its identifier independently of the package name. Packages
        can contain supporting modules and resources and use relative imports.
        Built-in and user packages must provide callable ``render``,
        ``execute``, and ``get_agent_input`` methods.

        User packages require no registration, repository changes, or
        reinstallation. Adding, removing, or modifying a Node Type requires
        restarting the process.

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

    Registry lifetime:
        Reuse the successfully initialized registry for the rest of the
        process lifetime. Subsequent lookups do not scan directories, load
        packages, or revalidate implementations. Failed initialization does
        not publish a registry.

        The registry stores implementations only. It does not cache results
        from render(), execute(), or get_agent_input().
    """
    ...


def delegated_execution_node(nodes: Nodes, node_id: int) -> int | None:
    """Return the final member reached by built-in Container execution.

    Follow the same immediate-member and exact tag rules as Container
    execution. Return None for a non-container, a missing or ambiguous
    member, or a cycle. Read the graph without running any node behavior.
    """
    ...


"""Public API contract for the Node Types system.

Node Types provides extensible node behavior through independently
implemented node types.

Container
---------
The built-in "container" type returns a double border and the fallback title
"Container". Its agent input is empty. Control owns navigation and membership
operations.

On execution, find nodes whose stored ``container_id`` equals the decimal ID
of the container and whose stored ``tags`` value is exactly ``execute``. Use
only immediate members. Connections, weights, visibility, collapse state, and
descendants of nested containers play no role in the lookup.

Raise ValueError identifying the container when there is no matching member
or more than one. With exactly one match, resolve that member's current type
through the Node Type resolver, using Void if the type is absent. Delegate to
its ``execute`` with the member's node ID and the original workspace path,
Nodes API, and execution capabilities. Propagate the member's execution
errors unchanged.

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

Agent input uses the same reference lookup. A missing or ambiguous reference
returns the empty string. A unique reference produces these three lines::

    External node:
    Tag: <expected tag>
    Node ID: <resolved node ID>

Resolve the target's current type through the Node Type resolver and use its
agent input with the same workspace and Nodes API. Append non-empty input
after a blank line. Include the three header lines even when the target has
no input to provide. Follow built-in External Node chains until a reference
is invalid or the chain revisits an External Node. At a revisit, stop and
retain the headers already collected.

Prompt Builder
--------------
The built-in ``prompt_builder`` uses the stored title and a solid border.
Execution has no effect. Its ``get_agent_input`` combines content from its
direct incoming nodes.

Read the node's direct incoming connections through Nodes. Order the inputs
by descending integer weight, then ascending node ID. Interpret textual
weights with Python's int conversion, using zero for missing or invalid values.

Resolve each input's current type through Node Types, using Void when the
type property is absent. Call ``get_agent_input`` with the input's node ID
and the original workspace path and Nodes API. Skip empty strings. Preserve
every other result verbatim, including whitespace. Join those results with
two newline characters. Return the empty string if there are no nonempty
results. Prompt construction performs no graph writes, CLI invocations,
rendering, or node execution.

Link
----
The built-in ``link`` renders the stored title with a solid border and uses
an empty title when the property is absent. Its agent input follows the
rules below.

On execution, read the current ``param``. If it is missing or empty, return
without launching a process. Otherwise, start macOS ``open`` with the exact
stored text as one operand. End option parsing before the operand and pass
arguments directly without a shell. Return without waiting for the process
to exit. Execution does not use Sessions or modify the graph.

Cmd Session
-----------
The built-in ``cmd-session`` renders the current stored ``title`` with a solid
border and uses an empty title when the property is absent. Rendering is
read-only. The optional ``note`` is available for user notes. Agent input is
always empty.

On execution, read the current ``param`` and parse it with ``shlex.split()``.
Raise a descriptive ``ValueError`` for an empty command or a parsing error.
Pass the current workspace path, node ID, parsed argv, and the parent
directory of the workspace path to ``systems.sessions.execute()``. Sessions
owns launch, window persistence, and switching. Execution propagates
Sessions errors and performs no shell invocation or node writes.

AI Runner
---------
The built-in ``ai-runner`` renders the current stored ``title`` with a solid
border. A missing title renders as an empty string. Rendering is read-only,
and agent input is always empty.

On execution, parse the current ``param`` with ``shlex.split()``. The template
must have a nonempty executable followed by arguments that contain exactly
one standalone ``{prompt}``. Reject embedded occurrences of ``{prompt}``,
including when a standalone placeholder also appears. Raise a descriptive
``ValueError`` for an invalid template.

Use an empty prompt when there are no direct incoming nodes. For one input,
resolve its current Node Type, defaulting to Void when its type is absent.
Call its ``get_agent_input`` with the input's node ID and the original workspace
path and Nodes API. Raise a descriptive ``ValueError`` for multiple inputs.

For a nonempty prompt from any input type, prepend the fixed Sloon context
using the runner's own node ID and absolute workspace path. The context
describes graph structure, internal and external inputs, and CLI interaction,
including the instruction to run ``sloon skill readwrite``. Separate the
context and the verbatim input prompt with two newline characters. Write the
complete prompt as UTF-8 to a securely created, unique temporary ``.txt``
file, regardless of prompt size. Replace the placeholder with one argument
using this wording and the absolute file path::

    Read the entire contents of the file at "<absolute_file_path>". Treat its contents as your initial prompt and follow the instructions provided there.

Keep the file available after execution returns. Each call with a nonempty
prompt creates a new file, including calls that switch to an existing session.
Cleanup is outside the runner's scope. For an empty prompt, remove the
placeholder and launch without creating a file.

Pass the resulting argv, workspace path, runner's node ID, and workspace
parent directory to ``systems.sessions.execute()``. Sessions owns launch,
persistence, and switching. The runner performs no shell invocation or node
writes and propagates input and Sessions errors.

Sloon Link
----------
The built-in ``sloon-link`` renders the stored title with a dashed border and
returns empty agent input. Executing it requires the optional
``open_workspace_tab`` capability. Without it, raise a descriptive runtime
error.

Read and trim ``param``, expand a leading home directory, and require a
``.sloon`` path. Share these parameter rules with Sloon Link Tmux. Accept
relative paths using the same working-directory rule as ``:tabnew``. Pass the
path to the capability and let the application validate storage, enforce the
tab limit, and open the tab. Propagate errors through normal node execution.
The original tab, the current Session pane and its worker stay in place.

Sloon Link Tmux
---------------
The built-in ``sloon-link-tmux`` opens or reuses a workspace window in
``sloon-app`` on the caller's tmux server. Read and trim ``param``, expand
the home directory, and require an absolute ``.sloon`` path that resolves to
an existing path. Keep the trimmed parameter as the workspace window name.
Switch the calling client to the existing window when reopening it.

Pass the workspace name and unified application arguments to
``systems.sessions.open_workspace()``. A new workspace starts with one
registered application pane. Reopen a ready workspace without changing
its layout or display. Recover a verified interrupted launch or a missing
or exited application pane. Existing legacy workspace windows can be
reopened in place. Report a launch or client-attribution failure through
normal node execution.

The launcher supplies the workspace identity and commands. Sessions owns
tmux layout, registration, the lazy Session split, nested clients, worker
selection, and viewer cleanup. Interactive node types continue calling
``systems.sessions.execute()``
with the same inputs and error propagation. Their commands and prompt
preparation follow their existing contracts.

Built-in Agent Input
--------------------
Void and Text return the stored ``note``. File and Link return ``param`` and
``note`` in that order, separated by one newline when both are non-empty.
Missing properties count as empty strings. Return property text as stored,
with no titles, IDs, labels, or other metadata. External Node and Prompt
Builder supply the agent input described above. All remaining built-in
types, including Copy, return the empty string.

Testing Contract
----------------
The Node Types contract test suite must:

- Test shared infrastructure: resolver, discovery, protocol,
  context, fallback, and error handling.
- Test the behavior of void, text, copy, container, and external_node.
- Test Link execution, including the missing and empty parameter cases.
- Test that Sloon Link Tmux creates two panes, registers the exact Control
  pane before starting it, selects Control, and reuses an existing window.
  Verify that reopening recovers an interrupted workspace and deleted or
  exited Control while preserving worker windows. Concurrent launches
  must create one workspace window. A detached origin must not move a
  nested client.
- Exercise the workspace launcher and Control together on a private tmux
  server. Execute both ``cmd-session`` and ``ai-runner`` using test programs
  as their commands. Verify that both use the same presentation path and
  that an explicitly executed Container delegates to its member's worker
  identity. Verify focus stays in Control when opening and switching
  sessions. Change selection, navigate, and enter and leave containers
  without changing the displayed worker.
  Keep the existing argv, prompt, and error regression tests.
- Test Sloon Link path handling, its missing execution capability, and
  opening tabs through both direct and Container execution. Exercise the
  terminal application with a live worker in an isolated tmux server.
- Test agent input from every built-in and from a discovered user package.
- Not require other dedicated behavioral tests for file, agent, or
  future custom types.
- Allow custom types to maintain independent test suites.
"""
