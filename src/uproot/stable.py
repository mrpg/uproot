# Copyright Max R. P. Grossmann, Holger Gerhardt, et al., 2025.
# SPDX-License-Identifier: LGPL-3.0-or-later

"""JSON for presentation and typed storage for uproot values."""

import json
from typing import Any
from uuid import UUID

from appendmuch import Codec
from appendmuch.codec import jd, jl, json_value

import uproot.types as t


def json_text(value: Any, *, indent: int | None = None) -> str:
    """Keep the order chosen by the experiment for templates and messages."""
    return json.dumps(
        json_value(value),
        ensure_ascii=False,
        allow_nan=False,
        indent=indent,
        separators=(",", ":") if indent is None else None,
    )


def json_bytes(value: Any, *, indent: int | None = None) -> bytes:
    return json_text(value, indent=indent).encode("utf-8")


def parse_json(data: str | bytes) -> Any:
    """Read UTF-8 JSON supplied by a user or a client."""
    raw = data.encode("utf-8") if isinstance(data, str) else data
    value = jl(raw)
    # Python accepts unpaired surrogate escapes. Check that the result can
    # be sent back as UTF-8 when a surrogate escape might be present.
    if b"\\ud" in raw or b"\\uD" in raw:
        json_bytes(value)
    return value


# Storage uses jd, which sorts keys for deterministic change detection.
CODEC = Codec()


def is_model_entry(v: Any) -> bool:
    """Model entries are [UUID, entry_dict] — re-parsed through pydantic on read,
    so non-serializable values (e.g. PlayerIdentifier) inside the dict are intentional.
    """
    return (
        isinstance(v, list)
        and len(v) == 2
        and isinstance(v[0], UUID)
        and isinstance(v[1], dict)
    )


CODEC.vigilant_skip = is_model_entry

# Register uproot-specific types

CODEC.register(
    t.SessionIdentifier,
    65,
    lambda d: jd(d.sname),
    lambda r: t.SessionIdentifier(jl(r)),
)

CODEC.register(
    t.PlayerIdentifier,
    64,
    lambda d: jd([d.sname, d.uname]),
    lambda r: t.PlayerIdentifier(*jl(r)),
)

CODEC.register(
    t.GroupIdentifier,
    66,
    lambda d: jd([d.sname, d.gname]),
    lambda r: t.GroupIdentifier(*jl(r)),
)

CODEC.register(
    t.ModelIdentifier,
    67,
    lambda d: jd([d.sname, d.mname]),
    lambda r: t.ModelIdentifier(*jl(r)),
)

# Bunch: list[PlayerIdentifier] — uses predicate to distinguish from plain list
CODEC.register(
    list,
    132,
    jd,
    lambda r: t.Bunch(t.PlayerIdentifier(**el) for el in jl(r)),
    mutable=True,
    predicate=lambda d: bool(d) and all(isinstance(el, t.PlayerIdentifier) for el in d),
)


def encode(data: Any) -> bytes:
    return CODEC.encode(data)


def decode(allbytes: bytes) -> Any:
    return CODEC.decode(allbytes)


def encode_raw(data: Any) -> tuple[int, bytes]:
    return CODEC.encode_raw(data)
