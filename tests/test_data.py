import csv
import json
import random
import threading
from contextlib import nullcontext
from datetime import UTC, date, datetime, time
from decimal import Decimal
from io import BytesIO, StringIO
from types import SimpleNamespace
from unittest.mock import patch
from zipfile import ZipFile

import pytest
from fastapi import HTTPException, Request
from sortedcontainers import SortedList
from starlette.concurrency import iterate_in_threadpool

from uproot.data import (
    DATA_DICTIONARY,
    briefcase_out,
    csv_out,
    json2csv,
    jsonl_line,
    jsonl_out,
    latest,
    long_to_wide,
    noop,
    partial_matrix,
    rows_to_bytes,
    split_by_storage_kind,
    value2json,
)
from uproot.services import data_service, session_service
from uproot.stable import decode, encode
from uproot.types import GroupIdentifier, PlayerIdentifier, Value, sha256


def sequenced(rows):
    return [{**row, "!seq": seq} for seq, row in enumerate(rows, start=1)]


def test_value2json_unavailable():
    result = value2json("anything", unavailable=True)
    assert result == "null"


def test_value2json_available():
    with patch("uproot.stable.encode_raw") as mock_encode:
        mock_encode.return_value = (None, b'{"test":"data"}')
        result = value2json({"test": "data"}, unavailable=False)
        assert result == '{"test":"data"}'


def test_json2csv_null():
    assert json2csv("null") == ""


def test_json2csv_string():
    assert json2csv('"hello world"') == "hello world"
    assert json2csv('"test"') == "test"


def test_json2csv_boolean_true():
    assert json2csv("true") == "TRUE"


def test_json2csv_boolean_false():
    assert json2csv("false") == "FALSE"


def test_json2csv_number():
    assert json2csv("42") == "42"
    assert json2csv("3.14") == "3.14"


def test_json2csv_array():
    assert json2csv("[1,2,3]") == "[1,2,3]"


def test_noop():
    test_data = [
        {"field1": "value1", "field2": "value2"},
        {"field1": "value3", "field2": "value4"},
    ]

    result = list(noop(test_data))
    assert result == test_data


def test_long_to_wide():
    test_data = [
        {
            "!storage": "test_storage",
            "!field": "test_field",
            "!time": 123.456,
            "!seq": 1,
            "!context": "test_context",
            "!unavailable": False,
            "!data": "test_data",
        }
    ]

    result = list(long_to_wide(test_data))
    expected = [
        {
            "!storage": "test_storage",
            "!field": "test_field",
            "!time": 123.456,
            "!seq": 1,
            "!context": "test_context",
            "!unavailable": False,
            "test_field": "test_data",
        }
    ]

    assert result == expected


def test_long_to_wide_quoted_field():
    test_data = [
        {
            "!storage": "test_storage",
            "!field": '"quoted_field"',
            "!time": 123.456,
            "!seq": 1,
            "!context": "test_context",
            "!unavailable": False,
            "!data": "test_data",
        }
    ]

    result = list(long_to_wide(test_data))
    assert result[0]["quoted_field"] == "test_data"


def test_split_by_storage_kind():
    test_data = [
        {"!storage": "player/session1/p1", "!field": "choice"},
        {"!storage": "session/session1", "!field": "players"},
        {"!storage": "group/session1/g1", "!field": "payoff"},
        {"!storage": "player/session1/p2", "!field": "choice"},
    ]

    result = split_by_storage_kind(test_data)

    assert result == {
        "player": [test_data[0], test_data[3]],
        "session": [test_data[1]],
        "group": [test_data[2]],
    }


def test_latest_with_group_by_keeps_storage_without_group_field():
    test_data = sequenced(
        [
            {
                "!storage": "session/session1",
                "!field": "apps",
                "!time": 1.0,
                "!context": "",
                "!unavailable": False,
                "!data": ["app1"],
            },
            {
                "!storage": "player/session1/p1",
                "!field": "round",
                "!time": 2.0,
                "!context": "",
                "!unavailable": False,
                "!data": 1,
            },
            {
                "!storage": "player/session1/p1",
                "!field": "choice",
                "!time": 3.0,
                "!context": "",
                "!unavailable": False,
                "!data": "A",
            },
        ]
    )

    result = list(latest(test_data, group_by_fields=["round"]))

    assert result == [
        {"!storage": "session/session1", "!time": 1.0, "!seq": 1, "apps": ["app1"]},
        {
            "!storage": "player/session1/p1",
            "!time": 3.0,
            "!seq": 3,
            "round": 1,
            "choice": "A",
        },
    ]


def test_latest_with_group_by_keeps_player_before_first_group_value():
    test_data = sequenced(
        [
            {
                "!storage": "player/session1/p1",
                "!field": "choice",
                "!time": 1.0,
                "!context": "",
                "!unavailable": False,
                "!data": "A",
            }
        ]
    )

    result = list(latest(test_data, group_by_fields=["round"]))

    assert result == [
        {"!storage": "player/session1/p1", "!time": 1.0, "!seq": 1, "choice": "A"}
    ]


def test_latest_with_group_by_keeps_fields_from_before_group_value():
    test_data = sequenced(
        [
            {
                "!storage": "player/session1/p1",
                "!field": "treatment",
                "!time": 1.0,
                "!context": "",
                "!unavailable": False,
                "!data": "high",
            },
            {
                "!storage": "player/session1/p1",
                "!field": "round",
                "!time": 2.0,
                "!context": "",
                "!unavailable": False,
                "!data": 1,
            },
            {
                "!storage": "player/session1/p1",
                "!field": "choice",
                "!time": 3.0,
                "!context": "",
                "!unavailable": False,
                "!data": "A",
            },
            {
                "!storage": "player/session1/p1",
                "!field": "round",
                "!time": 4.0,
                "!context": "",
                "!unavailable": False,
                "!data": 2,
            },
        ]
    )

    result = list(latest(test_data, group_by_fields=["round"]))

    assert result == [
        {
            "!storage": "player/session1/p1",
            "!time": 3.0,
            "!seq": 3,
            "treatment": "high",
            "round": 1,
            "choice": "A",
        },
        {
            "!storage": "player/session1/p1",
            "!time": 4.0,
            "!seq": 4,
            "treatment": "high",
            "round": 2,
            "choice": "A",
        },
    ]


def test_latest_with_group_by_does_not_emit_extra_row_after_group_unavailable():
    test_data = sequenced(
        [
            {
                "!storage": "player/session1/p1",
                "!field": "round",
                "!time": 1.0,
                "!context": "",
                "!unavailable": False,
                "!data": 1,
            },
            {
                "!storage": "player/session1/p1",
                "!field": "choice",
                "!time": 2.0,
                "!context": "",
                "!unavailable": False,
                "!data": "A",
            },
            {
                "!storage": "player/session1/p1",
                "!field": "round",
                "!time": 3.0,
                "!context": "",
                "!unavailable": True,
                "!data": None,
            },
        ]
    )

    result = list(latest(test_data, group_by_fields=["round"]))

    assert result == [
        {
            "!storage": "player/session1/p1",
            "!time": 2.0,
            "!seq": 2,
            "round": 1,
            "choice": "A",
        }
    ]


def changes_across_apps():
    """Changes as uproot makes them: p1 runs through a survey, a game with two
    rounds and an outro before reaching the end, p2 never starts"""

    def change(uname, field, data, unavailable=False):
        return {
            "!storage": f"player/session1/{uname}",
            "!field": field,
            "!time": 1.0,
            "!context": "",
            "!unavailable": unavailable,
            "!data": data,
        }

    return sequenced(
        [
            change("p1", "app", None),  # 1
            change("p2", "app", None),  # 2
            change("p1", "app", "survey"),  # 3
            change("p1", "answer", "s"),  # 4
            change("p1", "app", "game"),  # 5
            change("p1", "block", None),  # 6
            change("p1", "round", 1),  # 7
            change("p1", "answer", "g1"),  # 8
            change("p1", "round", 2),  # 9
            change("p1", "answer", "g2"),  # 10
            change("p1", "round", None, unavailable=True),  # 11
            change("p1", "block", None, unavailable=True),  # 12
            change("p1", "app", "outro"),  # 13
            change("p1", "answer", "o"),  # 14
            change("p1", "app", None),  # 15 (end)
            change("p1", "answer", "after the end"),  # 16
        ]
    )


def test_latest_grouped_by_app_gives_apps_without_combinations_one_row():
    result = latest(changes_across_apps(), group_by_fields=["app", "block", "round"])

    assert [
        (row["!storage"], row["!seq"], row["app"], row.get("round"), row.get("answer"))
        for row in result
    ] == [
        ("player/session1/p1", 4, "survey", None, "s"),
        ("player/session1/p1", 8, "game", 1, "g1"),
        ("player/session1/p1", 10, "game", 2, "g2"),
        ("player/session1/p1", 14, "outro", None, "o"),
        ("player/session1/p2", 2, None, None, None),
    ]


def test_latest_grouped_by_app_leaves_out_states_outside_of_apps():
    result = latest(changes_across_apps(), group_by_fields=["app"])

    assert [
        (row["!storage"], row["!seq"], row["app"], row.get("answer")) for row in result
    ] == [
        ("player/session1/p1", 4, "survey", "s"),
        ("player/session1/p1", 12, "game", "g2"),
        ("player/session1/p1", 14, "outro", "o"),
        ("player/session1/p2", 2, None, None),
    ]


def test_briefcase_out():
    test_data = sequenced(
        [
            {
                "!storage": "player/session1/p1",
                "!field": "choice",
                "!time": 1.0,
                "!context": "",
                "!unavailable": False,
                "!data": "A",
            },
            {
                "!storage": "session/session1",
                "!field": "players",
                "!time": 2.0,
                "!context": "",
                "!unavailable": False,
                "!data": ["p1"],
            },
        ]
    )

    briefcase = b"".join(
        briefcase_out(
            {"latest": latest(test_data)},
            wrapper="session1",
            filetype="csv",
            readme="hello",
        )
    )

    with ZipFile(BytesIO(briefcase)) as zf:
        assert sorted(zf.namelist()) == [
            "session1/DATA_DICTIONARY.json",
            "session1/README.txt",
            "session1/SHA256SUMS",
            "session1/latest/player.csv",
            "session1/latest/session.csv",
        ]

        player_csv = zf.read("session1/latest/player.csv").decode("utf-8")
        session_csv = zf.read("session1/latest/session.csv").decode("utf-8")
        sums = zf.read("session1/SHA256SUMS").decode("utf-8")

        assert zf.read("session1/README.txt").decode("utf-8") == "hello"

    # Columns must not leak across storage kinds
    assert "choice" in player_csv and "players" not in player_csv
    assert "players" in session_csv and "choice" not in session_csv

    # SHA256SUMS covers every file, with paths relative to the wrapper
    with ZipFile(BytesIO(briefcase)) as zf:
        hashed = set()

        for line in sums.strip().split("\n"):
            digest, name = line.split("  ")
            assert sha256(zf.read(f"session1/{name}")) == digest
            hashed.add(f"session1/{name}")

        assert hashed == set(zf.namelist()) - {"session1/SHA256SUMS"}


def test_briefcase_out_jsonl():
    test_data = sequenced(
        [
            {
                "!storage": "player/session1/p1",
                "!field": "choice",
                "!time": 1.0,
                "!context": "",
                "!unavailable": False,
                "!data": "A",
            },
        ]
    )

    briefcase = b"".join(
        briefcase_out(
            {"ultralong": noop(test_data)},
            wrapper="session1",
            filetype="jsonl",
            readme="hello",
        )
    )

    with ZipFile(BytesIO(briefcase)) as zf:
        line = zf.read("session1/ultralong/player.jsonl").decode("utf-8")

    assert json.loads(line)["!field"] == "choice"


def test_grouped_format_name():
    assert data_service.grouped_format_name(["app", "round"]) == "latest_by_app_round"
    assert data_service.grouped_format_name(["a/b", "x y"]) == "latest_by_a-b_x-y"
    assert data_service.grouped_format_name(["!!!"]) == "latest_grouped"


async def test_generate_briefcase(monkeypatch):
    session_data = {
        ("player", "session1", "p1", "choice"): [Value(1.0, False, "A", "", seq=1)],
        ("session", "session1", "players"): [Value(2.0, False, ["p1"], "", seq=2)],
    }

    monkeypatch.setattr(
        data_service,
        "everything_from_session",
        lambda sname: session_data,
    )
    monkeypatch.setattr(
        data_service,
        "page_times_rows",
        lambda sname: [
            {
                "sname": sname,
                "uname": "p1",
                "show_page": 0,
                "page_name": "myapp/MyPage",
                "entered": 1.0,
                "left": 2.0,
                "context": "",
            }
        ],
    )

    briefcase = b"".join(
        await data_service.generate_briefcase("session1", [], False, wrapper="session1")
    )

    with ZipFile(BytesIO(briefcase)) as zf:
        assert sorted(zf.namelist()) == [
            "session1/DATA_DICTIONARY.json",
            "session1/README.txt",
            "session1/SHA256SUMS",
            "session1/latest/player.csv",
            "session1/latest/session.csv",
            "session1/page_times.csv",
            "session1/sparse/player.csv",
            "session1/sparse/session.csv",
            "session1/ultralong/player.csv",
            "session1/ultralong/session.csv",
        ]

        readme = zf.read("session1/README.txt").decode("utf-8")
        dictionary = json.loads(zf.read("session1/DATA_DICTIONARY.json"))
        page_times_csv = zf.read("session1/page_times.csv").decode("utf-8")

    assert "https://uproot.science/running/export/" in readme
    assert "sha256sum -c SHA256SUMS" in readme
    assert "nothing in these files is sorted by !time" in readme
    assert "DATA_DICTIONARY.json" in readme
    assert "page_times.csv" in readme
    assert "!seq" in dictionary["columns"]
    assert "myapp/MyPage" in page_times_csv


@pytest.mark.parametrize("format", ["ultralong", "sparse", "latest"])
def test_filtered_exports_include_group_members(monkeypatch, format):
    members = [PlayerIdentifier("session1", "p1"), PlayerIdentifier("session1", "p2")]
    session_data = {
        ("session", "session1", "_uproot_players"): [
            Value(1.0, False, members, "", seq=1)
        ],
        ("group", "session1", "g1", "_uproot_players"): [
            Value(2.0, False, members, "", seq=2)
        ],
    }
    monkeypatch.setattr(
        data_service, "everything_from_session", lambda sname: session_data
    )

    rows, transformer, kwargs = data_service.generate_data("session1", format, [], True)
    rows = list(transformer(rows, **kwargs))
    field = "!data" if format == "ultralong" else "players"

    assert {row["!storage"]: row[field] for row in rows} == {
        "session/session1": ["player/session1/p1", "player/session1/p2"],
        "group/session1/g1": ["player/session1/p1", "player/session1/p2"],
    }
    if format != "latest":
        assert all(row["!field"] == "players" for row in rows)


@pytest.mark.parametrize("filetype", ["csv", "jsonl"])
async def test_generate_briefcase_preserves_cleared_groups(monkeypatch, filetype):
    session_data = {
        ("player", "session1", "p1", "_uproot_group"): [
            Value(1.0, False, None, "", seq=1),
            Value(2.0, False, GroupIdentifier("session1", "g1"), "", seq=2),
            Value(3.0, False, None, "", seq=3),
        ],
    }
    monkeypatch.setattr(
        data_service, "everything_from_session", lambda sname: session_data
    )
    monkeypatch.setattr(data_service, "page_times_rows", lambda sname: [])

    briefcase = b"".join(
        await data_service.generate_briefcase(
            "session1", [], True, filetype, wrapper="session1"
        )
    )

    with ZipFile(BytesIO(briefcase)) as zf:

        def read_rows(format):
            content = zf.read(f"session1/{format}/player.{filetype}").decode()
            if filetype == "csv":
                return list(csv.DictReader(StringIO(content)))
            return [json.loads(line) for line in content.splitlines()]

        empty = "" if filetype == "csv" else None
        for format, field in (("ultralong", "!data"), ("sparse", "group")):
            rows = read_rows(format)
            assert [row["!field"] for row in rows] == ["group"] * 3
            assert [row[field] for row in rows] == [empty, "group/session1/g1", empty]

        rows = read_rows("latest")
        assert len(rows) == 1
        assert rows[0]["group"] == empty
        assert str(rows[0]["!seq"]) == "3"


@pytest.mark.parametrize("filters", [False, True])
async def test_generate_briefcase_grouped(monkeypatch, filters):
    session_data = {
        ("player", "session1", "p1", "round"): [Value(1.0, False, 1, "", seq=1)],
        ("player", "session1", "p1", "choice"): [Value(2.0, False, "A", "", seq=2)],
        ("player", "session1", "p1", "page_order"): [Value(3.0, False, [], "", seq=3)],
    }

    monkeypatch.setattr(
        data_service,
        "everything_from_session",
        lambda sname: session_data,
    )
    monkeypatch.setattr(data_service, "page_times_rows", lambda sname: [])

    briefcase = b"".join(
        await data_service.generate_briefcase(
            "session1", ["round"], filters, "jsonl", wrapper="session1"
        )
    )

    with ZipFile(BytesIO(briefcase)) as zf:
        assert sorted(zf.namelist()) == [
            "session1/DATA_DICTIONARY.json",
            "session1/README.txt",
            "session1/SHA256SUMS",
            "session1/latest/player.jsonl",
            "session1/latest_by_round/player.jsonl",
            "session1/page_times.jsonl",
            "session1/sparse/player.jsonl",
            "session1/ultralong/player.jsonl",
        ]

        readme = zf.read("session1/README.txt").decode("utf-8")
        latest_jsonl = zf.read("session1/latest/player.jsonl")
        grouped_jsonl = zf.read("session1/latest_by_round/player.jsonl")

    assert "latest_by_round/" in readme
    # Filters leave page_order out of the grouped format only
    assert b"page_order" in latest_jsonl
    assert (b"page_order" in grouped_jsonl) is not filters


async def test_generate_briefcase_reads_on_loop_and_builds_in_thread(monkeypatch):
    threads = {}

    def everything_from_session(sname):
        threads["read"] = threading.get_ident()
        return {("player", "session1", "p1", "x"): [Value(1.0, False, 1, "", seq=1)]}

    def page_times_rows(sname):
        threads["page_times"] = threading.get_ident()
        return []

    def briefcase_out(*args, **kwargs):
        threads["build"] = threading.get_ident()
        yield b""

    monkeypatch.setattr(
        data_service, "everything_from_session", everything_from_session
    )
    monkeypatch.setattr(data_service, "page_times_rows", page_times_rows)
    monkeypatch.setattr(data_service.data, "briefcase_out", briefcase_out)

    briefcase = await data_service.generate_briefcase(
        "session1", [], False, wrapper="session1"
    )

    assert "build" not in threads

    # This is how StreamingResponse consumes the briefcase
    async for _ in iterate_in_threadpool(briefcase):
        pass

    assert threads["read"] == threads["page_times"] == threading.get_ident()
    assert threads["build"] != threading.get_ident()


def test_briefcase_out_streams(monkeypatch):
    monkeypatch.setattr(data_service.data, "STREAM_CHUNK_SIZE", 1)
    test_data = sequenced(
        [
            {
                "!storage": f"player/session1/p{i}",
                "!field": "choice",
                "!time": float(i),
                "!context": "",
                "!unavailable": False,
                "!data": random.Random(i).randbytes(50_000).hex(),
            }
            for i in range(10)
        ]
    )

    chunks = list(
        briefcase_out(
            {"ultralong": noop(test_data)},
            wrapper="session1",
            filetype="csv",
            readme="hello",
        )
    )

    assert len(chunks) > 10

    with ZipFile(BytesIO(b"".join(chunks))) as zf:
        assert zf.testzip() is None
        player_csv = zf.read("session1/ultralong/player.csv")

    for i in range(10):
        assert random.Random(i).randbytes(50_000).hex().encode() in player_csv


def test_data_dictionary_covers_internal_columns():
    everything = {
        ("player", "session1", "p1", "choice"): [Value(1.0, False, "A", "", seq=1)],
    }

    rows = list(partial_matrix(everything))
    seen = set()

    for row in rows + list(long_to_wide(rows)) + list(latest(rows)):
        seen.update(key for key in row if key.startswith("!"))

    assert seen <= set(DATA_DICTIONARY["columns"])


def tombstone_row():
    return {
        "!storage": "player/session1/p1",
        "!field": "choice",
        "!time": 1.0,
        "!seq": 1,
        "!context": "app.delete:1",
        "!unavailable": True,
        "!data": None,
    }


def test_csv_export_tombstone_keeps_metadata():
    csv_text = rows_to_bytes([tombstone_row()], "csv").decode("utf-8")
    lines = csv_text.strip().split("\r\n")

    assert lines[0] == "!context,!data,!field,!seq,!storage,!time,!unavailable"
    assert lines[1] == "app.delete:1,,choice,1,player/session1/p1,1.0,TRUE"


def test_jsonl_tombstone_keeps_metadata():
    parsed = json.loads(jsonl_line(tombstone_row()))

    assert parsed["!field"] == "choice"
    assert parsed["!seq"] == 1
    assert parsed["!context"] == "app.delete:1"
    assert parsed["!unavailable"] is True
    assert parsed["!data"] is None


def test_csv_out():
    test_rows = [
        {"field1": "value1", "field2": "value2", "!unavailable": False},
        {"field1": "value3", "field2": "value4", "!unavailable": False},
    ]

    with (
        patch("uproot.data.value2json") as mock_v2j,
        patch("uproot.data.json2csv") as mock_j2c,
    ):

        mock_v2j.return_value = "mocked_json"
        mock_j2c.return_value = "mocked_csv"

        result = csv_out(test_rows)

        assert isinstance(result, str)
        # Check that headers are present (order may vary)
        assert "field1" in result and "field2" in result and "!unavailable" in result
        assert "mocked_csv" in result


def test_csv_out_empty():
    result = csv_out([])
    # Empty CSV still has a header line when no fields are present
    assert result.strip() == ""


async def test_jsonl_out_escapes_row_keys():
    row = {
        'choice "A"': "x\ny",
        "slash\\key": {"nested": True},
        "tab\tkey": [1, 2, 3],
    }
    chunks = [chunk async for chunk in jsonl_out([row])]

    assert len(chunks) == 1
    assert json.loads(chunks[0]) == row


def test_is_custom_data_export_accepts_list_of_str_keyed_dicts():
    assert data_service.is_custom_data_export([])
    assert data_service.is_custom_data_export([{"a": 1}, {"b": 2}])


def test_is_custom_data_export_rejects_non_row_values():
    assert not data_service.is_custom_data_export({"a": 1})
    assert not data_service.is_custom_data_export([{"a": 1}, "bad"])
    assert not data_service.is_custom_data_export([{1: "bad"}])


def test_generate_custom_csv():
    result = data_service.generate_custom_csv([{"a": "x", "b": 2}])
    assert result == "a,b\r\nx,2\r\n"


async def test_generate_custom_jsonl():
    rows = [{"a": "x", "b": 2}]
    chunks = [chunk async for chunk in data_service.generate_custom_jsonl(rows)]
    assert chunks == ['{"a":"x","b":2}\n']


def test_generate_custom_csv_keeps_key_order():
    result = data_service.generate_custom_csv([{"b": 1, "a": 2}])
    assert result == "b,a\r\n1,2\r\n"


def test_generate_custom_csv_orders_columns_by_first_appearance():
    rows = [{"z": 1, "page_order": 2}, {"!x": 3, "z": 4}]
    result = data_service.generate_custom_csv(rows)
    assert result.split("\r\n")[0] == "z,page_order,!x"


async def test_generate_custom_jsonl_keeps_key_order():
    rows = [{"b": 1, "a": 2}]
    chunks = [chunk async for chunk in data_service.generate_custom_jsonl(rows)]
    assert chunks == ['{"b":1,"a":2}\n']


def test_csv_export_sorts_columns():
    rows = [{"page_order": 1, "b": 2}, {"!field": 3, "a": 4}]
    csv_text = rows_to_bytes(rows, "csv").decode("utf-8")
    assert csv_text.split("\r\n")[0] == "!field,a,b,page_order"


def test_jsonl_export_sorts_columns():
    rows = [{"page_order": 1, "b": 2, "!field": 3, "a": 4}]
    jsonl_text = rows_to_bytes(rows, "jsonl").decode("utf-8")
    assert list(json.loads(jsonl_text)) == ["!field", "a", "b", "page_order"]


async def test_generate_jsonl_sorts_columns(monkeypatch):
    rows = [{"page_order": 1, "b": 2, "!field": 3, "a": 4}]
    monkeypatch.setattr(data_service, "generate_data", lambda *args: (rows, noop, {}))

    chunks = [
        chunk
        async for chunk in data_service.generate_jsonl(
            "session1", "ultralong", [], True
        )
    ]

    assert len(chunks) == 1
    assert list(json.loads(chunks[0])) == ["!field", "a", "b", "page_order"]


def test_pipeline_result_display():
    assert data_service.pipeline_result_display("hello") == "hello"
    assert data_service.pipeline_result_display({"a": 1}) == '{"a":1}'


async def test_everything_from_session_display_filters_by_time_with_sequence_ordered_history():
    values = SortedList(key=lambda value: value.seq)
    values.add(Value(10.0, False, "old", "setup", seq=1))
    values.add(Value(20.0, False, "new", "refresh", seq=2))

    with patch.object(
        data_service.cache,
        "STORE",
        SimpleNamespace(
            cache={"player": {"session1": {"player1": {"choice": values}}}}
        ),
    ):
        result, last_update = await data_service.everything_from_session_display(
            "session1",
            10.0,
        )

    assert result == {"player1": {"choice": [(20.0, False, "str", "new", "refresh")]}}
    assert last_update == 20.0


@pytest.mark.parametrize(
    "method, body, expected",
    [
        ("GET", b"ignored", None),
        ("POST", b"", None),
        ("POST", b" \n", None),
        ("POST", b"null", None),
        ("POST", b"false", False),
        ("POST", rb'"\ud83d\ude03"', "😃"),
        ("POST", rb'"\\ud800"', r"\ud800"),
        ("POST", b'{"limit":3}', {"limit": 3}),
        ("POST", b'{"limit":18446744073709551617}', {"limit": 2**64 + 1}),
    ],
)
async def test_pipeline_request_data(method, body, expected):
    async def receive():
        return {"type": "http.request", "body": body}

    request = Request({"type": "http", "method": method}, receive)

    assert await session_service.pipeline_data_from_request(request) == expected


@pytest.mark.parametrize(
    "body",
    [
        b"invalid",
        b'"\xff"',
        b"NaN",
        b"1e999",
        b"[Infinity]",
        rb'{"x":"\ud800"}',
        rb'{"\uDC00":1}',
    ],
)
async def test_pipeline_request_rejects_invalid_json(body):
    async def receive():
        return {"type": "http.request", "body": body}

    request = Request({"type": "http", "method": "POST"}, receive)

    with pytest.raises(HTTPException) as error:
        await session_service.pipeline_data_from_request(request)

    assert error.value.status_code == 400


@pytest.mark.parametrize("asynchronous", [False, True])
@pytest.mark.parametrize(
    "kwargs", [{}, {"data": None}, {"data": False}, {"data": {"limit": 3}}]
)
async def test_run_pipeline_passes_session_and_data(monkeypatch, asynchronous, kwargs):
    expected_session = SimpleNamespace(name="test-session")

    def pipeline(session, data):
        assert session is expected_session
        return session, data

    async def async_pipeline(session, data):
        return pipeline(session, data)

    monkeypatch.setattr(session_service, "session_exists", lambda *args: None)
    monkeypatch.setattr(session_service, "get_pipelines", lambda sname: ["study"])
    monkeypatch.setattr(
        session_service.s, "Session", lambda sname: nullcontext(expected_session)
    )
    monkeypatch.setattr(
        session_service.u,
        "APPS",
        {
            "study": SimpleNamespace(
                pipeline=async_pipeline if asynchronous else pipeline
            )
        },
        raising=False,
    )

    result = await session_service.run_pipeline("test-session", "study", **kwargs)

    assert result == (expected_session, kwargs.get("data"))


def test_stable_storage_sorts_keys_and_keeps_vigilance():
    assert encode({"z": 1, "a": 2}) == encode({"a": 2, "z": 1})
    with pytest.raises(ValueError, match="round-trip"):
        encode([("nested", "tuple")])


def test_model_entry_converts_identifiers_and_keeps_nonfinite_values():
    from math import isnan
    from uuid import UUID

    entry_id = UUID(int=1)
    entry = [entry_id, {"player": PlayerIdentifier("s", "Zoë")}]
    assert decode(encode(entry)) == [
        str(entry_id),
        {"player": {"sname": "s", "uname": "Zoë"}},
    ]
    stored_id, stored = decode(encode([entry_id, {"score": float("nan")}]))
    assert stored_id == str(entry_id)
    assert isnan(stored["score"])


@pytest.mark.parametrize(
    "value",
    [
        float("nan"),
        float("inf"),
        float("-inf"),
        [1, float("nan"), float("-inf")],
        (float("nan"),),
        {"a": [float("nan")], "b": {"c": float("inf")}},
        complex(float("nan"), float("inf")),
        Decimal("NaN"),
        Decimal("-sNaN12"),
        Decimal("Infinity"),
    ],
)
def test_storage_keeps_nonfinite_values(value):
    from uproot.stable import same

    restored = decode(encode(value))

    assert type(restored) is type(value)
    assert same(restored, value)
    assert encode(restored) == encode(value)


@pytest.mark.parametrize(
    "left, right",
    [
        (float("nan"), 1.0),
        ([float("nan")], (float("nan"),)),
        ({"a": float("nan")}, {"b": float("nan")}),
        ([float("nan")], [float("nan"), 1]),
        (Decimal("NaN"), Decimal("sNaN")),
        (Decimal("NaN"), Decimal(1)),
        (complex(float("nan"), 0), complex(float("nan"), 1)),
    ],
)
def test_same_distinguishes_values_other_than_nan(left, right):
    from uproot.stable import same

    assert not same(left, right)
    assert not same(right, left)


def test_storage_still_rejects_lossy_values_next_to_nan():
    with pytest.raises(ValueError, match="round-trip"):
        encode([float("nan"), ("nested", "tuple")])


def test_exports_spell_nonfinite_numbers_as_strings():
    nonfinite = {
        "nan": float("nan"),
        "inf": float("inf"),
        "minf": float("-inf"),
        "nested": {"x": [float("nan"), 1.5, "NaN and Infinity"]},
    }
    row = {"!storage": "player/s/p", **nonfinite}

    assert value2json(nonfinite["nested"]) == '{"x":["NaN",1.5,"NaN and Infinity"]}'
    assert value2json("NaN and Infinity") == '"NaN and Infinity"'
    assert json.loads(jsonl_line(row)) == {
        "!storage": "player/s/p",
        "nan": "NaN",
        "inf": "Infinity",
        "minf": "-Infinity",
        "nested": {"x": ["NaN", 1.5, "NaN and Infinity"]},
    }

    parsed = list(csv.DictReader(StringIO(csv_out([row]))))
    assert parsed == [
        {
            "!storage": "player/s/p",
            "nan": "NaN",
            "inf": "Infinity",
            "minf": "-Infinity",
            "nested": '{"x":["NaN",1.5,"NaN and Infinity"]}',
        }
    ]
    assert [float(parsed[0][k]) for k in ("inf", "minf")] == [
        float("inf"),
        float("-inf"),
    ]


def test_stable_encode_decode_date():
    test_date = date(2013, 9, 17)
    encoded = encode(test_date)
    decoded = decode(encoded)
    assert decoded == test_date
    assert isinstance(decoded, date)


def test_stable_encode_decode_time():
    test_time = time(14, 30, 45, 123456)
    encoded = encode(test_time)
    decoded = decode(encoded)
    assert decoded == test_time
    assert isinstance(decoded, time)


def test_stable_encode_decode_time_no_microseconds():
    test_time = time(14, 30, 45)
    encoded = encode(test_time)
    decoded = decode(encoded)
    assert decoded == test_time
    assert isinstance(decoded, time)


def test_stable_encode_decode_datetime():
    test_datetime = datetime(2013, 9, 17, 14, 30, 45, 123456, tzinfo=UTC)
    encoded = encode(test_datetime)
    decoded = decode(encoded)
    assert decoded == test_datetime
    assert isinstance(decoded, datetime)


def test_stable_encode_decode_datetime_no_microseconds():
    test_datetime = datetime(2013, 9, 17, 14, 30, 45, tzinfo=UTC)
    encoded = encode(test_datetime)
    decoded = decode(encoded)
    assert decoded == test_datetime
    assert isinstance(decoded, datetime)


def test_stable_encode_decode_datetime_with_timezone():
    from datetime import timedelta, timezone

    test_datetime = datetime(
        2013, 9, 17, 14, 30, 45, 123456, timezone(timedelta(hours=5, minutes=30))
    )
    encoded = encode(test_datetime)
    decoded = decode(encoded)
    assert decoded == test_datetime
    assert isinstance(decoded, datetime)
    assert decoded.tzinfo == test_datetime.tzinfo


def test_stable_encode_decode_datetime_utc():

    test_datetime = datetime(2013, 9, 17, 14, 30, 45, tzinfo=UTC)
    encoded = encode(test_datetime)
    decoded = decode(encoded)
    assert decoded == test_datetime
    assert isinstance(decoded, datetime)
    assert decoded.tzinfo == UTC


def test_stable_encode_decode_datetime_negative_offset():
    from datetime import timedelta, timezone

    # Test negative timezone offset (e.g., US timezones)
    test_datetime = datetime(
        2013, 9, 17, 14, 30, 45, tzinfo=timezone(timedelta(hours=-8))
    )
    encoded = encode(test_datetime)
    decoded = decode(encoded)
    assert decoded == test_datetime
    assert isinstance(decoded, datetime)
    assert decoded.tzinfo == test_datetime.tzinfo


def test_stable_encode_decode_datetime_fractional_offset():
    from datetime import timedelta, timezone

    # Test fractional timezone offset (e.g., India +05:30, Nepal +05:45)
    test_datetime = datetime(
        2013, 9, 17, 14, 30, 45, tzinfo=timezone(timedelta(hours=5, minutes=45))
    )
    encoded = encode(test_datetime)
    decoded = decode(encoded)
    assert decoded == test_datetime
    assert isinstance(decoded, datetime)
    assert decoded.tzinfo == test_datetime.tzinfo


def test_stable_encode_decode_time_with_timezone():
    from datetime import timedelta, timezone

    # Test that time objects can also have timezone info
    test_time = time(14, 30, 45, 123456, tzinfo=timezone(timedelta(hours=2)))
    encoded = encode(test_time)
    decoded = decode(encoded)
    assert decoded == test_time
    assert isinstance(decoded, time)
    assert decoded.tzinfo == test_time.tzinfo


def test_stable_encode_decode_time_naive():
    # Test that naive time objects remain naive
    test_time = time(14, 30, 45)
    encoded = encode(test_time)
    decoded = decode(encoded)
    assert decoded == test_time
    assert isinstance(decoded, time)
    assert decoded.tzinfo is None
    assert test_time.tzinfo is None


def test_stable_encode_decode_timezone_preservation():
    from datetime import timedelta, timezone

    # Test that different timezone objects with same offset are handled correctly
    tz1 = timezone(timedelta(hours=3))
    tz2 = timezone(timedelta(hours=3), name="Custom+3")

    dt1 = datetime(2013, 9, 17, 14, 30, 45, tzinfo=tz1)
    dt2 = datetime(2013, 9, 17, 14, 30, 45, tzinfo=tz2)

    encoded1 = encode(dt1)
    encoded2 = encode(dt2)
    decoded1 = decode(encoded1)
    decoded2 = decode(encoded2)

    # Both should decode to the same time but maintain their timezone info
    assert decoded1 == dt1
    assert decoded2 == dt2
    assert decoded1.tzinfo.utcoffset(None) == tz1.utcoffset(None)
    assert decoded2.tzinfo.utcoffset(None) == tz2.utcoffset(None)


def test_stable_encode_decode_date_edge_cases():
    # Test date boundary conditions
    test_cases = [
        date(1, 1, 1),  # Minimum valid date
        date(9999, 12, 31),  # Maximum valid date
        date(2000, 2, 29),  # Leap year date
        date(1900, 2, 28),  # Non-leap year boundary
    ]

    for test_date in test_cases:
        encoded = encode(test_date)
        decoded = decode(encoded)
        assert decoded == test_date
        assert isinstance(decoded, date)
        assert not isinstance(
            decoded, datetime
        )  # Ensure it's exactly date, not datetime


def test_stable_encode_decode_time_edge_cases():
    # Test time boundary conditions
    test_cases = [
        time(0, 0, 0),  # Midnight
        time(23, 59, 59),  # End of day
        time(12, 0, 0, 0),  # Noon with explicit zero microseconds
        time(23, 59, 59, 999999),  # Maximum time
        time(0, 0, 0, 1),  # Minimum non-zero microseconds
    ]

    for test_time in test_cases:
        encoded = encode(test_time)
        decoded = decode(encoded)
        assert decoded == test_time
        assert isinstance(decoded, time)
        assert decoded.tzinfo is None  # All test cases are naive


def test_stable_encode_decode_datetime_edge_cases():
    from datetime import timedelta, timezone

    # Test datetime boundary and edge conditions
    test_cases = [
        datetime(1, 1, 1, 0, 0, 0, tzinfo=UTC),  # Minimum datetime
        datetime(9999, 12, 31, 23, 59, 59, 999999, tzinfo=UTC),  # Maximum datetime
        datetime(2000, 2, 29, 12, 0, 0, tzinfo=UTC),  # Leap year datetime
        datetime(2013, 1, 1, 0, 0, 0, tzinfo=UTC),  # UTC at epoch boundary
        datetime(
            2013, 1, 1, 0, 0, 0, tzinfo=timezone(timedelta(hours=14))
        ),  # Maximum positive offset
        datetime(
            2013, 1, 1, 0, 0, 0, tzinfo=timezone(timedelta(hours=-12))
        ),  # Maximum negative offset
    ]

    for test_datetime in test_cases:
        encoded = encode(test_datetime)
        decoded = decode(encoded)
        assert decoded == test_datetime
        assert isinstance(decoded, datetime)
        assert decoded.tzinfo is not None
        assert decoded.tzinfo.utcoffset(None) == test_datetime.tzinfo.utcoffset(None)


def test_stable_type_ids_normative():
    # Test that the type IDs are exactly as specified
    assert encode(date(2020, 1, 1))[0] == 10
    assert encode(time(12, 0))[0] == 11
    assert encode(datetime(2020, 1, 1, 12, 0, tzinfo=UTC))[0] == 12


def test_stable_datetime_types_immutable():
    # Test that datetime types are classified as immutable
    from uproot.stable import CODEC

    immutable = CODEC.immutable_types()
    assert date in immutable
    assert time in immutable
    assert datetime in immutable


def test_stable_encode_decode_iso_format_normative():
    # Test that encoding produces valid ISO format strings
    # Test date ISO format
    test_date = date(2013, 9, 17)
    encoded = encode(test_date)
    assert encoded[0] == 10  # Type ID
    iso_string = json.loads(encoded[1:])
    assert iso_string == "2013-09-17"

    # Test time ISO format
    test_time = time(14, 30, 45, 123456)
    encoded = encode(test_time)
    assert encoded[0] == 11  # Type ID
    iso_string = json.loads(encoded[1:])
    assert iso_string == "14:30:45.123456"

    # Test datetime ISO format
    test_datetime = datetime(2013, 9, 17, 14, 30, 45, 123456, tzinfo=UTC)
    encoded = encode(test_datetime)
    assert encoded[0] == 12  # Type ID
    iso_string = json.loads(encoded[1:])
    assert iso_string == "2013-09-17T14:30:45.123456+00:00"

    # Test datetime with timezone ISO format
    from datetime import timedelta, timezone

    test_datetime_tz = datetime(
        2013, 9, 17, 14, 30, 45, tzinfo=timezone(timedelta(hours=5, minutes=30))
    )
    encoded = encode(test_datetime_tz)
    assert encoded[0] == 12  # Type ID
    iso_string = json.loads(encoded[1:])
    assert iso_string == "2013-09-17T14:30:45+05:30"


def test_stable_encode_decode_random():
    """Test basic random.Random encode/decode round-trip."""
    rng = random.Random(42)
    # Advance state a bit
    for _ in range(10):
        rng.random()

    encoded = encode(rng)
    decoded = decode(encoded)

    assert isinstance(decoded, random.Random)
    # Verify state is preserved by checking next values match
    assert rng.random() == decoded.random()
    assert rng.random() == decoded.random()
    assert rng.random() == decoded.random()


def test_stable_encode_decode_random_seeded():
    """Test random.Random with specific seed produces identical sequences."""
    rng = random.Random(12345)
    encoded = encode(rng)
    decoded = decode(encoded)

    # Generate sequences from both and verify they match
    original_values = [rng.random() for _ in range(100)]
    decoded_values = [decoded.random() for _ in range(100)]
    assert original_values == decoded_values


def test_stable_encode_decode_random_fresh():
    """Test freshly created random.Random (unseeded)."""
    rng = random.Random()
    original_state = rng.getstate()

    encoded = encode(rng)
    decoded = decode(encoded)

    assert isinstance(decoded, random.Random)
    assert decoded.getstate() == original_state


def test_stable_encode_decode_random_state_preserved():
    """Test that internal state is exactly preserved after encode/decode."""
    rng = random.Random(99999)
    # Advance state significantly
    for _ in range(1000):
        rng.random()

    original_state = rng.getstate()
    encoded = encode(rng)
    decoded = decode(encoded)

    assert decoded.getstate() == original_state


def test_stable_encode_decode_random_gauss_state():
    """Test that gauss_next state is preserved (used by gauss/normalvariate)."""
    rng = random.Random(42)
    # Call gauss to set gauss_next state
    rng.gauss(0, 1)

    original_state = rng.getstate()
    encoded = encode(rng)
    decoded = decode(encoded)

    assert decoded.getstate() == original_state
    # Verify subsequent gauss calls match
    assert rng.gauss(0, 1) == decoded.gauss(0, 1)


def test_stable_encode_decode_random_various_methods():
    """Test that various random methods produce same results after decode."""
    rng = random.Random(777)
    encoded = encode(rng)
    decoded = decode(encoded)

    # Test various methods
    assert rng.randint(0, 1000) == decoded.randint(0, 1000)
    assert rng.choice([1, 2, 3, 4, 5]) == decoded.choice([1, 2, 3, 4, 5])
    assert rng.uniform(0.0, 100.0) == decoded.uniform(0.0, 100.0)
    assert rng.randrange(0, 100, 5) == decoded.randrange(0, 100, 5)


def test_stable_encode_decode_random_shuffle_deterministic():
    """Test that shuffle produces same results after decode."""
    rng = random.Random(555)
    encoded = encode(rng)
    decoded = decode(encoded)

    list1 = [1, 2, 3, 4, 5, 6, 7, 8, 9, 10]
    list2 = [1, 2, 3, 4, 5, 6, 7, 8, 9, 10]

    rng.shuffle(list1)
    decoded.shuffle(list2)

    assert list1 == list2


def test_stable_encode_decode_random_sample_deterministic():
    """Test that sample produces same results after decode."""
    rng = random.Random(333)
    encoded = encode(rng)
    decoded = decode(encoded)

    population = list(range(100))
    sample1 = rng.sample(population, 20)
    sample2 = decoded.sample(population, 20)

    assert sample1 == sample2


def test_stable_random_type_id():
    """Test that random.Random has correct type ID."""
    assert encode(random.Random(1))[0] == 133


def test_stable_random_is_mutable():
    """Test that random.Random is classified as mutable type."""
    from uproot.stable import CODEC

    assert random.Random not in CODEC.immutable_types()


def test_stable_encode_decode_random_type_id_in_bytes():
    """Test that encoded bytes start with correct type ID."""
    rng = random.Random(42)
    encoded = encode(rng)
    assert encoded[0] == 133


def test_stable_encode_decode_random_different_seeds():
    """Test multiple Random objects with different seeds."""
    seeds = [0, 1, 42, 12345, 2**31 - 1, 2**32 - 1]

    for seed in seeds:
        rng = random.Random(seed)
        encoded = encode(rng)
        decoded = decode(encoded)

        assert isinstance(decoded, random.Random)
        assert rng.getstate() == decoded.getstate()
        # Verify sequences match
        for _ in range(10):
            assert rng.random() == decoded.random()


def test_stable_encode_decode_random_advanced_state():
    """Test Random with heavily advanced state."""
    rng = random.Random(42)
    # Advance state through many iterations
    for _ in range(10000):
        rng.random()

    original_state = rng.getstate()
    encoded = encode(rng)
    decoded = decode(encoded)

    assert decoded.getstate() == original_state


def test_stable_encode_decode_random_multiple_round_trips():
    """Test that multiple encode/decode cycles preserve state."""
    rng = random.Random(42)

    for _ in range(5):
        encoded = encode(rng)
        rng = decode(encoded)
        # Advance state between round trips
        rng.random()

    # Verify it's still a valid Random object
    assert isinstance(rng, random.Random)
    # Should be able to generate more values
    values = [rng.random() for _ in range(10)]
    assert len(values) == 10
    assert all(0.0 <= v < 1.0 for v in values)
