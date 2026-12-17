# yertle-python

Python ecosystem for [Yertle](https://yertle.com) — CLI, SDK, and tooling for
working with Yertle architecture graphs from Python.

## Install

The CLI is distributed on PyPI and installed with
[`uv`](https://docs.astral.sh/uv/):

```bash
uv tool install yertle
```

That puts `yertle` on your PATH:

| | |
|---|---|
| Find your way around | `orgs list`, `orgs show`, `nodes list`, `nodes tree` |
| Inspect | `nodes show`, `nodes search`, `branches list`, `prs list`, `prs show` |
| Change things | `orgs create`, `orgs update`, `nodes create`, `nodes apply`, `nodes delete`, `branches create`, `branches delete` |
| Review | `prs create`, `prs merge`, `prs close` |
| Everything else | `about`, `version`, `login`, `auth status` |

Editing a node is a read-edit-write round trip, like `git`:

```bash
yertle nodes show <id> --format json > node.json
# ...edit node.json...
yertle nodes apply -f node.json -m "what changed"
```

A push replaces the node's whole state, so `apply` prints a diff every time,
refuses a change that removes anything unless you pass `--allow-deletes`, and
will not accept a document that was not produced by a read.

Org, node and pull request descriptions are Markdown (CommonMark plus
`~~strikethrough~~`; a single newline is a line break; raw HTML and images are
shown as text), and so is the body of a commit message, after its first line.
`orgs show`, `nodes show` and `prs show` render a description in a terminal;
piped output and `--format json` carry the stored text unchanged. Every
command with `--description` also takes `--description-file` (`-F`), so
Markdown never has to survive shell quoting:

```bash
yertle nodes create "Checkout API" --description-file NOTES.md
yertle prs create <node-id> "Add billing" --source billing -F - < NOTES.md
```

Two optional extras ship alongside it, neither needed for the CLI:

| Extra | What it adds |
|---|---|
| `yertle[sre]` | `yertle-sre`, a natural-language SRE agent (~37MB more) |
| `yertle[mcp]` | the MCP server — launched by MCP hosts, not installed by you |

The MCP server is deliberately **not** part of a tool install. MCP hosts launch
it themselves, so it never needs to sit on your PATH — point your host at
`uvx`, which resolves and runs it on demand:

```json
{
  "mcpServers": {
    "yertle": {
      "command": "uvx",
      "args": ["--from", "yertle[mcp]", "yertle-mcp"],
      "env": { "YERTLE_TOKEN": "yrt_..." }
    }
  }
}
```

Every command lands on your PATH regardless of which extras you pick — Python
entry points are not conditional on extras. So a plain `uv tool install yertle`
still creates `yertle-sre` and `yertle-mcp`. Running one tells you which extra
it needs rather than failing obscurely:

```
$ yertle-sre
yertle-sre requires the [sre] extra. Install with: pip install 'yertle[sre]'
```

So install the extras you want to *use*, not the ones you want to see.
`pipx install yertle` works too.

To upgrade later, `uv tool upgrade yertle`. That only works if you installed
without pinning a version — `uv tool install "yertle==0.3.0"` records
the pin as the requirement, and upgrades then have nothing to move to.
Reinstall with `uv tool install --force yertle` to unpin.

Verify:

```bash
yertle version
yertle auth status     # shows which API URL and token are in effect
```

### Using it as a library

`uv tool install` gives you the **command**, not the library. It puts the
package in an isolated environment and links only the entry points onto your
PATH, so `import yertle` in a script will not find it:

```console
$ uv tool install yertle && yertle version
0.3.0
$ python -c "import yertle"
ModuleNotFoundError: No module named 'yertle'
```

That is how `uv tool` is meant to work, not a packaging mistake. To use the
SDK, install into the project that imports it:

```bash
uv add yertle               # or: pip install yertle
```

That direction gives you both — `import yertle` in your code, and the CLI via
`uv run yertle`. Installing as a tool as well is only worth it if you want
`yertle` available outside the project.

```python
import yertle

yertle.configure(token="yrt_...")
for org in yertle.orgs.list():
    print(org.name)
```

Credentials resolve from `$YERTLE_TOKEN` then `~/.yertle/config.json`; the API
URL from `$YERTLE_API_URL`, then the config file, then `https://api.yertle.com`.
`yertle auth status` reports which source won for each.

### Reading a public organization without a token

An organization its owner has made public can be read with no account. With no
token set, `orgs show`, `nodes list`, `nodes tree` and `nodes show` read it
through the backend's public routes. Pass the org's id with `--org`, except to
`nodes show`, which looks it up from the node:

```bash
yertle nodes tree --org <org-id>
yertle nodes show <node-id>
```

Every other command still needs `yertle login`. Once you are logged in, these
commands read through your membership instead, as before. If you are logged in
but not a member of a public organization, they fall back to its public routes
and say so on stderr. From Python, the
same reads are `yertle.public.get_org()`, `.list_nodes()`, `.hierarchy()`,
`.get_node()` and `.locate()`.

### Which organization a command acts on

Commands that take a node id — `nodes show`, `nodes delete`, and every
`branches` and `prs` command — need no `--org`: they ask the backend which
organization the node is in. If you pass `--org` or set `$YERTLE_ORG` anyway,
it has to match, and a mismatch is an error naming both.

Commands that start from an organization — `nodes list`, `nodes tree`,
`nodes search`, `nodes create` — take it from `--org`, then `$YERTLE_ORG`.
Without either, `nodes list` and `nodes tree` span every org you belong to,
and `nodes search` and `nodes create` use your only org if you belong to just
one, and otherwise ask. To work in one org for a while, `export
YERTLE_ORG=<id>`. `yertle auth status` shows which source won.

There is no saved default: `yertle orgs use` was removed, because a default
nobody could see quietly narrowed `nodes list` and `nodes tree`. A config
file that still holds one is cleaned up, with a one-line notice, the first
time a command would have read it.

## Development

Requires [`uv`](https://docs.astral.sh/uv/) and Python 3.11+.

```bash
make install        # uv sync --extra sre --extra mcp --extra dev
make check          # lint + format-check + typecheck + test
```

See `make help` for the full target list.

## License

MIT. See [LICENSE](./LICENSE).
