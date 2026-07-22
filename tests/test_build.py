from __future__ import annotations

import copy
import hashlib
import importlib.util
import json
import re
import subprocess
import sys
import tempfile
import unittest
import uuid
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]

SPEC = importlib.util.spec_from_file_location("static_build", ROOT / "build.py")
assert SPEC and SPEC.loader
build = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(build)

WRITE_SPEC = importlib.util.spec_from_file_location(
    "write_bridge", ROOT / "scripts" / "process_write_issue.py"
)
assert WRITE_SPEC and WRITE_SPEC.loader
write_bridge = importlib.util.module_from_spec(WRITE_SPEC)
WRITE_SPEC.loader.exec_module(write_bridge)

UTC_RE = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}\.\d{3}Z$")


def load(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


class BuildTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.source = build.load_source()
        cls.namespace = uuid.UUID(cls.source["namespace"])
        cls.api = ROOT / "site" / "v1.0"
        cls.teams = load(cls.api / "teams.json")

    def channel_fixtures(self):
        for team_index, team in enumerate(self.teams["value"]):
            channels = load(self.api / "teams" / team["id"] / "channels.json")
            for channel_index, channel in enumerate(channels["value"]):
                messages = load(
                    self.api
                    / "teams"
                    / team["id"]
                    / "channels"
                    / channel["id"]
                    / "messages.json"
                )
                yield team_index, team, channel_index, channel, messages

    def test_two_builds_are_byte_identical(self) -> None:
        first = build.build_outputs(build.load_source())
        second = build.build_outputs(build.load_source())
        self.assertEqual(first, second)
        for payload in first.values():
            self.assertTrue(payload.endswith(b"\n"))

    def test_check_matches_every_committed_output(self) -> None:
        result = subprocess.run(
            [sys.executable, "build.py", "--check"],
            cwd=ROOT,
            check=False,
            capture_output=True,
            text=True,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        expected = len(build.build_outputs(build.load_source()))
        self.assertIn(f"verified {expected} deterministic generated files", result.stdout)

    def test_counts_derive_from_source(self) -> None:
        self.assertEqual(self.teams["@odata.count"], len(self.source["teams"]))
        self.assertEqual(len(self.teams["value"]), len(self.source["teams"]))
        for team_index, team, channel_index, channel, messages in self.channel_fixtures():
            source_team = self.source["teams"][team_index]
            source_channel = source_team["channels"][channel_index]
            self.assertEqual(team["displayName"], source_team["name"])
            self.assertEqual(channel["displayName"], source_channel["name"])
            self.assertEqual(messages["@odata.count"], len(source_channel["messages"]))
            self.assertEqual(len(messages["value"]), len(source_channel["messages"]))

    def test_every_id_is_rederivable_via_uuid5(self) -> None:
        def guid(entity: str, key: str) -> str:
            return str(uuid.uuid5(self.namespace, f"static-teams/{entity}/{key}"))

        seen: set[str] = set()
        for team_index, team, channel_index, channel, messages in self.channel_fixtures():
            self.assertEqual(team["id"], guid("teams", str(team_index)))
            self.assertEqual(channel["id"], guid("channels", f"{team_index}/{channel_index}"))
            for message_index, message in enumerate(messages["value"]):
                expected = guid(
                    "messages", f"{team_index}/{channel_index}/{message_index}"
                )
                self.assertEqual(message["id"], expected)
                self.assertNotIn(message["id"], seen)
                seen.add(message["id"])

    def test_all_outputs_parse_and_registry_hashes_match(self) -> None:
        registry = load(ROOT / "site" / "registry.json")
        self.assertEqual(registry["counts"]["teams"], len(self.source["teams"]))
        self.assertEqual(
            registry["counts"]["channels"],
            sum(len(team["channels"]) for team in self.source["teams"]),
        )
        self.assertEqual(
            registry["counts"]["messages"],
            sum(
                len(channel["messages"])
                for team in self.source["teams"]
                for channel in team["channels"]
            ),
        )
        for entry in registry["collections"]:
            payload = (ROOT / "site" / entry["path"]).read_bytes()
            self.assertEqual(entry["bytes"], len(payload))
            self.assertEqual(entry["sha256"], hashlib.sha256(payload).hexdigest())
            envelope = json.loads(payload)
            self.assertEqual(entry["count"], envelope["@odata.count"])
            self.assertEqual(entry["count"], len(envelope["value"]))

    def test_cross_references_resolve(self) -> None:
        identities = {
            item["userId"]: (item["name"], item["role"])
            for item in self.source["identities"]
        }
        for _, team, _, channel, messages in self.channel_fixtures():
            roots = {
                message["id"]
                for message in messages["value"]
                if message["replyToId"] is None
            }
            by_id = {message["id"]: message for message in messages["value"]}
            for message in messages["value"]:
                self.assertEqual(message["channelIdentity"]["teamId"], team["id"])
                self.assertEqual(message["channelIdentity"]["channelId"], channel["id"])
                self.assertIn(message["importance"], ("normal", "high", "urgent"))
                self.assertRegex(message["createdDateTime"], UTC_RE)
                self.assertEqual(message["body"]["contentType"], "text")
                self.assertTrue(message["body"]["content"].strip())
                user = message["from"]["user"]
                self.assertIn(user["id"], identities)
                self.assertEqual(user["displayName"], identities[user["id"]][0])
                if message["replyToId"] is None:
                    self.assertTrue(message["subject"])
                else:
                    self.assertIn(message["replyToId"], roots)
                    self.assertIsNone(message["subject"])
                    self.assertGreater(
                        message["createdDateTime"],
                        by_id[message["replyToId"]]["createdDateTime"],
                    )

    def test_shared_world_anchors_are_present(self) -> None:
        corpus = "\n".join(
            message["body"]["content"]
            + " "
            + (message["subject"] or "")
            for _, _, _, _, messages in self.channel_fixtures()
            for message in messages["value"]
        )
        for anchor in (
            "CAS-260138",
            "Harbor Lights Grocery",
            "telemetry alert",
            "INC0010001",
            "Lakeview University",
            "CAS-260137",
            "CAS-260132",
            "Granite Peak Manufacturing",
            "WO-260102",
            "WO-260106",
            "WO-260111",
            "Granite Finch Labs — Office sensor deployment",
            "$8,325.00",
            "Maple Thread Textiles — Preventive maintenance program",
            "$7,575.00",
        ):
            self.assertIn(anchor, corpus)

    def test_key_channels_carry_the_authored_volume(self) -> None:
        key_channels = {
            ("Customer Service", "Escalations"),
            ("Sales", "Deal Room — Granite Peak"),
            ("Field Ops", "Dispatch"),
        }
        for team in self.source["teams"]:
            for channel in team["channels"]:
                if (team["name"], channel["name"]) in key_channels:
                    self.assertGreaterEqual(len(channel["messages"]), 10)
                    self.assertLessEqual(len(channel["messages"]), 14)

    def test_invalid_source_is_rejected(self) -> None:
        pristine = build.load_source()
        mutations = [
            lambda source: source["teams"][0]["channels"][0]["messages"][0].__setitem__(0, 99),
            lambda source: source["teams"][0]["channels"][0]["messages"][1].__setitem__(1, 1),
            lambda source: source["teams"][0]["channels"][0]["messages"][0].__setitem__(2, "loud"),
            lambda source: source["teams"][0]["channels"][0]["messages"][1].__setitem__(3, "reply subject"),
            lambda source: source["teams"][0]["channels"][0]["messages"][0].__setitem__(4, ""),
            lambda source: source["identities"][0].__setitem__("userId", "not-a-guid"),
            lambda source: source["tenant"].__setitem__("name", "Someone Else"),
            lambda source: source.__setitem__("epoch", "2026-07-18T17:00:00Z"),
        ]
        for mutate in mutations:
            source = copy.deepcopy(pristine)
            mutate(source)
            with self.subTest(mutation=mutate):
                with self.assertRaises(build.BuildError):
                    build.build_outputs(source)


class WriteBridgeTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tempdir = tempfile.TemporaryDirectory()
        self.addCleanup(self.tempdir.cleanup)
        self.source_path = Path(self.tempdir.name) / "source.json"
        self.source_path.write_text(
            (ROOT / "data" / "source.json").read_text(encoding="utf-8"),
            encoding="utf-8",
        )
        patcher = mock.patch.object(write_bridge, "SOURCE_PATH", self.source_path)
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_create_message_appends_a_valid_row(self) -> None:
        receipt = write_bridge.process(
            {
                "schema": "teams-write/1.0",
                "operation": "create",
                "entity": "messages",
                "record": {
                    "team": "Customer Service",
                    "channel": "Escalations",
                    "from": "Jordan Lee",
                    "subject": "Follow-up on the aisle-four unit",
                    "body": "Scheduling the post-repair inspection for CAS-260138.",
                    "importance": "high",
                },
            }
        )
        source = json.loads(self.source_path.read_text(encoding="utf-8"))
        channel = source["teams"][0]["channels"][1]
        self.assertEqual(channel["messages"][-1][0], 0)
        self.assertEqual(channel["messages"][-1][2], "high")
        expected_id = str(
            uuid.uuid5(
                uuid.UUID(source["namespace"]),
                f"static-teams/messages/0/1/{len(channel['messages']) - 1}",
            )
        )
        self.assertEqual(receipt["id"], expected_id)
        build.build_outputs(source)

    def test_create_reply_targets_a_root_in_the_same_channel(self) -> None:
        source = json.loads(self.source_path.read_text(encoding="utf-8"))
        root_id = write_bridge.message_guid(source, 0, 1, 0)
        receipt = write_bridge.process(
            {
                "schema": "teams-write/1.0",
                "operation": "create",
                "entity": "messages",
                "record": {
                    "team": "Customer Service",
                    "channel": "Escalations",
                    "from": "Casey Rivera",
                    "body": "Unit held temperature overnight.",
                    "replyToId": root_id,
                },
            }
        )
        self.assertEqual(receipt["replyToId"], root_id)
        mutated = json.loads(self.source_path.read_text(encoding="utf-8"))
        self.assertEqual(mutated["teams"][0]["channels"][1]["messages"][-1][1], 0)
        build.build_outputs(mutated)

    def test_update_importance_by_id(self) -> None:
        source = json.loads(self.source_path.read_text(encoding="utf-8"))
        message_id = write_bridge.message_guid(source, 2, 1, 0)
        receipt = write_bridge.process(
            {
                "schema": "teams-write/1.0",
                "operation": "update",
                "entity": "messages",
                "record": {"id": message_id, "importance": "urgent"},
            }
        )
        self.assertEqual(receipt["importance"], {"from": "high", "to": "urgent"})
        mutated = json.loads(self.source_path.read_text(encoding="utf-8"))
        self.assertEqual(mutated["teams"][2]["channels"][1]["messages"][0][2], "urgent")
        build.build_outputs(mutated)

    def test_rejections_are_explicit(self) -> None:
        base = {
            "team": "Customer Service",
            "channel": "Escalations",
            "from": "Jordan Lee",
            "subject": "x y",
            "body": "z",
        }
        rejected = [
            {"schema": "teams-write/1.0", "operation": "delete", "entity": "messages", "record": {"id": "x"}},
            {"schema": "teams-write/1.0", "operation": "create", "entity": "teams", "record": {}},
            {"schema": "teams-write/1.0", "operation": "create", "entity": "messages", "record": {**base, "from": "Nobody Here"}},
            {"schema": "teams-write/1.0", "operation": "create", "entity": "messages", "record": {**base, "importance": "loud"}},
            {"schema": "teams-write/1.0", "operation": "create", "entity": "messages", "record": {**base, "channel": "Nope"}},
            {"schema": "teams-write/1.0", "operation": "update", "entity": "messages", "record": {"id": "not-real", "importance": "high"}},
            {"schema": "teams-write/1.0", "operation": "update", "entity": "messages", "record": {"id": "x", "body": "no"}},
        ]
        pristine = self.source_path.read_text(encoding="utf-8")
        for command in rejected:
            with self.subTest(command=command):
                with self.assertRaises(write_bridge.WriteError):
                    write_bridge.process(command)
        self.assertEqual(self.source_path.read_text(encoding="utf-8"), pristine)


if __name__ == "__main__":
    unittest.main()
