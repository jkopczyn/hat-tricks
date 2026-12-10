"""Screenshot the Next.js reference and the Flask app side by side.

Run both servers first (see docs in deploy/ and the plan's section 9), then:

    uv run --group visual python scripts/visual_check.py \
        --ref http://localhost:3100 --new http://localhost:5100

Both apps read the same preview query string outside production, so one URL
gives both of them the same state. The script writes a reference shot, a Flask
shot and a side-by-side pair for every state, page and width into ./visual/,
and fails when a page is wider than the viewport at any width.
"""

from __future__ import annotations

import argparse
import glob
import json
import sys
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import urlencode

from PIL import Image
from playwright.sync_api import Browser, Page, sync_playwright

ADMIN_TOKEN = "visual"
ADMIN_COOKIE = "hat-tricks-admin"  # the reference app's admin cookie
WIDTHS = (390, 1280)
VIEWPORT_HEIGHT = 900

# The schedule from the view tests: wizard, then crown and fuzzy, then
# tricorn, then saucer, each for an hour of 2020-01-01 Pacific.
RAW_SCHEDULE = json.dumps(
    [
        {
            "start": "2020-01-01T10:00:00-08:00",
            "end": "2020-01-01T11:00:00-08:00",
            "hats": ["wizard"],
        },
        {
            "start": "2020-01-01T11:00:00-08:00",
            "end": "2020-01-01T12:00:00-08:00",
            "hats": ["crown", "fuzzy"],
        },
        {
            "start": "2020-01-01T12:00:00-08:00",
            "end": "2020-01-01T13:00:00-08:00",
            "hats": ["tricorn"],
        },
        {
            "start": "2020-01-01T13:00:00-08:00",
            "end": "2020-01-01T14:00:00-08:00",
            "hats": ["saucer"],
        },
    ]
)

STEALS = json.dumps(
    [
        {"hatId": "wizard", "userId": "u1", "stolenAt": "2020-01-01T10:05:00-08:00"},
        {"hatId": "crown", "userId": "u2", "stolenAt": "2019-12-31T20:00:00-08:00"},
    ]
)

NAMES = json.dumps({"u1": "Ada", "u2": "Grace Hopper"})


@dataclass(frozen=True)
class State:
    name: str
    query: dict[str, str]


STATES = (
    State("on", {"schedule": RAW_SCHEDULE, "now": "2020-01-01T10:30:00-08:00"}),
    State("on-two-hats", {"schedule": RAW_SCHEDULE, "now": "2020-01-01T11:30:00-08:00"}),
    State("off", {"schedule": RAW_SCHEDULE, "now": "2020-01-01T09:30:00-08:00"}),
    State("done", {"schedule": RAW_SCHEDULE, "now": "2020-01-01T14:30:00-08:00"}),
    State("standing", {"schedule": "[]", "now": "2020-01-01T10:30:00-08:00"}),
)

# The big clock readout ticks from the browser clock, so it is covered up.
CLOCK_MASK = {"ref": "p.font-bebas", "new": "#hat-clock .clock"}


@dataclass
class Result:
    label: str
    width: int
    scroll_width: dict[str, int] = field(default_factory=dict)


def find_executable(given: str | None) -> str | None:
    """The chromium headless shell to run, or None for Playwright's own."""
    if given:
        return given
    pattern = str(
        Path.home()
        / ".cache/ms-playwright/chromium_headless_shell-*"
        / "chrome-headless-shell-linux64/chrome-headless-shell"
    )
    found = sorted(glob.glob(pattern), reverse=True)
    return found[0] if found else None


def steals_query(state: State) -> dict[str, str]:
    return {**state.query, "steals": STEALS, "names": NAMES}


# The Next.js dev server floats its own overlay button over the page.
HIDE_DEV_OVERLAY = "nextjs-portal { display: none !important; }"


def shoot(page: Page, url: str, path: Path, mask: str | None) -> int:
    page.goto(url, wait_until="networkidle")
    page.add_style_tag(content=HIDE_DEV_OVERLAY)
    page.wait_for_timeout(400)
    masks = [page.locator(mask)] if mask else []
    page.screenshot(path=str(path), full_page=True, mask=masks)
    return page.evaluate("document.documentElement.scrollWidth")


def pair(ref: Path, new: Path, out: Path) -> None:
    """The two shots next to each other, with a gap and a bottom pad."""
    left = Image.open(ref)
    right = Image.open(new)
    gap = 16
    size = (left.width + gap + right.width, max(left.height, right.height))
    canvas = Image.new("RGB", size, (24, 24, 24))
    canvas.paste(left, (0, 0))
    canvas.paste(right, (left.width + gap, 0))
    canvas.save(out)


def open_page(browser: Browser, width: int) -> Page:
    context = browser.new_context(
        viewport={"width": width, "height": VIEWPORT_HEIGHT},
        device_scale_factor=1,
    )
    return context.new_page()


def sign_in_ref(page: Page, base: str) -> None:
    page.context.add_cookies([{"name": ADMIN_COOKIE, "value": ADMIN_TOKEN, "url": base}])


def sign_in_new(page: Page, base: str) -> None:
    page.goto(f"{base}/admin/sign-in", wait_until="networkidle")
    page.fill("input[name=token]", ADMIN_TOKEN)
    page.click("button[type=submit]")
    page.wait_for_url(f"{base}/admin", wait_until="networkidle")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--ref", default="http://localhost:3100")
    parser.add_argument("--new", default="http://localhost:5100")
    parser.add_argument("--out", default="visual", type=Path)
    parser.add_argument(
        "--executable",
        default=None,
        help="chromium headless shell to run; the newest one in the Playwright cache by default",
    )
    args = parser.parse_args()

    args.out.mkdir(parents=True, exist_ok=True)
    bases = {"ref": args.ref.rstrip("/"), "new": args.new.rstrip("/")}
    results: list[Result] = []
    failures: list[str] = []

    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(executable_path=find_executable(args.executable))
        try:
            for width in WIDTHS:
                pages = {}
                for app, base in bases.items():
                    page = open_page(browser, width)
                    pages[app] = page
                    if app == "ref":
                        sign_in_ref(page, base)
                    else:
                        sign_in_new(page, base)

                both = ("ref", "new")
                # The report form is new, so the reference app has nothing
                # to compare it against.
                jobs: list[tuple[str, str, dict[str, str] | None, tuple[str, ...]]] = [
                    *((f"index-{state.name}", "/", steals_query(state), both) for state in STATES),
                    ("admin", "/admin", None, both),
                    ("admin-sign-in", "/admin/sign-in", None, both),
                    ("report", "/report", None, ("new",)),
                ]

                for label, path, query, apps in jobs:
                    result = Result(label=label, width=width)
                    shots: dict[str, Path] = {}
                    for app in apps:
                        url = bases[app] + path
                        if query:
                            url += "?" + urlencode(query)
                        out = args.out / f"{label}-{width}-{app}.png"
                        scroll = shoot(pages[app], url, out, CLOCK_MASK[app] if query else None)
                        result.scroll_width[app] = scroll
                        shots[app] = out
                        if scroll > width:
                            failures.append(
                                f"{app} {label} at {width}px: scrollWidth {scroll} > {width}"
                            )
                    if "ref" in shots and "new" in shots:
                        pair(shots["ref"], shots["new"], args.out / f"{label}-{width}-pair.png")
                    results.append(result)

                for page in pages.values():
                    page.context.close()
        finally:
            browser.close()

    for result in results:
        widths = " ".join(f"{app}={value}" for app, value in result.scroll_width.items())
        print(f"{result.label} @{result.width}: scrollWidth {widths}")

    if failures:
        print("\nhorizontal overflow:", file=sys.stderr)
        for failure in failures:
            print(f"  {failure}", file=sys.stderr)
        return 1
    print("\nno horizontal overflow")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
