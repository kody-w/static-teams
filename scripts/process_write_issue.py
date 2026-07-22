#!/usr/bin/env python3
"""Write API bridge — GitHub Issues in, deterministic team chat out.

The read API is static JSON on GitHub Pages. Writes arrive as GitHub
Issues titled "[TEAMS] ..." carrying a fenced ```json command in the same
Graph-style shapes the read API serves. This processor validates the
command, mutates ``data/source.json`` (the authored truth), and the
workflow then reruns ``build.py`` (deterministic expansion), runs the
tests, commits, and Pages redeploys — so a write becomes globally
readable JSON in about a minute. No server.

Command shape (issue body, inside a ```json fence):

    {
      "schema": "teams-write/1.0",
      "operation": "create",              // create | update
      "entity": "messages",
      "record": {
        "team": "Customer Service",
        "channel": "Escalations",
        "from": "Jordan Lee",             // one of the 10 tenant identities
        "subject": "New escalation",      // roots only; omit when replying
        "body": "Plain text message body",
        "importance": "high",             // normal | high | urgent
        "replyToId": "<root message id>"  // optional — reply in a thread
      }
    }

Update addresses a message by its ``id`` and may change only ``importance``:

    {
      "schema": "teams-write/1.0",
      "operation": "update",
      "entity": "messages",
      "record": {"id": "<message id>", "importance": "urgent"}
    }

Simulator policy (v1): create messages, update message importance.
Everything else is rejected with a clear error.

Usage:
  python3 scripts/process_write_issue.py --event-path "$GITHUB_EVENT_PATH"
  python3 scripts/process_write_issue.py --test '{"schema": ...}'
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
import uuid
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SOURCE_PATH = ROOT / "data" / "source.json"

WRITE_SCHEMA = "teams-write/1.0"
TITLE_PREFIX = "[TEAMS]"
REPO_KEY = "static-teams"
IMPORTANCE_VALUES = ("normal", "high", "urgent")


class WriteError(ValueError):
    pass


def load_json(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def save_json(path: Path, data: dict) -> None:
    path.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def extract_command(body: str) -> dict:
    match = re.search(r"```json\s*\n(.*?)```", body or "", re.DOTALL)
    if not match:
        raise WriteError("No ```json fenced command found in the issue body")
    try:
        command = json.loads(match.group(1))
    except json.JSONDecodeError as exc:
        raise WriteError(f"Command is not valid JSON: {exc}") from exc
    if not isinstance(command, dict) or command.get("schema") != WRITE_SCHEMA:
        raise WriteError(f"Command schema must be '{WRITE_SCHEMA}'")
    return command


def message_guid(source: dict, team_index: int, channel_index: int, message_index: int) -> str:
    namespace = uuid.UUID(source["namespace"])
    return str(
        uuid.uuid5(
            namespace,
            f"{REPO_KEY}/messages/{team_index}/{channel_index}/{message_index}",
        )
    )


def require_text(value, label: str, maximum: int) -> str:
    if not isinstance(value, str) or not value.strip():
        raise WriteError(f"{label} must be a non-empty string")
    text = value.strip()
    if len(text) > maximum:
        raise WriteError(f"{label} is longer than {maximum} characters")
    return text


def locate_team(source: dict, name: str) -> int:
    for index, team in enumerate(source["teams"]):
        if team["name"].casefold() == name.casefold():
            return index
    raise WriteError(
        f"Unknown team '{name}'. Teams: "
        + ", ".join(team["name"] for team in source["teams"])
    )


def locate_channel(source: dict, team_index: int, name: str) -> int:
    channels = source["teams"][team_index]["channels"]
    for index, channel in enumerate(channels):
        if channel["name"].casefold() == name.casefold():
            return index
    raise WriteError(
        f"Unknown channel '{name}' in team "
        f"'{source['teams'][team_index]['name']}'. Channels: "
        + ", ".join(channel["name"] for channel in channels)
    )


def locate_identity(source: dict, name: str) -> int:
    for index, identity in enumerate(source["identities"]):
        if identity["name"].casefold() == name.casefold():
            return index
    raise WriteError(
        "'from' must be one of the 10 tenant identities: "
        + ", ".join(identity["name"] for identity in source["identities"])
    )


def locate_message(source: dict, message_id: str) -> tuple[int, int, int]:
    wanted = str(message_id or "").strip().lower()
    for team_index, team in enumerate(source["teams"]):
        for channel_index, channel in enumerate(team["channels"]):
            for message_index in range(len(channel["messages"])):
                if message_guid(source, team_index, channel_index, message_index) == wanted:
                    return team_index, channel_index, message_index
    raise WriteError(f"No message with id '{message_id}'")


def importance_value(record: dict, default: str = "normal") -> str:
    value = record.get("importance", default)
    if value not in IMPORTANCE_VALUES:
        raise WriteError(f"importance must be one of {list(IMPORTANCE_VALUES)}")
    return value


def create_message(source: dict, record: dict) -> dict:
    team_index = locate_team(source, require_text(record.get("team"), "team", 80))
    channel_index = locate_channel(
        source, team_index, require_text(record.get("channel"), "channel", 80)
    )
    sender_index = locate_identity(source, require_text(record.get("from"), "from", 80))
    body = require_text(record.get("body"), "body", 2000)
    importance = importance_value(record)
    channel = source["teams"][team_index]["channels"][channel_index]

    reply_to = record.get("replyToId")
    subject = record.get("subject")
    if reply_to is not None:
        target_team, target_channel, target_index = locate_message(source, reply_to)
        if (target_team, target_channel) != (team_index, channel_index):
            raise WriteError("replyToId must reference a message in the same channel")
        if channel["messages"][target_index][1] is not None:
            raise WriteError("replyToId must reference a root message, not a reply")
        if subject is not None:
            raise WriteError("replies must not carry a subject")
        reply_index = target_index
    else:
        subject = require_text(subject, "subject (required for root messages)", 150)
        reply_index = None

    message_index = len(channel["messages"])
    channel["messages"].append([sender_index, reply_index, importance, subject, body])
    return {
        "entity": "messages",
        "operation": "create",
        "id": message_guid(source, team_index, channel_index, message_index),
        "team": source["teams"][team_index]["name"],
        "channel": channel["name"],
        "from": source["identities"][sender_index]["name"],
        "importance": importance,
        "replyToId": (
            message_guid(source, team_index, channel_index, reply_index)
            if reply_index is not None
            else None
        ),
        "path": (
            "v1.0/teams/{team}/channels/{channel}/messages.json".format(
                team=team_guid(source, team_index),
                channel=channel_guid(source, team_index, channel_index),
            )
        ),
    }


def team_guid(source: dict, team_index: int) -> str:
    namespace = uuid.UUID(source["namespace"])
    return str(uuid.uuid5(namespace, f"{REPO_KEY}/teams/{team_index}"))


def channel_guid(source: dict, team_index: int, channel_index: int) -> str:
    namespace = uuid.UUID(source["namespace"])
    return str(uuid.uuid5(namespace, f"{REPO_KEY}/channels/{team_index}/{channel_index}"))


def update_message(source: dict, record: dict) -> dict:
    if "importance" not in record:
        raise WriteError("Nothing to update — v1 supports changing 'importance' only")
    unknown = set(record) - {"id", "importance"}
    if unknown:
        raise WriteError(
            "Only 'importance' can be updated in v1; unsupported fields: "
            + ", ".join(sorted(unknown))
        )
    importance = importance_value(record)
    team_index, channel_index, message_index = locate_message(source, record.get("id"))
    row = source["teams"][team_index]["channels"][channel_index]["messages"][message_index]
    previous = row[2]
    row[2] = importance
    return {
        "entity": "messages",
        "operation": "update",
        "id": message_guid(source, team_index, channel_index, message_index),
        "team": source["teams"][team_index]["name"],
        "channel": source["teams"][team_index]["channels"][channel_index]["name"],
        "changed": ["importance"],
        "importance": {"from": previous, "to": importance},
        "path": (
            "v1.0/teams/{team}/channels/{channel}/messages.json".format(
                team=team_guid(source, team_index),
                channel=channel_guid(source, team_index, channel_index),
            )
        ),
    }


HANDLERS = {
    ("create", "messages"): create_message,
    ("update", "messages"): update_message,
}


def process(command: dict) -> dict:
    operation = command.get("operation")
    entity = command.get("entity")
    record = command.get("record")
    if not isinstance(record, dict):
        raise WriteError("'record' must be an object")
    handler = HANDLERS.get((operation, entity))
    if handler is None:
        supported = ", ".join(f"{op} {ent}" for op, ent in sorted(HANDLERS))
        raise WriteError(
            f"Unsupported operation '{operation} {entity}'. Supported: {supported}"
        )
    source = load_json(SOURCE_PATH)
    receipt = handler(source, record)
    save_json(SOURCE_PATH, source)
    repository = os.environ.get("GITHUB_REPOSITORY", "")
    if "/" in repository:
        owner, name = repository.split("/", 1)
        receipt["read_url"] = f"https://{owner}.github.io/{name}/{receipt['path']}"
    else:
        receipt["read_url"] = receipt["path"]
    return receipt


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--event-path")
    parser.add_argument("--test")
    args = parser.parse_args()

    try:
        if args.test:
            command = json.loads(args.test)
            if not isinstance(command, dict) or command.get("schema") != WRITE_SCHEMA:
                raise WriteError(f"Command schema must be '{WRITE_SCHEMA}'")
        else:
            event = load_json(Path(args.event_path or os.environ["GITHUB_EVENT_PATH"]))
            issue = event.get("issue", {})
            title = issue.get("title", "")
            if not title.startswith(TITLE_PREFIX):
                print(json.dumps({"skipped": f"title lacks {TITLE_PREFIX} prefix"}))
                return 0
            command = extract_command(issue.get("body", ""))
        receipt = process(command)
    except (WriteError, KeyError, json.JSONDecodeError) as exc:
        error = {"ok": False, "error": str(exc)}
        print(json.dumps(error, indent=2))
        output = os.environ.get("GITHUB_OUTPUT")
        if output:
            with open(output, "a", encoding="utf-8") as fh:
                fh.write("ok=false\n")
                fh.write(f"receipt={json.dumps(error)}\n")
        return 1

    receipt["ok"] = True
    print(json.dumps(receipt, indent=2))
    output = os.environ.get("GITHUB_OUTPUT")
    if output:
        with open(output, "a", encoding="utf-8") as fh:
            fh.write("ok=true\n")
            fh.write(f"receipt={json.dumps(receipt)}\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
