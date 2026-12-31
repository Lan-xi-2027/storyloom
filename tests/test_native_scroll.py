"""Real-Tk tests for the scrollable character-profile form in the native desktop app.

The user-facing regression: the character profile page had no vertical scrollbar and
could not be scrolled by wheel or drag, so fields below the fold were unreachable in
the minimum 1080x700 window. These tests drive the real Tk widgets, never a stub.
"""

from __future__ import annotations

import gc
import time
from typing import Any

import pytest

from storyloom.desktop.config import desktop_config
from storyloom.native.runtime import NativeRuntime

WINDOW_GEOMETRY = "1080x700+20+20"
SCALINGS = (1.33, 2.0)
OWN_WHEEL_CLASSES = {"Text", "Listbox", "Treeview"}
CHARACTER_FIELDS = (
    "summary",
    "appearance",
    "outfit",
    "personality",
    "background",
    "relationships",
    "voice",
    "catchphrases",
    "notes",
)

CHARACTER_SEED: tuple[dict[str, str], ...] = (
    {
        "name": "Mara",
        "aliases": "M",
        "role": "Traveler waiting for the last train",
        "age": "22",
        "gender": "female",
        "summary": "A young traveler on the empty Bellweather platform, carrying a letter.",
        "appearance": (
            "Long dark coat, rain in her hair, a small leather satchel across one shoulder."
        ),
        "personality": "Quiet, observant, and hesitant about leaving the town behind.",
        "background": (
            "She holds an unsigned letter and waits for a train that was reported cancelled."
        ),
        "relationships": "Knows The Porter by sight; trusts nobody else at the station.",
        "voice": "Low and steady, with long pauses before every answer.",
        "catchphrases": "The last train has not left yet.",
        "notes": "Generic offline demo character.",
    },
    {
        "name": "The Porter",
        "aliases": "porter",
        "role": "Station porter",
        "age": "",
        "gender": "male",
        "summary": "A porter who wheels a cart past the locked ticket office and warns Mara.",
        "appearance": "Grey uniform, cap pulled low, a brass lantern on his cart.",
        "personality": "Kind but evasive; he knows more than he says.",
        "background": "He has worked the night platform for thirty years.",
        "relationships": "Mara asked him about the last train.",
        "voice": "Hoarse whisper.",
        "catchphrases": "Mind the gap after dark.",
        "notes": "Generic offline demo character.",
    },
    {
        "name": "Station Master",
        "aliases": "",
        "role": "Keeper of the locked ticket office",
        "age": "50",
        "gender": "male",
        "summary": "The station master keeps the clock wound and the doors locked.",
        "appearance": "Peaked cap, tired eyes, keys at his belt.",
        "personality": "Formal and superstitious.",
        "background": "He has never seen the last train leave on time.",
        "relationships": "He reports to nobody in town.",
        "voice": "Clipped, official.",
        "catchphrases": "The timetable is the timetable.",
        "notes": "Generic offline demo character.",
    },
)


def create_root(scaling: float) -> Any:
    """Create a Tk root; retry because the bundled Tcl runtime can fail to load once."""
    import tkinter as tk

    last: Exception | None = None
    for _attempt in range(5):
        try:
            root = tk.Tk()
        except tk.TclError as exc:
            last = exc
            time.sleep(0.05)
            continue
        root.tk.call("tk", "scaling", scaling)
        root.focus_force = lambda: None
        return root
    raise last


def make_app(tmp_path: Any, monkeypatch: pytest.MonkeyPatch, scaling: float) -> Any:
    from storyloom.native.app import NativeApplication

    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "local"))
    runtime = NativeRuntime(desktop_config(demo=True))
    config = runtime.config
    runtime.close()
    root = create_root(scaling)
    app = NativeApplication(config, root=root)
    root.geometry(WINDOW_GEOMETRY)
    root.update_idletasks()
    root.update()
    return app


def seed_characters(runtime: Any) -> list[dict[str, Any]]:
    return [runtime.characters.create(dict(data)) for data in CHARACTER_SEED]


def find_notebook(widget: Any) -> Any:
    from tkinter import ttk

    for child in widget.winfo_children():
        if isinstance(child, ttk.Notebook):
            return child
        found = find_notebook(child)
        if found is not None:
            return found
    return None


def within(widget: Any, ancestor: Any) -> bool:
    node: Any = widget
    while node is not None:
        if node is ancestor:
            return True
        node = getattr(node, "master", None)
    return False


def form_scrolls_of(page: Any) -> list[Any]:
    from storyloom.native.widgets import ScrollableFrame

    scrolls = getattr(page, "form_scrolls", None)
    assert scrolls is not None, (
        "CharactersPage must expose form_scrolls (list[ScrollableFrame]) with one scroll "
        "container per character-form tab; the attribute is missing."
    )
    scrolls = list(scrolls)
    assert scrolls, "CharactersPage.form_scrolls is empty; expected scroll containers for the form."
    for index, scroll in enumerate(scrolls):
        assert isinstance(scroll, ScrollableFrame), (
            f"form_scrolls[{index}] should be a ScrollableFrame, got {type(scroll).__name__}"
        )
        for attribute in ("canvas", "inner", "scrollbar"):
            assert hasattr(scroll, attribute), (
                f"ScrollableFrame is missing the {attribute!r} attribute"
            )
    return scrolls


def select_first_character(page: Any, root: Any) -> None:
    rows = page.tree.get_children()
    assert rows, "CharactersPage list is empty; expected the seeded demo characters to be listed."
    page.tree.selection_set(rows[0])
    page.select_character()
    root.update_idletasks()
    root.update()
    assert page.current is not None, "Selecting the first character did not load the profile form."
    assert page.name.get().strip() == page.current["name"], (
        "The selected character name was not loaded into the form."
    )


def activate_tab_scroll(notebook: Any, index: int, root: Any, scrolls: list[Any]) -> Any:
    notebook.select(index)
    root.update_idletasks()
    root.update()
    if index < len(scrolls) and scrolls[index].winfo_ismapped():
        return scrolls[index]
    mapped = [scroll for scroll in scrolls if scroll.winfo_ismapped()]
    if mapped:
        return mapped[0]
    return scrolls[index] if index < len(scrolls) else scrolls[0]


def assert_scroll_container(scroll: Any, root: Any, index: int, tab_text: str) -> None:
    label = f"character tab[{index}] {tab_text!r}"
    assert scroll.winfo_ismapped(), f"{label}: the scroll container itself is not mapped"
    for name in ("canvas", "inner", "scrollbar"):
        widget = getattr(scroll, name)
        assert widget.winfo_ismapped(), f"{label}: the scroll {name} is not mapped"
    canvas = scroll.canvas
    assert canvas.winfo_width() > 1 and canvas.winfo_height() > 1, (
        f"{label}: scroll canvas has no visible area "
        f"({canvas.winfo_width()}x{canvas.winfo_height()})"
    )
    assert scroll.inner.winfo_width() > 1, f"{label}: scroll inner frame has no width"
    scrollbar = scroll.scrollbar
    assert scrollbar.winfo_width() >= 8, (
        f"{label}: scrollbar is too thin to see or drag ({scrollbar.winfo_width()}px); "
        "the custom TScrollbar layout should keep it at least 8px wide at every DPI scaling."
    )
    assert scrollbar.winfo_height() >= 40, (
        f"{label}: scrollbar is too short to drag ({scrollbar.winfo_height()}px)"
    )
    root_left = root.winfo_rootx()
    root_top = root.winfo_rooty()
    root_right = root_left + root.winfo_width()
    root_bottom = root_top + root.winfo_height()
    bar_left = scrollbar.winfo_rootx()
    bar_top = scrollbar.winfo_rooty()
    bar_right = bar_left + scrollbar.winfo_width()
    bar_bottom = bar_top + scrollbar.winfo_height()
    assert root_left <= bar_left and bar_right <= root_right, (
        f"{label}: scrollbar is clipped horizontally by the window "
        f"(bar x={bar_left}..{bar_right}, window x={root_left}..{root_right})"
    )
    assert root_top <= bar_top and bar_bottom <= root_bottom, (
        f"{label}: scrollbar is clipped vertically by the window "
        f"(bar y={bar_top}..{bar_bottom}, window y={root_top}..{root_bottom})"
    )


def wheel_target_point(root: Any, scroll: Any) -> tuple[int, int] | None:
    """Find an on-screen point inside ``scroll`` that does not belong to a self-scrolling widget."""
    import tkinter as tk

    canvas = scroll.canvas
    root.update_idletasks()
    root.update()
    left = canvas.winfo_rootx()
    top = canvas.winfo_rooty()
    width = canvas.winfo_width()
    height = canvas.winfo_height()
    if width <= 1 or height <= 1:
        return None
    fractions_y = (0.08, 0.16, 0.24, 0.32, 0.4, 0.48, 0.56, 0.64, 0.72, 0.8, 0.88, 0.96)
    fractions_x = (0.12, 0.3, 0.5, 0.7, 0.88)
    for fraction_y in fractions_y:
        for fraction_x in fractions_x:
            px = left + int(width * fraction_x)
            py = top + int(height * fraction_y)
            target = root.winfo_containing(px, py)
            if target is None:
                continue
            try:
                widget_class = target.winfo_class()
            except tk.TclError:
                continue
            if widget_class in OWN_WHEEL_CLASSES or not within(target, scroll):
                continue
            return px, py
    scrollbar = scroll.scrollbar
    if scrollbar.winfo_ismapped():
        return (
            scrollbar.winfo_rootx() + scrollbar.winfo_width() // 2,
            scrollbar.winfo_rooty() + scrollbar.winfo_height() // 2,
        )
    return None


def generate_wheel(root: Any, point: tuple[int, int], delta: int) -> None:
    """Send a real Windows-style <MouseWheel> event at a window-relative point."""
    px, py = point
    root.event_generate(
        "<MouseWheel>",
        delta=delta,
        x=px - root.winfo_rootx(),
        y=py - root.winfo_rooty(),
        when="now",
    )
    root.update_idletasks()
    root.update()


def exercise_scroll(root: Any, scroll: Any, label: str) -> tuple[bool, str]:
    """Assert the scroll container really scrolls; return (overflows, height summary)."""
    canvas = scroll.canvas
    inner = scroll.inner
    root.update_idletasks()
    root.update()
    canvas_height = canvas.winfo_height()
    inner_height = inner.winfo_height()
    requested_height = inner.winfo_reqheight()
    summary = (
        f"inner={inner_height} req={requested_height} canvas={canvas_height} "
        f"scrollregion={canvas.cget('scrollregion')!r}"
    )
    if max(inner_height, requested_height) <= canvas_height:
        return False, summary

    # The window may be covered by other desktop windows; a covered Tk window makes
    # winfo_containing() return None, so raise the app before pointer-based wheel tests.
    root.lift()
    root.update_idletasks()
    root.update()

    canvas.yview_moveto(0.0)
    root.update_idletasks()
    root.update()
    top = canvas.yview()
    assert top[1] < 0.999, (
        f"{label}: form content is taller than the viewport ({summary}) but yview={top}; "
        "the scroll region or scrollbar wiring is broken."
    )
    assert top[0] <= 0.02, f"{label}: form did not start at the top after yview_moveto(0): {top}"

    canvas.yview_moveto(1.0)
    root.update_idletasks()
    root.update()
    bottom = canvas.yview()
    assert bottom[1] >= 0.999, (
        f"{label}: yview_moveto(1.0) did not reach the bottom ({summary}); yview={bottom}"
    )
    assert bottom[0] > top[0] + 0.005, (
        f"{label}: yview_moveto(1.0) did not move the view; top={top} bottom={bottom}"
    )

    def wheel(delta: int) -> bool:
        """Send a wheel event; prefer the pointer-routed path, fall back to the canvas."""
        before_wheel = canvas.yview()
        root.lift()
        root.update_idletasks()
        root.update()
        point = wheel_target_point(root, scroll)
        if point is not None:
            generate_wheel(root, point, delta)
        after_wheel = canvas.yview()
        if after_wheel != before_wheel:
            return True
        # The window may be covered (or the point over a self-scrolling Text): the
        # ScrollableFrame canvas has its own <MouseWheel> binding, so verify that path.
        canvas.event_generate("<MouseWheel>", delta=delta, x=4, y=4)
        root.update_idletasks()
        root.update()
        return canvas.yview() != before_wheel

    canvas.yview_moveto(0.0)
    root.update_idletasks()
    root.update()
    before = canvas.yview()
    assert wheel(-120), (
        f"{label}: <MouseWheel> delta=-120 did not scroll the form at all "
        f"(before={before}, after={canvas.yview()}; {summary})."
    )
    after = canvas.yview()
    assert after[0] > before[0] + 0.001, (
        f"{label}: <MouseWheel> delta=-120 left the form at the top "
        f"(before={before}, after={after}; {summary})."
    )

    # The widget under a fixed screen point changes after scrolling, so re-target the
    # upward wheel from the middle of the scroll range.
    canvas.yview_moveto(0.5)
    root.update_idletasks()
    root.update()
    before_up = canvas.yview()
    assert wheel(120), (
        f"{label}: <MouseWheel> delta=+120 did not scroll up "
        f"(before={before_up}, after={canvas.yview()}; {summary})."
    )
    restored = canvas.yview()
    assert restored[0] < before_up[0] - 0.001, (
        f"{label}: <MouseWheel> delta=+120 left the view unchanged "
        f"(before={before_up}, after={restored}; {summary})."
    )
    return True, summary


@pytest.mark.parametrize("scaling", SCALINGS, ids=["scaling-1.33", "scaling-2.0"])
def test_native_character_form_scrolls_at_minimum_window(tmp_path, monkeypatch, scaling):
    pytest.importorskip("tkinter")
    from storyloom.native.characters import CharactersPage
    from storyloom.native.widgets import get_text

    app = make_app(tmp_path, monkeypatch, scaling)
    try:
        root = app.root
        seed_characters(app.runtime)
        app.show_page("characters")
        root.update_idletasks()
        root.update()
        page = app.pages["characters"]
        assert isinstance(page, CharactersPage)

        select_first_character(page, root)
        assert get_text(page.fields["summary"]).strip() == page.current["summary"], (
            "The selected character summary was not loaded into the form."
        )

        scrolls = form_scrolls_of(page)
        notebook = find_notebook(page)
        assert notebook is not None, (
            "CharactersPage has no ttk.Notebook; the three character form tabs were not found."
        )
        tabs = notebook.tabs()
        assert len(tabs) == 3, f"Expected 3 character form tabs, found {len(tabs)}"

        scrollable_tabs: list[str] = []
        report: list[str] = []
        for index in range(len(tabs)):
            tab_text = str(notebook.tab(tabs[index], "text"))
            scroll = activate_tab_scroll(notebook, index, root, scrolls)
            assert_scroll_container(scroll, root, index, tab_text)
            overflow, summary = exercise_scroll(
                root, scroll, f"character tab[{index}] {tab_text!r} at scaling {scaling}"
            )
            report.append(f"tab[{index}] {tab_text!r}: {summary} scrollable={overflow}")
            if overflow:
                scrollable_tabs.append(tab_text)

        assert scrollable_tabs, (
            f"At 1080x700 (scaling {scaling}) none of the three character tabs overflows its "
            "viewport, so scrolling cannot be exercised. Tab measurements: " + "; ".join(report)
        )
    finally:
        app.close()
        gc.collect()


def test_native_character_form_fields_survive_scroll_wrapping(tmp_path, monkeypatch):
    pytest.importorskip("tkinter")

    app = make_app(tmp_path, monkeypatch, 1.33)
    try:
        root = app.root
        seed_characters(app.runtime)
        app.show_page("characters")
        root.update_idletasks()
        root.update()
        page = app.pages["characters"]
        select_first_character(page, root)

        for field in CHARACTER_FIELDS:
            assert field in page.fields, (
                f"Character form field {field!r} is missing after scrolling"
            )
            assert page.fields[field].winfo_exists(), (
                f"Character form field {field!r} was destroyed"
            )
        assert page.fields["notes"].winfo_ismapped(), (
            "The notes field exists but is not mapped in any character tab."
        )
        form_scrolls_of(page)

        character_id = int(page.current["id"])
        page.fields["notes"].insert("end", " extra note")
        page.save()
        root.update()
        stored = app.runtime.characters.get(character_id)
        assert stored is not None and "extra note" in stored["notes"], (
            "Saving through the scroll-wrapped character form did not persist the notes field."
        )
        assert app.current_page == "characters"
    finally:
        app.close()
        gc.collect()
