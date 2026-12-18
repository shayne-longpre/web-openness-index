"""Read public descriptors without silently overwriting conflicting declarations."""

import json


def _unique(pairs: list[tuple[str, object]]) -> dict[str, object]:
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError("ambiguous JSON")
    return result


def _bad_number(_: str) -> None:
    raise ValueError("JSON numbers must be finite")


def read_descriptor(body: bytes) -> object:
    return json.loads(
        body.decode("utf-8-sig"), object_pairs_hook=_unique, parse_constant=_bad_number
    )
