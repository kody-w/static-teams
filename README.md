# Static Teams

**Deterministic, zero-dependency, serverless team chat for the Aster Lane Office Systems tenant.**

Static Teams serves three teams, six channels, and threaded channel messages as plain,
read-only JSON on GitHub Pages, in Graph-style collaboration shapes (`teams.json`,
`teams/<team_id>/channels.json`, `teams/<team_id>/channels/<channel_id>/messages.json`).
It is one member of a family of static simulators built around one shared fictional world,
so agents can join records across systems:

- Messages in **Customer Service / Escalations** cite CRM case **CAS-260138** (the Harbor
  Lights Grocery aisle-four refrigeration alarm and its telemetry alert) and the Lakeview
  University benefits-portal outage (**INC0010001** / **CAS-260137**).
- **Sales / Deal Room — Granite Peak** threads cite real CRM opportunity names and values
  (for example `Granite Finch Labs — Office sensor deployment` at $8,325.00).
- **Field Ops / Dispatch** coordinates the **CAS-260132** spindle-vibration follow-up
  against real work order numbers (WO-260100 … WO-260114).
- `from.user` identities are the same 10 staff members (names and ids) as the
  [Static Dynamics 365](https://kody-w.github.io/static-dynamics-365/) tenant's
  `systemusers.json`.

**Live API:** https://kody-w.github.io/static-teams/

> **Disclaimer.** This is an independently authored simulator serving Graph-style
> collaboration shapes. All records are synthetic; customer domains use `.example`,
> and phone data uses reserved 555 numbers. It is not affiliated with, endorsed by,
> or claiming parity with Microsoft or any vendor. All people, organizations, and
> message content are fictional.

## Quickstart

Requirements: Python 3.11+. There is nothing to install.

```sh
python3 build.py --check
python3 -m http.server --directory site 8000
```

Open <http://localhost:8000/>. To regenerate committed fixtures after editing
`data/source.json`:

```sh
python3 build.py
python3 -m unittest discover -s tests -p 'test_*.py'
```

The build uses only the Python standard library: a fixed UTC epoch (all timestamps are
index-derived offsets), UUIDv5 identifiers (`uuid5(namespace, "static-teams/<entity>/<key>")`),
canonical sorted JSON with a trailing newline, and no wall clock or randomness — two builds
are byte-identical, and `python3 build.py --check` fails on any byte of drift.

## Fixture example

```sh
curl 'https://kody-w.github.io/static-teams/v1.0/teams.json'
```

Every collection is an envelope with `@odata.context`, `@odata.count`, and `value`.
Message records are chatMessage-shaped:

```json
{
  "id": "…uuid5…",
  "replyToId": null,
  "messageType": "message",
  "createdDateTime": "2026-07-16T17:30:00.000Z",
  "subject": "Harbor Lights aisle-four refrigeration alarm (CAS-260138)",
  "importance": "urgent",
  "from": {"user": {"id": "…", "displayName": "Casey Rivera", "userIdentityType": "aadUser"}},
  "body": {"contentType": "text", "content": "Escalating CAS-260138: …"},
  "channelIdentity": {"teamId": "…", "channelId": "…"}
}
```

Discover every collection path and count in [`site/registry.json`](site/registry.json).

## Write API

Writes are GitHub Issues — no server, no secrets. Open an issue titled `[TEAMS] …`
whose body contains a fenced ```` ```json ```` command with schema `teams-write/1.0`:

- **create** a message in a channel (`from` must be one of the 10 tenant identities;
  add `replyToId` to reply in a thread),
- **update** a message's `importance` by `id`.

The workflow validates the command, mutates `data/source.json`, reruns the deterministic
build, gates on the test suite, commits, and redeploys Pages — the write becomes globally
readable JSON in about a minute. Everything else is rejected with a clear error.
See [API.md](API.md) for the full command reference.

## Repository layout

```text
.github/workflows/   CI, Pages deployment, and the Issues write bridge
data/source.json     compact authored truth (the only hand-edited data file)
site/                deployable static root (index.html + generated v1.0/ fixtures)
site/v1.0/           Graph-style read-only JSON collections
scripts/             Issues-as-CRUD write processor
tests/               stdlib unittest suite (no pytest)
build.py             standard-library deterministic generator
API.md               endpoint table, shapes, and write commands
```

## Validation

```sh
python3 build.py --check
python3 -m unittest discover -s tests -p 'test_*.py' -v
```

Tests cover byte-identical double builds, counts derived from the authored source,
UUIDv5 re-derivation of every id, envelope and registry integrity, thread and identity
cross-references, shared-world anchors (CAS-260138, INC0010001, CAS-260132, WO numbers,
opportunity names/values), source rejection vectors, and the write bridge (create,
threaded reply, importance update, and explicit rejections).

## License and trademarks

Released under the [MIT License](LICENSE).

Microsoft, Microsoft Teams, and Microsoft Graph are trademarks of the Microsoft group of
companies. This project is not affiliated with, endorsed by, or supported by Microsoft.
It is an independently authored simulator for development and education, not a production
replacement for any Microsoft product.
