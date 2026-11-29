"""Keeps the whole test run off this computer's own yul: its settings, its budget copy and its
keychain.

Fixtures are undone when a test ends, and work the app runs in a thread can still be going
then. So nothing here is a fixture and nothing is ever undone: `isolate()` runs once, before
any test, and lasts as long as the process. The fixtures only choose where in the scratch
folder a test works.

1. `YUL_HOME` is a scratch folder for the process: what a fixture's end goes back to.
2. The only keychain is one that refuses everything, for subprocesses too, and a real one
   cannot be set again.
3. Opening, changing or removing anything in yul's real folders raises `RealDataTouched`,
   from any thread and any code, and fails the run even when the app caught the error.
"""

from __future__ import annotations

import atexit
import os
import shutil
import sys
import tempfile
from pathlib import Path
from typing import Any

import keyring
import keyring.core
from keyring.backend import KeyringBackend
from keyring.backends import fail
from platformdirs import user_config_dir, user_data_dir

HOME_ENV = "YUL_HOME"
NO_BACKEND = "keyring.backends.fail.Keyring"

refused: list[str] = []
"""Every time something reached for real data. A test that does it on purpose clears it."""

_real: tuple[str, ...] = ()
_home: Path | None = None


class RealDataTouched(RuntimeError):
    """A test reached for the yul of this computer."""


def real_folders() -> tuple[str, ...]:
    return _real


def scratch_home() -> Path:
    """The `YUL_HOME` of the process, under which no test writes."""
    assert _home is not None, "isolate() has not run"
    return _home


def _refuse(what: str) -> RealDataTouched:
    test = os.environ.get("PYTEST_CURRENT_TEST", "outside any test")
    refused.append(f"{what} ({test})")
    return RealDataTouched(f"Tests never touch the yul of this computer: {what}")


def _is_real(value: object) -> bool:
    if not isinstance(value, str | bytes | os.PathLike):
        return False
    path = os.fsdecode(value).removeprefix("file:")
    if not os.path.isabs(path):
        path = os.path.abspath(path)
    return any(path == real or path.startswith(real + os.sep) for real in _real)


def _guard(event: str, args: tuple[Any, ...]) -> None:
    # `os.putenv` takes values, not paths: `YUL_HOME` may name a folder without opening it
    if event in ("open", "sqlite3.connect") or (
        event.startswith(("os.", "shutil.")) and event not in ("os.putenv", "os.unsetenv")
    ):
        for value in args:
            if _is_real(value):
                raise _refuse(f"{event} {os.fsdecode(value)}")


def _set_keyring(backend: KeyringBackend) -> None:
    module = type(backend).__module__
    if not module.startswith(("tests.", "keyring.backends.fail")):
        raise _refuse(f"the keychain {module}")
    _keyring_set(backend)


_keyring_set = keyring.core.set_keyring


def isolate() -> None:
    """Run once, as early as the root conftest can."""
    global _real, _home
    if _home is not None:
        return
    own = [
        user_config_dir("ynab-unlinked", "committhatline"),
        user_data_dir("ynab-unlinked", "committhatline"),
        str(Path.home() / ".config/ynab_unlinked"),
    ]
    # A scratch yul of whoever runs the tests is not the tests' either
    if given := os.environ.get(HOME_ENV):
        own.append(str(Path(given).expanduser().absolute()))
    _real = tuple(dict.fromkeys(own))

    _home = Path(tempfile.mkdtemp(prefix="yul-tests-"))
    atexit.register(shutil.rmtree, _home, ignore_errors=True)
    os.environ[HOME_ENV] = str(_home)
    os.environ.pop("YUL_KEYCHAIN_SERVICE", None)

    os.environ["PYTHON_KEYRING_BACKEND"] = NO_BACKEND
    _keyring_set(fail.Keyring())
    keyring.set_keyring = _set_keyring
    keyring.core.set_keyring = _set_keyring

    # Cannot be removed: it outlives every fixture, thread and atexit handler
    sys.addaudithook(_guard)
