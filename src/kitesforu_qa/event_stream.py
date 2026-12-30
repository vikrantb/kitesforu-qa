"""Reads the create api's server-sent event stream as the JSON events its ``data:`` lines carry.

The create api streams each event as one ``data: <json>`` line, and a blank line ends a frame (api
``services/understanding/intake_stream.py`` for ``POST /v1/create/understand``, and the planning stream of
``POST /v1/create/intake`` before it). Every qa client of those streams reads them here: ``scripts/canary_loop.py``
and ``scripts/verification_intake.py``. Standard library only, so a script run by any ``python3`` can import it.
"""
from __future__ import annotations

import json
from typing import Any, Dict, Iterable, Iterator


def json_events(chunks: Iterable[str]) -> Iterator[Dict[str, Any]]:
    """Each JSON object a ``data:`` line carries, in the order the chunks bring it.

    A chunk may hold part of a frame or several frames; an event is read once the blank line that ends its frame has
    arrived. A ``data:`` line that is empty, is not JSON, or holds JSON that is not an object is skipped, and so is any
    other line (``event:``, ``id:``, a comment). Text left without its closing blank line when the chunks end is not
    an event.
    """
    buf = ""
    for chunk in chunks:
        if not chunk:
            continue
        buf += chunk
        while "\n\n" in buf:
            raw, buf = buf.split("\n\n", 1)
            for line in raw.split("\n"):  # not splitlines: the JSON may hold a raw U+2028 or U+0085
                if not line.startswith("data:"):
                    continue
                payload = line[len("data:"):].strip()
                if not payload:
                    continue
                try:
                    event = json.loads(payload)
                except json.JSONDecodeError:
                    continue
                if isinstance(event, dict):
                    yield event
