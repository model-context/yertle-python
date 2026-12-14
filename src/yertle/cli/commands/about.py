"""`yertle about` — what Yertle is, and how this CLI fits together.

Prose, not generated. But `tests/cli/test_about.py` asserts that every command
the app registers appears somewhere in this text, so a new command cannot ship
undocumented. That check is the reason this command was written last: it
describes a surface that was still moving, and the guard is what stops it
quietly going stale afterwards.
"""

from rich.console import Console

ABOUT = """\
[bold]Yertle[/bold] — a hierarchical context layer for software systems

Yertle gives engineers and AI agents a structured, navigable view of their
software systems. Think of it like a filesystem for your infrastructure:
organizations contain nodes, nodes contain child nodes, and connections
describe how they interact — forming a living map of your architecture.

The point is context. When you are debugging an incident or trying to
understand an unfamiliar system, Yertle answers what depends on what, how
services connect, and where things live.

[bold]Data model[/bold]

  Organizations   Top-level containers — a workspace or team
  Nodes           Any component: a service, database, queue, deployment
  Containment     Nodes contain child nodes (parent/child ownership)
  Connections     Labeled edges between nodes ("calls", "reads from")
  Tags            Key-value metadata (ARN, GitHub repo, owner, tier)
  Directories     Organizational paths for browsing (/infra, /services)
  Branches        Git-like versioning — every change is a commit

[bold]Getting started[/bold]

  yertle login
      Paste a personal access token, minted in the web app under Settings.
      Defaults to production; pass --api-url for another backend, or set
      $YERTLE_TOKEN and $YERTLE_API_URL instead and skip login entirely.

  yertle auth status
      Which backend and token are in effect, and where each came from.
      Exits non-zero when unauthenticated, so it works as a script check.

[bold]Choosing an organization[/bold]

  Commands that start from an organization resolve it in this order:

      --org <id>  >  $YERTLE_ORG  >  every org

  export YERTLE_ORG=<id>     Work in one org for the rest of the shell
  yertle orgs update <id>    Rename it, or change its description

  Commands that can span organizations (nodes list, nodes tree) will do so
  by default. Commands that cannot (nodes search, nodes create) use your
  only org if you belong to one, and otherwise ask you to pick.

  Commands that take a node id (nodes show, nodes delete, branches, prs)
  need no org: they look it up from the node. An --org or $YERTLE_ORG that
  is not the node's org is an error.

[bold]Starting from nothing[/bold]

  yertle orgs create "<name>"         Create an organization; you own it

  A new organization comes with a [bold]Root[/bold] node already in it. That is the
  node everything else hangs off, and `orgs create` prints its id.

[bold]Finding your way around[/bold]

  yertle orgs list                    Organizations you belong to
  yertle orgs show <id>               One organization in detail
  yertle nodes tree                   The containment hierarchy
  yertle nodes list                   Every node, with relationship counts

[bold]Answering a question[/bold]

  yertle nodes search "<query>"       Rank nodes by meaning, not by name
  yertle nodes search "<query>" --expand standard
                                      ...and pull in their neighbours
  yertle nodes show <id>              One node: tags, parents, children,
                                      connections in and out

  Start with [bold]nodes search[/bold] when you know what a thing does but not
  what it is called. Tags on the result usually carry the ARN, repo or owner
  you actually needed.

[bold]Making changes[/bold]

  yertle nodes create "<title>"       Create a node
  yertle nodes create "<title>" --tag team=backend --dir /services

  yertle nodes show <id> --format json > node.json
      ...edit node.json...
  yertle nodes apply -f node.json -m "what changed"

      Edit a node: its title, description, tags, directories, where its
      children sit, and the connections between them. The document carries
      the commit it was read at, so a concurrent change is caught rather
      than overwritten.

      A push replaces the node's whole state, so anything missing from the
      file is deleted. apply prints the diff every time, refuses a change
      that removes something unless you pass --allow-deletes, and --dry-run
      shows the diff without writing.

  yertle nodes delete <id>            Soft-delete a node

      History survives and parent canvases still show it; it stops
      appearing in lists, the tree and search. There is no undelete. A
      node with parents or children is refused — detach it first.

  yertle nodes create "<title>" --description-file NOTES.md
  yertle prs create <node-id> "<title>" --source <branch> -F -

      Org, node and pull request descriptions, and the body of a commit
      message (everything after its first line), are Markdown: CommonMark
      plus ~~strikethrough~~. A single newline is a line break; raw HTML and
      images are not rendered. Titles, names and a commit's first line are
      plain text.

      --description-file (-F) reads a description from a file, or from stdin
      with '-', so the shell never sees its backticks and dollar signs.
      Descriptions render in a terminal; piped output and --format json
      carry the stored text unchanged.

  A new node is created [bold]unattached[/bold]: it belongs to the organization but
  sits under no parent, so nodes tree lists it at the top level beside the
  org's root rather than inside the hierarchy. Attaching it to a parent is a
  separate operation that the CLI cannot do yet.

[bold]Branches and history[/bold]

  Every node has its own branches, like a repository of its own — a node's
  changes are commits on one of them. `main` always exists.

  yertle branches list <node-id>          Branches on a node
  yertle branches create <node-id> <name> Fork a branch from main
  yertle branches delete <node-id> <name> Delete a merged branch

  yertle prs create <node-id> "<title>" --source <branch>
                                          Open a pull request
  yertle prs list <node-id>               Pull requests on a node
  yertle prs show <node-id> <number>      One PR, and whether it can merge
  yertle prs merge <node-id> <number>     Merge it
  yertle prs close <node-id> <number>     Close it without merging

  PR numbers are per-node and start at 1 for each, so a number only means
  something alongside its node.

  `branches delete` does [bold]not[/bold] check whether a branch was merged — unlike
  git, it only refuses when the branch has open pull requests, which is what
  --force overrides. Deleting a branch discards any commits only it has.
  `main` cannot be deleted.

[bold]Scripting[/bold]

  Every data command takes --format json. Errors go to stderr and exit 1, so
  piping is safe:

      yertle nodes search "payment path" --format json | jq '.matches[].title'

  Commands that create something print the new id on the first line, so it
  can be captured directly:

      NODE=$(yertle nodes create "Checkout API" | head -1)

[bold]More[/bold]

  yertle about               This overview
  yertle <command> --help    Options for any command
  yertle version             Version, and whether you are on a source checkout
  https://docs.yertle.com    Full documentation
"""


def about() -> None:
    """Learn what Yertle is and how to use this CLI."""
    # soft_wrap: the text is hand-wrapped to a readable width already, and
    # letting Rich re-wrap it would break the aligned data-model block.
    Console().print(ABOUT, soft_wrap=True)


__all__ = ["ABOUT", "about"]
