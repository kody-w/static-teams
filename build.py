#!/usr/bin/env python3
"""Build deterministic static Graph-style team-chat fixtures using only Python stdlib.

data/source.json is the compact authored truth. This script expands it into
full JSON fixtures under site/v1.0/: teams.json, per-team channels.json, and
per-channel messages.json in chatMessage-like shapes. Every id is
UUIDv5(namespace, "static-teams/<entity>/<logical key>"), every timestamp is
a fixed offset from the authored epoch, output JSON is canonical (sorted
keys, two-space indent, trailing newline), and there is no wall clock and
no randomness — two builds are byte-identical.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent
SOURCE_PATH = ROOT / "data" / "source.json"
SITE_ROOT = ROOT / "site"
API_ROOT = SITE_ROOT / "v1.0"

REPO_KEY = "static-teams"
TENANT_NAME = "Aster Lane Office Systems"
TENANT_DOMAIN = "teams.asterlane.example"
IMPORTANCE_VALUES = ("normal", "high", "urgent")
EXPECTED_IDENTITY_ROLES = (
    "Customer Service Representative",
    "Customer Service Manager",
    "Support Specialist",
    "Sales Manager",
    "Account Executive",
    "Sales Representative",
    "Field Service Technician",
    "Field Service Technician",
    "Field Service Technician",
    "Field Service Technician",
)
UTC_PATTERN = re.compile(
    r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}\.\d{3}Z$"
)
GUID_PATTERN = re.compile(
    r"^[0-9a-f]{8}-[0-9a-f]{4}-[1-5][0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$"
)


class BuildError(ValueError):
    """Raised when the authored source or generated data is invalid."""


def canonical_json(value: Any) -> str:
    return json.dumps(
        value,
        allow_nan=False,
        ensure_ascii=False,
        sort_keys=True,
        indent=2,
        separators=(",", ": "),
    ) + "\n"


def parse_utc(value: str) -> datetime:
    if not isinstance(value, str) or not UTC_PATTERN.fullmatch(value):
        raise BuildError(f"datetime must be canonical UTC with milliseconds: {value!r}")
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as error:
        raise BuildError(f"datetime is not a real calendar value: {value!r}") from error
    return parsed.astimezone(timezone.utc)


def iso(value: datetime) -> str:
    return (
        value.astimezone(timezone.utc)
        .isoformat(timespec="milliseconds")
        .replace("+00:00", "Z")
    )


def record_guid(namespace: uuid.UUID, entity: str, logical_key: str) -> str:
    return str(uuid.uuid5(namespace, f"{REPO_KEY}/{entity}/{logical_key}"))


def require_string(value: Any, path: str, *, maximum: int = 200) -> str:
    if not isinstance(value, str) or not value.strip() or value != value.strip():
        raise BuildError(f"{path} must be a non-empty trimmed string")
    if len(value) > maximum:
        raise BuildError(f"{path} is longer than {maximum} characters")
    return value


def validate_source(source: dict[str, Any]) -> None:
    if not isinstance(source, dict) or set(source) != {
        "epoch",
        "namespace",
        "tenant",
        "identities",
        "teams",
    }:
        raise BuildError("source fields do not match the source contract")
    epoch = parse_utc(require_string(source["epoch"], "source.epoch", maximum=40))
    if iso(epoch) != source["epoch"]:
        raise BuildError("epoch must be canonical UTC with millisecond precision")
    namespace = require_string(source["namespace"], "source.namespace", maximum=36)
    try:
        parsed_namespace = uuid.UUID(namespace)
    except (ValueError, AttributeError) as error:
        raise BuildError("namespace must be a UUID") from error
    if str(parsed_namespace) != namespace:
        raise BuildError("namespace must be a canonical lowercase UUID")
    tenant = source["tenant"]
    if not isinstance(tenant, dict) or set(tenant) != {"name", "domain"}:
        raise BuildError("source.tenant fields do not match the source contract")
    if tenant["name"] != TENANT_NAME:
        raise BuildError("tenant name does not match the public fixture contract")
    if tenant["domain"] != TENANT_DOMAIN:
        raise BuildError("tenant domain does not match the public fixture contract")

    identities = source["identities"]
    if not isinstance(identities, list) or len(identities) != len(
        EXPECTED_IDENTITY_ROLES
    ):
        raise BuildError("source must define exactly 10 identities")
    seen_names: set[str] = set()
    for index, item in enumerate(identities):
        if not isinstance(item, dict) or set(item) != {"name", "role", "userId"}:
            raise BuildError(f"source.identities[{index}] fields are invalid")
        name = require_string(item["name"], f"source.identities[{index}].name", maximum=80)
        if not re.fullmatch(r"\S+ \S+", name):
            raise BuildError(
                f"source.identities[{index}].name must contain exactly two tokens"
            )
        if item["role"] != EXPECTED_IDENTITY_ROLES[index]:
            raise BuildError(
                f"source.identities[{index}].role must be "
                f"{EXPECTED_IDENTITY_ROLES[index]!r}"
            )
        user_id = require_string(item["userId"], f"source.identities[{index}].userId", maximum=36)
        if not GUID_PATTERN.fullmatch(user_id):
            raise BuildError(f"source.identities[{index}].userId must be a lowercase GUID")
        if name in seen_names:
            raise BuildError(f"duplicate identity name: {name}")
        seen_names.add(name)

    teams = source["teams"]
    if not isinstance(teams, list) or not teams:
        raise BuildError("source.teams must be a non-empty list")
    team_names: set[str] = set()
    for team_index, team in enumerate(teams):
        if not isinstance(team, dict) or set(team) != {"name", "description", "channels"}:
            raise BuildError(f"source.teams[{team_index}] fields are invalid")
        team_name = require_string(team["name"], f"source.teams[{team_index}].name", maximum=80)
        require_string(team["description"], f"source.teams[{team_index}].description", maximum=300)
        if team_name in team_names:
            raise BuildError(f"duplicate team name: {team_name}")
        team_names.add(team_name)
        channels = team["channels"]
        if not isinstance(channels, list) or not channels:
            raise BuildError(f"source.teams[{team_index}].channels must be a non-empty list")
        channel_names: set[str] = set()
        for channel_index, channel in enumerate(channels):
            label = f"source.teams[{team_index}].channels[{channel_index}]"
            if not isinstance(channel, dict) or set(channel) != {
                "name",
                "description",
                "messages",
            }:
                raise BuildError(f"{label} fields are invalid")
            channel_name = require_string(channel["name"], f"{label}.name", maximum=80)
            require_string(channel["description"], f"{label}.description", maximum=300)
            if channel_name in channel_names:
                raise BuildError(f"duplicate channel name in team {team_name!r}: {channel_name}")
            channel_names.add(channel_name)
            messages = channel["messages"]
            if not isinstance(messages, list):
                raise BuildError(f"{label}.messages must be a list")
            for message_index, row in enumerate(messages):
                row_label = f"{label}.messages[{message_index}]"
                if not isinstance(row, list) or len(row) != 5:
                    raise BuildError(f"{row_label} must be [from, replyTo, importance, subject, body]")
                sender, reply_to, importance, subject, body = row
                if type(sender) is not int or not 0 <= sender < len(identities):
                    raise BuildError(f"{row_label}[0] must index one of the 10 identities")
                if reply_to is not None:
                    if type(reply_to) is not int or not 0 <= reply_to < message_index:
                        raise BuildError(f"{row_label}[1] must reference an earlier message")
                    if messages[reply_to][1] is not None:
                        raise BuildError(f"{row_label}[1] must reference a root message, not a reply")
                if importance not in IMPORTANCE_VALUES:
                    raise BuildError(
                        f"{row_label}[2] importance must be one of {IMPORTANCE_VALUES}"
                    )
                if reply_to is None:
                    require_string(subject, f"{row_label}[3] (root subject)", maximum=150)
                elif subject is not None:
                    raise BuildError(f"{row_label}[3] replies must carry a null subject")
                require_string(body, f"{row_label}[4] (body)", maximum=2000)


def build_records(source: dict[str, Any]) -> dict[str, Any]:
    namespace = uuid.UUID(source["namespace"])
    epoch = parse_utc(source["epoch"])
    base = epoch - timedelta(days=2)

    teams: list[dict[str, Any]] = []
    channels_by_team: dict[str, list[dict[str, Any]]] = {}
    messages_by_channel: dict[tuple[str, str], list[dict[str, Any]]] = {}

    for team_index, team_source in enumerate(source["teams"]):
        team_id = record_guid(namespace, "teams", str(team_index))
        team_created = epoch - timedelta(days=420 - team_index * 30)
        teams.append(
            {
                "id": team_id,
                "displayName": team_source["name"],
                "description": team_source["description"],
                "createdDateTime": iso(team_created),
                "visibility": "private",
                "isArchived": False,
                "webUrl": f"https://{TENANT_DOMAIN}/l/team/{team_id}",
            }
        )
        channel_records: list[dict[str, Any]] = []
        for channel_index, channel_source in enumerate(team_source["channels"]):
            channel_id = record_guid(
                namespace, "channels", f"{team_index}/{channel_index}"
            )
            channel_created = epoch - timedelta(
                days=400 - team_index * 30 - channel_index * 7
            )
            channel_records.append(
                {
                    "id": channel_id,
                    "displayName": channel_source["name"],
                    "description": channel_source["description"],
                    "createdDateTime": iso(channel_created),
                    "membershipType": "standard",
                    "webUrl": f"https://{TENANT_DOMAIN}/l/channel/{channel_id}",
                }
            )
            message_records: list[dict[str, Any]] = []
            for message_index, row in enumerate(channel_source["messages"]):
                sender_index, reply_to, importance, subject, body = row
                identity = source["identities"][sender_index]
                created = base + timedelta(
                    minutes=team_index * 480 + channel_index * 90 + message_index * 11
                )
                reply_to_id = (
                    record_guid(
                        namespace,
                        "messages",
                        f"{team_index}/{channel_index}/{reply_to}",
                    )
                    if reply_to is not None
                    else None
                )
                message_records.append(
                    {
                        "id": record_guid(
                            namespace,
                            "messages",
                            f"{team_index}/{channel_index}/{message_index}",
                        ),
                        "replyToId": reply_to_id,
                        "messageType": "message",
                        "createdDateTime": iso(created),
                        "lastModifiedDateTime": iso(created),
                        "subject": subject,
                        "importance": importance,
                        "from": {
                            "user": {
                                "id": identity["userId"],
                                "displayName": identity["name"],
                                "userIdentityType": "aadUser",
                            }
                        },
                        "body": {"contentType": "text", "content": body},
                        "channelIdentity": {
                            "teamId": team_id,
                            "channelId": channel_id,
                        },
                        "attachments": [],
                        "mentions": [],
                        "reactions": [],
                    }
                )
            messages_by_channel[(team_id, channel_id)] = message_records
        channels_by_team[team_id] = channel_records

    return {
        "teams": teams,
        "channels": channels_by_team,
        "messages": messages_by_channel,
    }


def build_outputs(source: dict[str, Any]) -> dict[Path, bytes]:
    validate_source(source)
    records = build_records(source)
    context_root = f"https://{TENANT_DOMAIN}/v1.0/$metadata"
    outputs: dict[Path, bytes] = {}

    teams_envelope = {
        "@odata.context": f"{context_root}#teams",
        "@odata.count": len(records["teams"]),
        "value": records["teams"],
    }
    outputs[API_ROOT / "teams.json"] = canonical_json(teams_envelope).encode("utf-8")

    collection_entries: list[dict[str, Any]] = []
    message_total = 0
    channel_total = 0
    for team in records["teams"]:
        team_id = team["id"]
        channels = records["channels"][team_id]
        channel_total += len(channels)
        channels_envelope = {
            "@odata.context": f"{context_root}#teams('{team_id}')/channels",
            "@odata.count": len(channels),
            "value": channels,
        }
        channels_path = API_ROOT / "teams" / team_id / "channels.json"
        outputs[channels_path] = canonical_json(channels_envelope).encode("utf-8")
        for channel in channels:
            channel_id = channel["id"]
            messages = records["messages"][(team_id, channel_id)]
            message_total += len(messages)
            messages_envelope = {
                "@odata.context": (
                    f"{context_root}#teams('{team_id}')/channels('{channel_id}')/messages"
                ),
                "@odata.count": len(messages),
                "value": messages,
            }
            messages_path = (
                API_ROOT / "teams" / team_id / "channels" / channel_id / "messages.json"
            )
            outputs[messages_path] = canonical_json(messages_envelope).encode("utf-8")
            collection_entries.append(
                {
                    "path": messages_path.relative_to(SITE_ROOT).as_posix(),
                    "team": team["displayName"],
                    "channel": channel["displayName"],
                    "count": len(messages),
                }
            )
        collection_entries.append(
            {
                "path": channels_path.relative_to(SITE_ROOT).as_posix(),
                "team": team["displayName"],
                "channel": None,
                "count": len(channels),
            }
        )

    collection_entries.append(
        {
            "path": "v1.0/teams.json",
            "team": None,
            "channel": None,
            "count": len(records["teams"]),
        }
    )
    collection_entries.sort(key=lambda entry: entry["path"])
    for entry in collection_entries:
        payload = outputs[SITE_ROOT / entry["path"]]
        entry["bytes"] = len(payload)
        entry["sha256"] = hashlib.sha256(payload).hexdigest()
    registry = {
        "schemaVersion": 1,
        "epoch": source["epoch"],
        "tenant": source["tenant"],
        "generatedFrom": ["data/source.json"],
        "counts": {
            "teams": len(records["teams"]),
            "channels": channel_total,
            "messages": message_total,
        },
        "collections": collection_entries,
    }
    outputs[SITE_ROOT / "registry.json"] = canonical_json(registry).encode("utf-8")
    return outputs


def load_source() -> dict[str, Any]:
    try:
        with SOURCE_PATH.open("r", encoding="utf-8") as handle:
            source = json.load(
                handle,
                parse_constant=lambda value: (_ for _ in ()).throw(
                    BuildError(f"source contains non-finite JSON number {value}")
                ),
            )
    except BuildError:
        raise
    except (OSError, json.JSONDecodeError) as error:
        raise BuildError(f"cannot load {SOURCE_PATH.relative_to(ROOT)}: {error}") from error
    if not isinstance(source, dict):
        raise BuildError("source root must be an object")
    return source


def generated_paths() -> set[Path]:
    found = set(API_ROOT.rglob("*.json")) if API_ROOT.exists() else set()
    registry = SITE_ROOT / "registry.json"
    if registry.exists():
        found.add(registry)
    return {path.resolve() for path in found}


def check_outputs(outputs: dict[Path, bytes]) -> list[str]:
    drift: list[str] = []
    for path, expected in sorted(outputs.items(), key=lambda item: item[0].as_posix()):
        try:
            actual = path.read_bytes()
        except FileNotFoundError:
            drift.append(f"missing: {path.relative_to(ROOT)}")
            continue
        if actual != expected:
            drift.append(f"drift: {path.relative_to(ROOT)}")
    expected_paths = {path.resolve() for path in outputs}
    for path in sorted(generated_paths()):
        if path not in expected_paths:
            drift.append(f"stale: {path.relative_to(ROOT)}")
    return drift


def write_outputs(outputs: dict[Path, bytes]) -> None:
    expected_paths = {path.resolve() for path in outputs}
    for stale in sorted(generated_paths() - expected_paths):
        stale.unlink()
    if API_ROOT.exists():
        for directory in sorted(
            (item for item in API_ROOT.rglob("*") if item.is_dir()),
            key=lambda item: len(item.parts),
            reverse=True,
        ):
            if not any(directory.iterdir()):
                directory.rmdir()
    for path, payload in sorted(outputs.items(), key=lambda item: item[0].as_posix()):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(payload)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--check",
        action="store_true",
        help="compare generated bytes with committed outputs without writing",
    )
    args = parser.parse_args(argv)
    try:
        outputs = build_outputs(load_source())
    except BuildError as error:
        print(f"build error: {error}", file=sys.stderr)
        return 2
    if args.check:
        drift = check_outputs(outputs)
        if drift:
            print("\n".join(drift), file=sys.stderr)
            return 1
        print(f"verified {len(outputs)} deterministic generated files")
        return 0
    write_outputs(outputs)
    print(f"wrote {len(outputs)} deterministic generated files")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
