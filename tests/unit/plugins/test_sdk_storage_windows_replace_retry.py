# -*- coding: utf-8 -*-
"""Plugin storage must survive transient Windows replace denials.

Regression for the run193 win311 unit failure: a reader holding
``runs.json`` open made ``os.replace`` raise ``PermissionError``
``[WinError 5]``; ``write_bytes`` had no retry, the channel run ``end``
notification was swallowed by the worker, and the event was lost
permanently (the test predicate could never be satisfied again).

The Windows error shape is simulated on any platform by attaching
``winerror`` to the injected ``PermissionError``; POSIX errors carry no
``winerror`` and must keep propagating without retry.
"""

import json
import os

import pytest

from qwenpaw.plugins.storage import PluginStorage


@pytest.fixture()
def store(tmp_path):
    root = tmp_path / "store"
    root.mkdir()
    return PluginStorage(root, guard=lambda: None)


def _denial(winerror):
    exc = PermissionError(13, "Access is denied (simulated Windows denial)")
    if winerror is not None:
        exc.winerror = winerror
    return exc


def _install_replace(monkeypatch, failures):
    """Fail the first ``len(failures)`` replace calls, then delegate."""
    real_replace = os.replace
    calls = {"n": 0}

    def fake_replace(src, dst):
        calls["n"] += 1
        if calls["n"] <= len(failures):
            raise failures[calls["n"] - 1]
        return real_replace(src, dst)

    monkeypatch.setattr(os, "replace", fake_replace)
    return calls


def _events(store):
    return json.loads(store.read_bytes("runs.json"))


def test_baseline_write(store):
    store.write_json("runs.json", [{"phase": "start"}])
    assert _events(store) == [{"phase": "start"}]


@pytest.mark.parametrize("winerror", [5, 32, 33])
def test_transient_denial_recovers(store, monkeypatch, winerror):
    store.write_json("runs.json", [{"phase": "start"}])
    calls = _install_replace(monkeypatch, [_denial(winerror)])

    store.write_json("runs.json", [{"phase": "start"}, {"phase": "end"}])

    assert calls["n"] == 2
    assert _events(store) == [{"phase": "start"}, {"phase": "end"}]


def test_persistent_denial_still_raises(store, monkeypatch, tmp_path):
    store.write_json("runs.json", [{"phase": "start"}])
    calls = _install_replace(monkeypatch, [_denial(5) for _ in range(10)])

    with pytest.raises(PermissionError):
        store.write_json(
            "runs.json",
            [{"phase": "start"}, {"phase": "end"}],
        )

    # Bounded: initial attempt + two retries, then the error propagates.
    assert calls["n"] == 3
    assert _events(store) == [{"phase": "start"}]
    # The temporary file must not leak next to the destination.
    assert sorted(p.name for p in (tmp_path / "store").iterdir()) == [
        "runs.json",
    ]


def test_posix_permission_error_not_retried(store, monkeypatch):
    store.write_json("runs.json", [{"phase": "start"}])
    calls = _install_replace(monkeypatch, [_denial(None)])

    with pytest.raises(PermissionError):
        store.write_json(
            "runs.json",
            [{"phase": "start"}, {"phase": "end"}],
        )

    assert calls["n"] == 1
    assert _events(store) == [{"phase": "start"}]
