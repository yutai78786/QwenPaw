"""Fork-only probe instrumentation for r213 manual-retry triage.

Prints the full traceback behind every TransportError.from_exception call
(the supervisor's except block), logs os.replace denials on the state file,
and records each RelayNodeStore.save outcome. With MZ_FIX_RETRY=1 the store
saves pass retry_windows_replace=True (the existing product hatch).
Probe carrier; never part of an upstream PR.
"""

import atexit
import os
import threading
import traceback
from pathlib import Path

from qwenpaw.remote_access import store as store_mod
from qwenpaw.remote_access.connection import TransportError

TARGET = "platform-node.json"
_real_replace = os.replace
_stats = {"denied": 0, "replaces": 0}


def _replace(source, target, *a, **k):
    if Path(target).name == TARGET:
        _stats["replaces"] += 1
        try:
            return _real_replace(source, target, *a, **k)
        except PermissionError:
            _stats["denied"] += 1
            print("MZ_REPLACE_DENIED " + str(target), flush=True)
            traceback.print_exc()
            raise
    return _real_replace(source, target, *a, **k)


os.replace = _replace

_orig_from_exc = TransportError.from_exception.__func__


def _from_exc(cls, exc):
    print("MZ_TRANSPORT_ERROR BEGIN " + type(exc).__name__, flush=True)
    traceback.print_exc()
    print("MZ_TRANSPORT_ERROR END", flush=True)
    return _orig_from_exc(cls, exc)


TransportError.from_exception = classmethod(_from_exc)

_real_save = store_mod.RelayNodeStore.save


def _save(self, state):
    node = state.registered_node
    nonce = node.dpop_nonce if node is not None else None
    try:
        result = _real_save(self, state)
    except Exception as exc:
        print(
            "MZ_SAVE_FAIL nonce=%s exc=%s" % (nonce, type(exc).__name__),
            flush=True,
        )
        raise
    print(
        "MZ_SAVE_OK nonce=%s thread=%s"
        % (nonce, threading.current_thread().name),
        flush=True,
    )
    return result


store_mod.RelayNodeStore.save = _save

if os.environ.get("MZ_FIX_RETRY") == "1":
    _real_wja = store_mod.write_json_atomic

    def _wja(*a, **k):
        k["retry_windows_replace"] = True
        return _real_wja(*a, **k)

    store_mod.write_json_atomic = _wja


def _summary():
    print("MZ_PROBE_STATS " + str(_stats), flush=True)


atexit.register(_summary)