# Static Teams — API reference

Base URL: `https://kody-w.github.io/static-teams/`

All read endpoints are static JSON files. Every collection is an envelope:

```json
{"@odata.context": "…", "@odata.count": 3, "value": [ … ]}
```

## Read endpoints

| Endpoint | Returns |
| --- | --- |
| `v1.0/teams.json` | All teams |
| `v1.0/teams/<team_id>/channels.json` | Channels of one team |
| `v1.0/teams/<team_id>/channels/<channel_id>/messages.json` | Channel messages (threaded) |
| `registry.json` | Every collection path with count, bytes, and sha256 |

Team and channel ids are UUIDv5 values; find them by fetching `v1.0/teams.json` and the
team's `channels.json`, or read every concrete path from `registry.json`.

## Shapes

### team

| Field | Type | Notes |
| --- | --- | --- |
| `id` | string (GUID) | `uuid5(namespace, "static-teams/teams/<index>")` |
| `displayName` | string | `Customer Service`, `Sales`, `Field Ops` |
| `description` | string | |
| `createdDateTime` | string (UTC ISO, ms) | fixed offset from the authored epoch |
| `visibility` | string | always `private` |
| `isArchived` | boolean | always `false` |
| `webUrl` | string | synthetic `teams.asterlane.example` link |

### channel

| Field | Type | Notes |
| --- | --- | --- |
| `id` | string (GUID) | `uuid5(namespace, "static-teams/channels/<team>/<channel>")` |
| `displayName` | string | e.g. `Escalations`, `Deal Room — Granite Peak`, `Dispatch` |
| `description` | string | |
| `createdDateTime` | string | |
| `membershipType` | string | always `standard` |
| `webUrl` | string | |

### chatMessage

| Field | Type | Notes |
| --- | --- | --- |
| `id` | string (GUID) | `uuid5(namespace, "static-teams/messages/<team>/<channel>/<index>")` |
| `replyToId` | string or null | null for thread roots; a root message id for replies |
| `messageType` | string | always `message` |
| `createdDateTime` | string | epoch-offset UTC, strictly increasing within a channel |
| `lastModifiedDateTime` | string | equals `createdDateTime` |
| `subject` | string or null | set on roots, null on replies |
| `importance` | string | `normal`, `high`, or `urgent` |
| `from.user.id` | string (GUID) | matches `systemusers.json` in Static Dynamics 365 |
| `from.user.displayName` | string | one of the 10 Aster Lane identities |
| `from.user.userIdentityType` | string | always `aadUser` |
| `body.contentType` | string | always `text` (plain text only) |
| `body.content` | string | |
| `channelIdentity.teamId` | string | matches the path team id |
| `channelIdentity.channelId` | string | matches the path channel id |
| `attachments`, `mentions`, `reactions` | arrays | always empty in v1 |

## Identities

The 10 senders are the Static Dynamics 365 staff, same names and user ids: Jordan Lee,
Morgan Ellis, Casey Rivera, Taylor Brooks, Alex Kim, Sam Patel, Riley Chen, Cameron Wells,
Jamie Ortiz, Drew Morgan.

## Write API (`teams-write/1.0`)

Open a GitHub issue on `kody-w/static-teams` titled `[TEAMS] <anything>` with the command
in a fenced ```` ```json ```` block. The Actions workflow validates, mutates
`data/source.json`, rebuilds, tests, commits, redeploys, and posts a JSON receipt comment
before closing the issue. Invalid commands get a `rejected` label and an explanatory
comment; nothing is committed.

### create message

```json
{
  "schema": "teams-write/1.0",
  "operation": "create",
  "entity": "messages",
  "record": {
    "team": "Customer Service",
    "channel": "Escalations",
    "from": "Jordan Lee",
    "subject": "New escalation from the morning queue",
    "body": "Plain text body, up to 2000 characters.",
    "importance": "high"
  }
}
```

Rules: `team`, `channel`, and `from` are matched case-insensitively; `from` must be one of
the 10 identities; `importance` defaults to `normal`. To reply inside a thread, send
`"replyToId": "<root message id>"` and omit `subject` (replies carry a null subject and
must target a root message in the same channel).

### update message importance

```json
{
  "schema": "teams-write/1.0",
  "operation": "update",
  "entity": "messages",
  "record": {
    "id": "<message id>",
    "importance": "urgent"
  }
}
```

Only `importance` is updatable in v1. Any other operation, entity, or field is rejected
with a clear error.
