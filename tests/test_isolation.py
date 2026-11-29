"""The safety net itself: whatever a test does, the yul of this computer stays as it was."""

import os
import sqlite3
import subprocess
import sys
import threading
from collections.abc import Callable, Iterator
from pathlib import Path

import keyring
import pytest
from keyring.backends import fail

from tests.helpers import isolation
from tests.helpers.isolation import RealDataTouched
from ynab_unlinked import keychain
from ynab_unlinked.config import LatestConfig, paths
from ynab_unlinked.config.models.v4 import ConfigV4
from ynab_unlinked.store import store_path

pytestmark = pytest.mark.version("V4")


@pytest.fixture
def reached() -> Iterator[list[str]]:
    """What was refused, which this test caused on purpose."""
    yield isolation.refused
    isolation.refused.clear()


@pytest.fixture
def real_paths(monkeypatch: pytest.MonkeyPatch) -> None:
    """The worst case: the paths yul works out are this computer's own."""
    monkeypatch.delenv(paths.HOME_ENV)


@pytest.mark.parametrize(
    "touch",
    [
        pytest.param(lambda folder: (folder / "config.json").read_text(), id="read"),
        pytest.param(lambda folder: (folder / "config.json").write_text("{}"), id="write"),
        pytest.param(lambda folder: folder.mkdir(parents=True, exist_ok=True), id="mkdir"),
        pytest.param(lambda folder: (folder / "config.json").unlink(), id="remove"),
        pytest.param(lambda folder: os.replace(__file__, folder / "config.json"), id="replace"),
        pytest.param(lambda folder: sqlite3.connect(folder / "store.sqlite"), id="database"),
        pytest.param(
            lambda folder: sqlite3.connect(f"file:{folder / 'store.sqlite'}", uri=True), id="uri"
        ),
    ],
)
@pytest.mark.parametrize("folder", isolation.real_folders())
def test_a_real_folder_cannot_be_touched(
    reached: list[str], folder: str, touch: Callable[[Path], object]
):
    with pytest.raises(RealDataTouched):
        touch(Path(folder))

    assert len(reached) == 1


def test_the_folders_yul_really_uses_are_the_ones_guarded(real_paths: None):
    for path in (
        paths.config_path(),
        paths.v1_config_path(),
        store_path(),
        paths.web_storage_dir(),
    ):
        assert any(path.is_relative_to(folder) for folder in isolation.real_folders())


def test_a_config_is_not_saved_over_the_real_one(
    config_v4: LatestConfig, monkeypatch: pytest.MonkeyPatch, real_paths: None, reached: list[str]
):
    # As left by the fixtures of a test that ended
    monkeypatch.setattr(ConfigV4, "path", staticmethod(paths.config_path))

    with pytest.raises(RealDataTouched):
        config_v4.save()


def test_a_thread_is_refused_too(real_paths: None, reached: list[str]):
    thread = threading.Thread(target=lambda: suppressed(paths.config_path().read_text))
    thread.start()
    thread.join()

    assert len(reached) == 1


def suppressed(call: Callable[[], object]) -> None:
    """The app logs what goes wrong and carries on."""
    try:
        call()
    except Exception:
        return


def test_what_the_app_caught_is_still_told(real_paths: None, reached: list[str]):
    suppressed(paths.config_path().read_text)

    [said] = reached
    assert said.startswith("open ")
    assert "test_what_the_app_caught_is_still_told" in said


def test_after_a_test_there_is_a_scratch_home_and_no_keychain(yul_home: Path):
    outer = pytest.MonkeyPatch()
    outer.setenv(paths.HOME_ENV, str(isolation.scratch_home()))
    try:
        assert not paths.config_path().is_relative_to(yul_home)
        assert paths.config_path().is_relative_to(isolation.scratch_home())
        assert keychain.service_name() != keychain.DEFAULT_SERVICE
    finally:
        outer.undo()
    assert isinstance(keyring.get_keyring(), fail.Keyring)
    assert not keychain.available()


def test_a_real_keychain_cannot_be_set(reached: list[str]):
    class RealKeyring(fail.Keyring):
        pass

    RealKeyring.__module__ = "keyring.backends.macOS"

    with pytest.raises(RealDataTouched):
        keyring.set_keyring(RealKeyring())

    assert isinstance(keyring.get_keyring(), fail.Keyring)


def test_a_subprocess_has_no_keychain_either():
    code = "from ynab_unlinked import keychain; print(keychain.available())"

    ran = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, check=True)

    assert ran.stdout.strip() == "False"
