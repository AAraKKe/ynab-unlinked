import asyncio
import sys
import threading
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from typing import Any

import httpx
from nicegui import ElementFilter, run, ui
from nicegui.testing import User as NiceGUIUser
from nicegui.testing.general import nicegui_reset_globals
from pytest_mock import MockerFixture

TOKEN = "test-session-token"
PORT = 8765
"""The port the test app pretends to listen on: its guard only accepts this Host."""
BASE_URL = f"http://127.0.0.1:{PORT}"


@contextmanager
def fresh_nicegui() -> Iterator[None]:
    """NiceGUI's global reset, minus its habit of unloading our modules.

    On exit the reset drops from `sys.modules` every module that registered a page (here
    `ynab_unlinked.web.views.onboarding`) and all its parents, `ynab_unlinked` included. Later
    imports would then load a second copy of the package, and patches applied to one copy would
    miss code bound to the other.
    """
    ours = {
        name: module
        for name, module in sys.modules.items()
        if name == "ynab_unlinked" or name.startswith("ynab_unlinked.")
    }
    try:
        with nicegui_reset_globals():
            yield
    finally:
        sys.modules.update(ours)


WAIT_SECONDS = 10
"""How long `User.should_see` / `should_not_see` and `eventually` wait before failing.

Long on purpose: they return as soon as the page is right, so a passing test never pays it. A
shorter wait is a guess at how long a handler run off the loop takes, and a busy CI runner
makes that guess wrong.
"""


POLL_SECONDS = 0.005
"""How often the helpers below look again. Handlers run off the loop finish in a few ms."""


async def _poll(check: Callable[[], bool], seconds: float) -> None:
    """Return once `check` passes or about `seconds` went by.

    Counts sleeps instead of reading a clock: `today` freezes `time.monotonic`.
    """
    for _ in range(round(seconds / POLL_SECONDS)):
        if check():
            return
        await asyncio.sleep(POLL_SECONDS)


async def eventually(check: Callable[[], bool]) -> None:
    """Wait for a background handler (a click that reads the store or saves) to finish."""
    await _poll(check, WAIT_SECONDS)
    assert check()


async def finish_background_work(seconds: float = WAIT_SECONDS) -> None:
    """Wait for the threads of `run.io_bound` to end, and fail if one does not.

    A test that waits for what is on disk can end while the app still works in a thread (it
    reloads the config after saving it). NiceGUI's reset drops the pool without waiting, so
    that work went on with the fixtures of the test already undone.
    """
    pool = run.thread_pool
    pool.shutdown(wait=False, cancel_futures=True)

    def ended() -> bool:
        return not any(thread.is_alive() for thread in pool._threads)

    await _poll(ended, seconds)
    assert ended(), "Work of the app is still running off the loop when the test ends"


async def arrived(user: NiceGUIUser, path: str) -> None:
    """Wait for the browser to be at `path`, after a click that goes to another page.

    The app shows a page first and tells the browser its address after (`history.pushState`,
    which NiceGUI sends one turn of the event loop later). `should_see` can return in between,
    so reading `user.back_history` right after it fails now and then, mostly on a slow runner.
    """
    await _poll(lambda: user.back_history[-1] == path, WAIT_SECONDS)
    assert user.back_history[-1] == path


class User(NiceGUIUser):
    """NiceGUI's simulated user, looking at the page every 5 ms for up to `WAIT_SECONDS`.

    NiceGUI checks `retries` times, 100 ms apart (50 ms for `should_not_see`): the wait before
    failing is then a guess of how long the page takes, which flakes on a slow runner. Here
    `retries` is accepted for NiceGUI's signature but every check waits the same, long time.

    A text with a marker, `should_see("3 new / 7", marker="count-1")`, is the element marked
    `count-1` showing that text, itself or in something it holds. NiceGUI drops the marker
    there and looks for the text anywhere on the page, so the check passes on a toast or on
    another card: too early for what the test reads next, or for the wrong reason altogether.
    A text with `kind` or `content` cannot be honoured and is refused.

    `raised` holds every exception the app handled instead of the code that was running: one
    out of a click handler, a timer or a background task. NiceGUI logs those and carries on,
    so the page a test reads can look right while the handler died half way. The `guest`
    fixture fails a test that leaves one there (`check_raised`); a test about such a failure
    asserts on `raised` and clears it. `scripts` holds the code sent to the browser.
    """

    def __init__(self, client: httpx.AsyncClient) -> None:
        super().__init__(client)  # type: ignore[arg-type]
        self.raised: list[Exception] = []
        self.scripts: list[str] = []

    def check_raised(self) -> None:
        """Fail when the app handled an exception the test did not account for."""
        if self.raised:
            lines = "\n".join(f"  {type(error).__name__}: {error}" for error in self.raised)
            raise AssertionError(
                "The app handled an exception a handler raised (the traceback is in the "
                f"captured log):\n{lines}"
            )

    def _simulate_javascript(self, code: str) -> None:
        self.scripts.append(code)
        super()._simulate_javascript(code)

    def _sees(
        self,
        target: str | type[ui.element] | None = None,
        kind: type[ui.element] | None = None,
        marker: str | list[str] | None = None,
        content: str | list[str] | None = None,
    ) -> bool:
        if isinstance(target, str) and (kind is not None or content is not None):
            raise TypeError(
                "A text target takes a marker only: NiceGUI would ignore kind= and content= "
                "here. Pass marker= and content= without a target instead."
            )
        if isinstance(target, str) and marker is not None:
            return self._marked_shows(target, marker)
        return super()._sees(target, kind, marker, content)

    def _marked_shows(self, text: str, marker: str | list[str]) -> bool:
        """Whether a visible element with `marker` shows `text`, itself or in a descendant."""
        scope = self._current_scope()

        def visible(**filters: Any) -> ElementFilter[ui.element]:
            found = ElementFilter(only_visible=True, local_scope=False, **filters)
            return found.within(instance=scope) if scope is not None else found

        with self._client:
            showing = set(visible(content=text))
            return any(
                element in showing or any(e in showing for e in element.descendants())
                for element in visible(marker=marker)
            )

    def _build_error_message(
        self,
        target: str | type[ui.element] | None = None,
        kind: type[ui.element] | None = None,
        marker: str | list[str] | None = None,
        content: str | list[str] | None = None,
    ) -> str:
        message = super()._build_error_message(target, kind, marker, content)
        if isinstance(target, str) and marker is not None:
            _, _, page = message.partition(" on the page:")
            return f"element marked {marker!r} showing {target!r} on the page:{page}"
        return message

    async def should_see(
        self,
        target: str | type[ui.element] | None = None,
        *,
        kind: type[ui.element] | None = None,
        marker: str | list[str] | None = None,
        content: str | list[str] | None = None,
        retries: int = 3,
    ) -> None:
        await _poll(lambda: self._sees(target, kind, marker, content), WAIT_SECONDS)
        # One last look that passes, or fails with NiceGUI's own message
        await super().should_see(target, kind=kind, marker=marker, content=content, retries=1)  # type: ignore[call-overload]

    async def should_not_see(
        self,
        target: str | type[ui.element] | None = None,
        *,
        kind: type[ui.element] | None = None,
        marker: str | list[str] | None = None,
        content: str | list[str] | None = None,
        retries: int = 3,
    ) -> None:
        await _poll(lambda: not self._sees(target, kind, marker, content), WAIT_SECONDS)
        await super().should_not_see(  # type: ignore[call-overload]
            target, kind=kind, marker=marker, content=content, retries=1
        )


def record_threads(mocker: MockerFixture, owner: type, method: str) -> list[str]:
    """Patch `owner.method` to note the name of each thread it runs on, then call through.

    For the blocking calls the app must keep off the event loop: a name equal to
    `threading.main_thread().name` means a call froze every open page.
    """
    original = getattr(owner, method)
    threads: list[str] = []

    def record(*args: Any, **kwargs: Any) -> Any:
        threads.append(threading.current_thread().name)
        return original(*args, **kwargs)

    mocker.patch.object(owner, method, record)
    return threads
