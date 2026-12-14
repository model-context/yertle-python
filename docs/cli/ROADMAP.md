# CLI write commands — game plan

Status: plan, not yet built. Written 2026-09-22.

The CLI is read-only today. The goal is parity with the web app: anything you
can do there, you can do from the terminal. **The primary user is an agent**,
the way `gh` and the `aws` CLI are primarily driven by agents and scripts, so
the shape of every command is judged by "can a model use this correctly from
`--help` alone" before "is this pleasant to type".

Everything below marked *verified* was checked against the running backend or
the generated wire client on 2026-09-22, not inferred from docs.

## What the backend actually offers

*Verified against `yertle_client/api/` and `backend/src/api/routes/nodes.py`.*

Two kinds of write endpoint, and the difference drives the whole plan.

### Simple request/response

| Operation | Endpoint | Body |
|---|---|---|
| Create node | `POST /orgs/{org}/nodes` | `title` (required), `description`, `tags`, `directories`, `public_id`, `commit_message` |
| Delete node | `DELETE /orgs/{org}/nodes/{id}` | — |
| Create branch | `POST /orgs/{org}/nodes/{id}/branches` | `name` (required), `base_branch` (default `main`) |
| Delete branch | `DELETE /.../branches/{name}` | — |
| Create PR | `POST /.../pull_requests` | `source_branch`, `title` (required), `target_branch` (default `main`), `description`, `is_draft` |
| Merge / close PR | `POST /.../pull_requests/{n}/merge` `/close` | — |

Flat, few fields, no shared state. These map onto flags one-to-one.

Tags accept either form on input — `{"team": "backend"}` or
`{"team": {"value": "backend", "link": "..."}}`. `node_service.py` normalizes a
bare string into `{"value": ...}`. Output is always the nested form.

### Full-state push — everything else

    PUT /orgs/{org}/nodes/{parent}/tree/{branch}/push

Three properties make this a different kind of operation:

1. **`state` is the complete desired state, not a patch.** The route docstring
   says so: *"clients send the complete desired state, and the server handles
   diffing and object reuse automatically."* (That was the wording at the
   time; since yertle#431 there are no stored objects, and it reads "the
   server diffs it against the branch head".) Omitted keys are **deleted**. The
   integration test carries the warning in its own payload comments —
   `# Keep same title`, `# Keep same tags`, `# Keep same directories`
   (`test_04_attach_child_node_branch.py`).
2. **`expected_head_commit` is required** (`requests.py`, Pydantic `...`) and
   enforced in `node_service.py` — a mismatch raises `ConflictError` (409).
   Every push must first read the branch head.
3. **Attachment is a canvas record, not an edge.** A child appears in the
   parent's `visual_properties` as
   `{child_node_id, position_x, position_y, z_index, width, height, rotation, transparency}`,
   with a large fixed-point coordinate space (the test uses `250000`).

So one push is: read head commit -> read complete state -> splice -> write the
whole thing back, with optimistic concurrency.

## The correction: "edit a node" is not an easy command

**There is no node update endpoint.** The full set of node operations is:

    create · delete · list · list-all · get-complete · get-canvas
    get-branch-head · push

*Verified* — that is every file in `yertle_client/api/nodes/`. No `PATCH`, no
`PUT /nodes/{id}`.

Changing a node's title, description, tags or directories therefore goes
through `push`, exactly like attaching a child. Edit and attach are not two
problems of different difficulty; they are **the same problem wearing two
hats**, along with connections and layout.

This matters for sequencing. The intuition "build the easy commands first and
the attach design will become obvious" only pays off if the easy commands
exercise the same machinery — and they do not. `nodes create`, `branches
create` and `prs create` touch none of the state, diffing, or concurrency
code. Building all of them teaches us nothing about `push`.

That is not an argument against building them. They are needed regardless, they
are genuinely low-risk, and they establish the conventions every later command
inherits. It is only an argument against expecting an answer to fall out of
them.

## We already know the shape of the answer

The ideal workflow, as stated: *create all the nodes, then in a single commit
attach all the children to the parent with the desired connections, properly
spaced.*

That is a description of one `push` call. The full-state replace that makes
attaching a single child awkward is exactly what makes attaching twenty
children natural — one request, one commit, children and connections and
layout together, no interleaving and no read-modify-write race.

The API is built for the batch case. It is the one-at-a-time verb that fights
it. So the design question is not "how do we attach one child safely" but
"what is the smallest declarative surface that covers a whole subtree" — with
single-child attach as a convenience on top, not the primitive underneath.

## Phases

All three shipped, in `yertle` 0.4.0 and 0.5.0. This section is kept as the
record of what was built and why, not as a list of work to pick up — the
reasoning below is what is still worth reading. Open work lives in GitHub
issues (model-context/yertle-python#43).


### Phase 1 — the simple writes — SHIPPED

- `yertle nodes create <title>` with `--description` (and, since #80,
  `--description-file`, as on `prs create`), `--tag key=value`
  (repeatable, matching `nodes search`), `--dir`, `--public-id`, `--message`
- `yertle nodes delete <id>` with a confirmation prompt and `--yes` to skip it
- `yertle branches create <name>` / `list` / `delete`, node-scoped
- `yertle prs create` / `list` / `show` / `merge` / `close`

No state machinery, no concurrency. Establishes the conventions in
*Principles* below and gets the CLI writing at all.

**Known wart to design around:** a created node is an orphan. After two
creates, `test_04` asserts `visual_properties_main: 0` — nothing is attached to
anything. The hierarchy endpoint then reports it as a *root*, so `nodes tree`
lists it at the top level beside the org's real root rather than inside the
hierarchy. An agent's first attempt will produce an invisible node, and the fix
requires understanding branches, head commits and full-state pushes.

Fix it in `create`'s **output**, not its signature: print the new id and the
exact next command to attach it. That costs nothing and distorts nothing.

### Rejected: a `--parent` flag on `create`

An earlier draft proposed `nodes create <title> --parent <id>`, doing
create-then-attach in one command. **Rejected**, because it is wrong for the
workflow we actually care about — an agent creating several children and
attaching them together.

Creating five children with `--parent P` produces:

- **Five commits on P's branch** instead of one, for what is conceptually a
  single change.
- **Five full read-modify-write cycles** over P's entire state, rather than
  one.
- **A 409 storm if the agent parallelizes.** Each push carries
  `expected_head_commit`, and each successful push invalidates the value the
  others are holding. Four of five fail. Agents parallelize independent-looking
  work by default, and five `create` calls look independent.
- **A layout that cannot be good.** Spacing children sensibly requires knowing
  how many there are. Placed one at a time, each call can only guess, and
  "properly spaced" is unreachable by construction.

The flag optimizes the single-node case at the cost of the batch case, and the
batch case is the normal one. Two commands (`create`, then `attach`) is one
mental model for both, instead of a shortcut whose failure mode is a
conflict storm.

### Phase 2 — one honest push layer — SHIPPED

One SDK primitive, in `yertle.nodes`, that owns the whole sequence: read head,
read complete state, apply a caller-supplied change, push, retry once on 409.
Everything state-shaped is built on it — edit, attach, connect, lay out.

**Attach is variadic from day one.** Not a single-child verb that callers loop
over:

    yertle nodes attach <child> [<child>...] --to <parent>

One push, one commit, every child and its placement decided together. This is
the direct expression of the workflow — create the nodes, then attach them all
at once — and it is the reason the `--parent` flag above was rejected rather
than deferred. The single-child case is just the batch case with one argument,
so there is no second code path and no incremental-layout heuristic to invent.

Connections belong in the same call once they exist, for the same reason: they
are part of the one change being described, and splitting them out means a
second commit and a second chance to conflict.

The failure mode to design against is specific and severe: **a push that sends
only the fields it means to change silently deletes the parent's tags and
directories.** It returns 200 and a commit id while doing it. That is the
failure shape `CLAUDE.md` names — something standing in for the real thing and
reporting success — and it would ship green. Whatever the implementation, a
test that asserts tags and directories survive an unrelated change is
mandatory, and should be written before the feature.

### Phase 3 — declarative authoring, one node at a time — SHIPPED

    yertle nodes show <id> --format json > diagram.json
    # ...edit...
    yertle nodes apply -f diagram.json -m "what changed"

One node's whole desired state in one document: its own fields, tags and
directories, which children it contains and where they sit, and the
connections between those children. Maps 1:1 onto `push` with no translation
layer, and is the shape a model is best at — emit one document rather than
orchestrate twenty calls that can each fail halfway.

**One node, deliberately.** An earlier draft of this section said "subtree",
which was wrong and worth correcting rather than quietly dropping. A node's
document lists its children by id; a child that has children of its own has
its own document. So a three-level diagram is one `apply` per non-leaf node,
not one `apply` for the whole thing.

That is the right boundary, decided 2026-10-16, and it is the backend's too:
`push` is per-node, and a node is the unit that has a branch, a head commit
and a concurrency check. A multi-node apply would have to be N pushes with no
transaction around them, so a failure halfway would leave a partial diagram
with nothing to roll back — a worse shape than N honest commands, and one
whose partial-failure story would have to be invented for a need nobody has
hit yet.

Nothing here is outstanding. **Do not pick this up as unfinished work.**

#### Why this is the target, and not just ergonomics

An MCP server can tell an agent "read the diagram before writing to it,"
because the instruction sits inches from the call. A CLI cannot match that.
`--help` is a real channel — it is how an agent learns any CLI, and why `gh`
and `aws` work well for them — and error messages are a better one still
(`git`'s `hint:` lines teach more than its documentation does). But all of it
is **advice an agent can skip**.

So do not rely on it. Make the unsafe thing impossible instead.

*Verified 2026-09-22:* `GET /complete` returns an undocumented top-level key,
present only in `additional_properties` and absent from the typed model:

    "_branch_context": {
      "branch": "main",
      "commit": "a64edca5-a874-4255-a22b-4066712d89ee",
      "loaded_from_branch": true
    }

**The same read that returns the state returns its base commit** — exactly
what `push` requires as `expected_head_commit`. That collapses the problem:

- `nodes get` emits a document that is precisely `apply`'s input format,
  carrying its own base commit.
- **`apply` refuses a document with no base commit**, with a message naming
  the read that produces one.

An agent cannot skip the read, because the read is the only way to obtain a
valid input. An instruction has been replaced with a precondition. Concurrency
falls out for free: a stale embedded commit is a specific, explainable 409
rather than a silent clobber.

This is `kubectl get -o yaml` -> edit -> `kubectl apply -f`, and it is why
that workflow is safe for agents with no tool description attached.

**Tested, 2026-10-16.** This section makes a falsifiable claim: that an agent
with no briefing can drive the CLI safely, because a valid write document can
only be obtained by reading. An agent with no prior context was given the
CLI and built a high-quality diagram of the Anthropic platform with it.

That is the evidence for keeping the precondition — the refusal to accept a
document without an `expected_head_commit` — even though it looks like
friction when you already know the workflow. It is recorded here because it
is the kind of result that gets forgotten and then re-litigated as "why does
apply reject my hand-written file".

A verb-per-mutation surface cannot get here. `nodes attach --to P` must do a
hidden read, and a hidden read is a hidden merge policy the caller can neither
see nor reason about.

#### Hazards to settle before building

1. **SETTLED 2026-09-23** — the read is a superset of the write, and that
   turns out to be harmless. `push`'s `state` takes **five** sections:
   `node` / `tags` / `directories` / `visual_properties` / `connections`.
   An earlier version of this doc said four and omitted `connections`,
   which is half of what "build a diagram" means — it is handled in
   `state_diff_service.compare_states`, same as the rest.

   The read also returns `_branch_context`, `child_nodes`, `parent_nodes`,
   `ingress_connections`, `egress_connections`, `metadata` and
   `documentation` — all derived views, about 29% of the payload on a
   four-child node.

   `compare_states` matches sections by name (`if "tags" in new_state`),
   so unknown top-level keys are **silently ignored**. Verified against
   prod: pushing `/complete`'s entire response back verbatim is accepted
   and lossless — tags, directories, title and description all survive.

   Nested keys behave differently, and the difference is useful:
   `visual_properties`, `connections` and `tags` items are rebuilt from an
   explicit field list, so unknown keys inside them are **dropped** —
   which means a document can carry read-only annotations (a child's
   title beside its id) and still round-trip. `node` is the exception: it
   is stored whole, so junk put there is persisted.

   This is being designed properly backend-side rather than worked around
   here — see yertle#374, which proposes
   `GET /orgs/{org}/nodes/{node}/tree/{branch}` returning a document that
   is valid push input.

2. **Every push re-pins every child.** `node_service.py`:

       if "ref" not in vp:
           vp["ref"] = {}
       vp["ref"]["snapshot_commit_id"] = str(child_branch.head_commit)

   Unconditional, from the child's *current* head. So a push that changes only
   the parent's title silently advances every child's pin, and the
   `?resolve_children=snapshot` view changes without anyone asking. **An apply
   that looks like a no-op is not semantically a no-op.** A dry run has to
   surface it, and the backend arguably should stop overwriting a `ref` the
   client supplied.

3. **Coordinates are unbounded floats.** Real data has
   `position_x: -129.664158033288`. The `250000` integers in
   `test_04_attach_child_node_branch.py` are that test's choice, not a fixed
   point scheme. Layout code should assume a free float plane.

#### Safety rails on `apply`

Four small mechanisms, each refusing for one specific reason, rather than one
blanket `--force`. A single catch-all flag ends up in an agent's template line
and then gates nothing.

| Mechanism | Guards against | On failure |
|---|---|---|
| Base commit in the document (`--expected-commit` overrides) | Concurrent modification | 409 — "branch moved, re-read" |
| Missing base commit | A fabricated document | Refuse, naming the read that produces one |
| Three-way diff | — | Always shown; `--dry-run` prints and exits 0 |
| `--allow-deletes` | Clobbering | Refuse, listing exactly what would be deleted |

**Concurrency and completeness are different problems.** `expected_head_commit`
only solves the first. An agent can fetch the head cheaply from
`/tree/{branch}/head` without ever reading the state, hand-write a document
containing only the children it cares about, and push it with a perfectly
valid commit id — deleting the parent's tags and directories on the way
through. The commit was current; the state was incomplete. So the commit check
cannot be the deletion gate, and the deletion gate cannot be the commit check.

**Derive intent, do not require proof of it.** Because the document carries a
base commit, `apply` can re-read the state at that commit and classify every
difference:

    in document, not in base  ->  addition
    in both, different        ->  modification
    in base, not in document  ->  deletion

That turns "did they read first?" from a matter of trust into arithmetic, and
the gate then goes on what the change *does* rather than on whether a ritual
was followed. It also makes for an honest error: "this would delete 3 tags and
1 child; pass --allow-deletes if you meant it" names a consequence, where "you
did not read first" only describes process.

If the current head differs from the document's base commit, that is drift,
not merely a conflict — say so, rather than failing with a bare 409.

**What the diff must show**, beyond additions and deletions:

    Applying to "Root" (a64edca5) on branch main

      Children       + Payments API, + Ledger DB
                     - Legacy Queue
      Tags           ~ team: backend -> platform
      Directories    (unchanged)
      Child pins     ! 4 children will be re-pinned to their current head

The last line is hazard 2 above. Nobody would think to ask for it, and the
diff is the only place it becomes visible — a push that changes one title
silently advances every child's snapshot pin.

**Validate locally before sending.** A FastAPI 422 is a nested blob;
`diagram.json: visual_properties[2] missing child_node_id` is actionable.
Worth checking further that every `child_node_id` exists and belongs to this
org — a typo'd UUID otherwise pushes successfully and leaves a visual property
pointing at nothing.

**Do not validate layout.** Uniform spacing is not correct-by-definition: real
diagrams have clusters, deliberate gaps, and nodes of different sizes.
Rejecting a valid layout for failing a house style is how a tool gets routed
around. The useful version is generation — `--auto-layout` places nodes that
have no position and leaves explicit ones alone, which solves the actual
problem (an agent emitting nodes without coordinates) without asserting taste.
Any spacing check should be a warning naming what looks off, never an error.

**Confirm on a TTY, require the flag otherwise** — the `gh` convention. Never
block on a prompt when stdin is not a terminal; that is the one failure mode
that hangs an agent indefinitely rather than failing it.

**Sequencing:** none of this can be built before hazard 1 is settled. A
trustworthy diff requires knowing which keys `push` actually consumes.

#### Open

Whether `apply` creates missing nodes or requires them to exist first.
Creating them makes the document self-contained — the whole ideal workflow in
one command — but means `apply` spans both endpoint families and has to reason
about partial failure.

## Principles for agent-facing commands

- **Flags, not a wizard.** An interactive prompt is unusable by the primary
  user and makes the command unscriptable. `--help` is the tool schema.
- **Flags, not a JSON blob**, for the simple writes. A blob yields a Pydantic
  validation dump instead of "missing `--title`", and puts the schema where
  the CLI cannot check it. Phase 3's `apply` is the deliberate exception: a
  whole subtree is genuinely a document.
- **Every mutating command prints the resulting id and supports
  `--format json`**, so one command's output feeds the next.
- **`--dry-run` shows the diff before pushing.** This matters far more than
  usual when the API's native mode is full-state replace. Gate the destructive
  half specifically (`--allow-deletes`), never behind a blanket `--force` —
  see *Safety rails on `apply`*.
- **Idempotence where it is cheap.** Attaching an already-attached child is a
  no-op success, not a duplicate.
- **Conflicts are a distinct, explainable failure.** A 409 means the branch
  moved; say that, and say to retry.

## Guardrails

- `YERTLE_READ_COMMANDS` in the SRE agent allowlists **(noun, verb) pairs**
  precisely so a write verb cannot enter under a read noun. No command from
  this roadmap goes in it. Enforced by
  `test_allowlist_admits_no_write_commands`.
- The MCP server is read-only by construction — the `RouteMap` filter mounts
  GET operations only — so these commands cannot leak into it. Keep it that
  way.

## Related

- `docs/todo/todo.txt` item 1 — `--format json` is not 1:1 with the backend
  response. Worth settling before write commands make round-tripping
  (read a state, edit it, push it back) a normal thing to do.
- #60 — every command takes a short id (8+ characters of a UUID) wherever it
  takes an org or node id, and tables show ids that short. The backend
  resolves them in paths; the CLI resolves a node to its full id once, in
  `resolve_node()`, so nothing downstream sees a short id.
- #62 — commands that take a node id no longer take an org as well: they look
  it up from the node (`GET /nodes/{id}`, or `/public/nodes/{id}` without a
  token). `--org` and `$YERTLE_ORG` become a check that must match. Short id prefixes (#60) extend
  that resolver, now `resolve_node()` in `cli/_context.py`; an org written
  into the argument (#61) would too.
- `yertle orgs use` removed. It saved a default org to `config.json`, which
  after #62 applied to only four commands and silently narrowed two of them.
  Short ids made `--org` cheap to type, and `$YERTLE_ORG` covers a standing
  choice in plain sight. `nodes search` and `nodes create` use your only org
  when you belong to one. Kept as a hidden command for one release that names
  the replacement; a saved org is removed from the config with a notice.
