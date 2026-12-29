#!/usr/bin/env python3
"""Build the repository badge that ships with the docs site.

The badge shows the latest release, stars, and forks in the style of the
docs header, for pages that cannot run the header's own script. It is an
SVG meant for an ``<img>`` element, which cannot load web fonts, so the
characters are drawn from IBM Plex Sans outlines (SIL OFL 1.1). The icons
are GitHub Octicons (MIT).

Reads ``GITHUB_REPOSITORY`` and ``GITHUB_TOKEN`` from the environment and
writes ``repo-badge-on-dark.svg`` and ``repo-badge-on-light.svg`` to
``--out``. A failed request fails the build, which keeps the previously
published badge in place.
"""

from __future__ import annotations

import argparse
import json
import os
import urllib.request
from pathlib import Path

API = "https://api.github.com"
COLOURS = {"on-dark": "#EEF1F3", "on-light": "#15191C"}

# Header metrics in pixels, at the docs' 20px root font size.
HEIGHT = 13.2
FONT_SIZE = 11
BASELINE = 10.725
ICON_SIZE = 12
ICON_GAP = 2
FACT_GAP = 8

TAG_ICON = (
    "M1 7.775V2.75C1 1.784 1.784 1 2.75 1h5.025c.464 0 .91.184 "
    "1.238.513l6.25 6.25a1.75 1.75 0 0 1 0 2.474l-5.026 5.026a1.75 1.75 "
    "0 0 1-2.474 0l-6.25-6.25A1.75 1.75 0 0 1 1 7.775m1.5 0c0 "
    ".066.026.13.073.177l6.25 6.25a.25.25 0 0 0 .354 "
    "0l5.025-5.025a.25.25 0 0 0 0-.354l-6.25-6.25a.25.25 0 0 "
    "0-.177-.073H2.75a.25.25 0 0 0-.25.25ZM6 5a1 1 0 1 1 0 2 1 1 0 0 1 "
    "0-2"
)
STAR_ICON = (
    "M8 .25a.75.75 0 0 1 .673.418l1.882 3.815 4.21.612a.75.75 0 0 1 "
    ".416 1.279l-3.046 2.97.719 4.192a.751.751 0 0 1-1.088.791L8 "
    "12.347l-3.766 1.98a.75.75 0 0 1-1.088-.79l.72-4.194L.818 "
    "6.374a.75.75 0 0 1 .416-1.28l4.21-.611L7.327.668A.75.75 0 0 1 8 "
    ".25m0 2.445L6.615 5.5a.75.75 0 0 1-.564.41l-3.097.45 2.24 "
    "2.184a.75.75 0 0 1 .216.664l-.528 3.084 2.769-1.456a.75.75 0 0 1 "
    ".698 0l2.77 1.456-.53-3.084a.75.75 0 0 1 "
    ".216-.664l2.24-2.183-3.096-.45a.75.75 0 0 1-.564-.41z"
)
FORK_ICON = (
    "M5 5.372v.878c0 .414.336.75.75.75h4.5a.75.75 0 0 0 "
    ".75-.75v-.878a2.25 2.25 0 1 1 1.5 0v.878a2.25 2.25 0 0 1-2.25 "
    "2.25h-1.5v2.128a2.251 2.251 0 1 1-1.5 0V8.5h-1.5A2.25 2.25 0 0 1 "
    "3.5 6.25v-.878a2.25 2.25 0 1 1 1.5 0M5 3.25a.75.75 0 1 0-1.5 0 "
    ".75.75 0 0 0 1.5 0m6.75.75a.75.75 0 1 0 0-1.5.75.75 0 0 0 0 1.5m-3 "
    "8.75a.75.75 0 1 0-1.5 0 .75.75 0 0 0 1.5 0"
)

# Advance width and outline per character, in 1/1000 em, y axis up.
GLYPHS = {
    "0": (
        600,
        "M300 -12 Q217 -12 164 31 Q110 74 85 154 Q60 235 60 349 Q60 463 "
        "85 544 Q110 625 164 668 Q217 710 300 710 Q384 710 437 668 Q490 "
        "625 515 544 Q540 463 540 349 Q540 235 515 154 Q490 74 437 31 "
        "Q384 -12 300 -12 ZM300 61 Q355 61 388 90 Q421 120 436 172 Q452 "
        "225 452 292 V406 Q452 474 436 526 Q421 578 388 608 Q355 637 "
        "300 637 Q246 637 212 608 Q179 578 164 526 Q148 474 148 406 "
        "V292 Q148 225 164 172 Q179 120 212 90 Q246 61 300 61 Z"
    ),
    "1": (
        600,
        "M547 0 H88 V74 H283 V636 H276 L100 472 L51 525 L236 698 H367 "
        "V74 H547 Z"
    ),
    "2": (
        600,
        "M533 74 V0 H75 V86 L303 296 Q352 341 385 392 Q418 443 418 493 "
        "V505 Q418 563 386 599 Q354 635 289 635 Q225 635 192 601 Q158 "
        "567 144 517 L69 546 Q83 587 110 624 Q136 662 181 686 Q226 710 "
        "293 710 Q361 710 409 684 Q457 658 482 612 Q507 567 507 507 "
        "Q507 453 488 408 Q468 363 434 323 Q399 283 354 243 L166 74 Z"
    ),
    "3": (
        600,
        "M185 402 H261 Q332 402 368 435 Q403 468 403 518 V525 Q403 580 "
        "368 608 Q334 635 278 635 Q224 635 190 612 Q156 588 134 548 L72 "
        "596 Q90 624 117 650 Q144 676 184 693 Q224 710 280 710 Q339 710 "
        "387 690 Q435 669 464 630 Q492 591 492 534 Q492 467 453 426 "
        "Q414 385 358 371 V367 Q396 360 430 338 Q463 317 484 280 Q505 "
        "244 505 191 Q505 131 476 86 Q446 40 392 14 Q339 -12 268 -12 "
        "Q208 -12 166 6 Q123 23 94 50 Q64 77 42 107 L105 155 Q132 114 "
        "168 88 Q203 63 267 63 Q341 63 379 97 Q417 131 417 192 V200 "
        "Q417 262 379 296 Q341 329 267 329 H185 Z"
    ),
    "4": (
        600,
        "M455 0 H375 V137 H38 V211 L330 698 H455 V207 H556 V137 H455 "
        "ZM370 633 117 207 H375 V633 Z"
    ),
    "5": (
        600,
        "M498 698 V624 H192 L172 358 H179 Q196 382 215 399 Q234 416 260 "
        "426 Q286 435 322 435 Q382 435 429 409 Q476 383 503 335 Q530 "
        "287 530 219 Q530 151 502 99 Q474 47 422 18 Q369 -12 295 -12 "
        "Q237 -12 196 6 Q155 23 126 50 Q98 77 77 107 L140 155 Q167 114 "
        "200 88 Q232 63 295 63 Q366 63 404 101 Q441 139 441 208 V218 "
        "Q441 287 404 325 Q366 363 295 363 Q247 363 220 346 Q192 328 "
        "170 304 L99 314 L124 698 Z"
    ),
    "6": (
        600,
        "M301 -12 Q229 -12 176 20 Q124 53 96 113 Q67 173 67 256 Q67 334 "
        "90 402 Q112 470 150 527 Q187 584 230 628 Q274 671 316 698 H424 "
        "Q350 644 296 592 Q243 539 208 478 Q173 417 154 336 L159 334 "
        "Q176 363 198 386 Q221 408 253 421 Q285 434 327 434 Q387 434 "
        "434 408 Q480 382 506 334 Q533 285 533 219 Q533 151 504 98 Q475 "
        "46 423 17 Q371 -12 301 -12 ZM300 61 Q346 61 378 78 Q411 95 428 "
        "128 Q446 161 446 208 V216 Q446 263 428 296 Q411 329 378 346 "
        "Q346 363 300 363 Q254 363 222 346 Q189 329 172 296 Q154 263 "
        "154 216 V208 Q154 161 172 128 Q189 95 222 78 Q254 61 300 61 Z"
    ),
    "7": (
        600,
        "M265 0 H175 L442 626 H144 V496 H69 V698 H527 V624 Z"
    ),
    "8": (
        600,
        "M300 -12 Q221 -12 167 14 Q113 41 86 87 Q58 133 58 190 Q58 261 "
        "97 304 Q136 346 199 363 V371 Q144 390 112 432 Q79 475 79 535 "
        "Q79 615 138 662 Q196 710 300 710 Q404 710 462 662 Q521 615 521 "
        "535 Q521 475 488 432 Q456 390 401 371 V363 Q464 346 503 304 "
        "Q542 261 542 190 Q542 133 514 87 Q487 41 434 14 Q380 -12 300 "
        "-12 ZM300 61 Q373 61 413 94 Q453 127 453 186 V207 Q453 266 413 "
        "299 Q373 332 300 332 Q227 332 187 299 Q147 266 147 207 V186 "
        "Q147 127 187 94 Q227 61 300 61 ZM300 402 Q365 402 400 430 Q434 "
        "459 434 512 V527 Q434 580 400 608 Q365 637 300 637 Q235 637 "
        "200 608 Q166 580 166 527 V512 Q166 459 200 430 Q235 402 300 "
        "402 Z"
    ),
    "9": (
        600,
        "M533 442 Q533 364 510 296 Q488 228 450 171 Q413 114 370 70 "
        "Q326 27 284 0 H176 Q251 55 304 107 Q357 159 392 220 Q427 281 "
        "446 362 L441 364 Q425 336 402 313 Q379 290 348 277 Q316 264 "
        "273 264 Q213 264 166 290 Q120 316 94 364 Q67 413 67 479 Q67 "
        "548 96 600 Q125 652 177 681 Q229 710 299 710 Q372 710 424 678 "
        "Q476 645 504 585 Q533 525 533 442 ZM300 335 Q346 335 378 352 "
        "Q411 369 428 402 Q446 435 446 482 V490 Q446 537 428 570 Q411 "
        "603 378 620 Q346 637 300 637 Q254 637 222 620 Q189 603 172 570 "
        "Q154 537 154 490 V482 Q154 435 172 402 Q189 369 222 352 Q254 "
        "335 300 335 Z"
    ),
    ".": (
        272,
        "M136 -12 Q105 -12 90 4 Q75 21 75 46 V59 Q75 85 90 101 Q105 117 "
        "136 117 Q168 117 182 101 Q197 85 197 59 V46 Q197 21 182 4 Q168 "
        "-12 136 -12 Z"
    ),
    "k": (
        527,
        "M85 0 V740 H165 V363 V271 H169 L248 359 L394 516 H491 L300 312 "
        "L510 0 H413 L242 263 L165 184 V0 Z"
    ),
    "v": (
        492,
        "M292 0 H199 L18 516 H98 L188 260 L244 84 H249 L305 260 L397 "
        "516 H474 Z"
    ),
}


def short_count(count: int) -> str:
    """Shorten counts the way the docs header does: 1234 becomes 1.2k."""
    if count < 1000:
        return str(count)
    thousands = f"{count / 1000:.1f}".removesuffix(".0")
    return f"{thousands}k"


def facts(repository: dict, release: dict) -> list[str]:
    """Return the release, star, and fork labels."""
    return [
        release["tag_name"],
        short_count(repository["stargazers_count"]),
        short_count(repository["forks_count"]),
    ]


def _plural(count: str, noun: str) -> str:
    return f"{count} {noun}" if count == "1" else f"{count} {noun}s"


def render(labels: list[str], colour: str) -> str:
    """Draw the badge for the given release, star, and fork labels."""
    scale = FONT_SIZE / 1000
    icon_scale = ICON_SIZE / 16
    icon_top = (HEIGHT - ICON_SIZE) / 2
    parts = []
    x = 0.0
    for icon, label in zip((TAG_ICON, STAR_ICON, FORK_ICON), labels, strict=True):
        parts.append(
            f'<path transform="translate({x:.2f} {icon_top:.2f}) '
            f'scale({icon_scale})" d="{icon}"/>'
        )
        x += ICON_SIZE + ICON_GAP
        for char in label:
            if char not in GLYPHS:
                raise ValueError(f"no badge outline for {char!r} in {label!r}")
            advance, outline = GLYPHS[char]
            parts.append(
                f'<path transform="translate({x:.2f} {BASELINE}) '
                f'scale({scale} -{scale})" d="{outline}"/>'
            )
            x += advance * scale
        x += FACT_GAP
    width = x - FACT_GAP
    release, stars, forks = labels
    name = (
        f"Latest release {release}, {_plural(stars, 'star')}, "
        f"{_plural(forks, 'fork')}"
    )
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{width:.2f}" '
        f'height="{HEIGHT}" viewBox="0 0 {width:.2f} {HEIGHT}" role="img" '
        f'aria-label="{name}" fill="{colour}">{"".join(parts)}</svg>\n'
    )


def write_badges(labels: list[str], out: Path) -> None:
    """Write one badge per colour scheme."""
    out.mkdir(parents=True, exist_ok=True)
    for scheme, colour in COLOURS.items():
        path = out / f"repo-badge-{scheme}.svg"
        path.write_text(render(labels, colour), encoding="utf-8")


def _fetch(path: str, token: str) -> dict:
    request = urllib.request.Request(
        f"{API}{path}",
        headers={
            "Accept": "application/vnd.github+json",
            "Authorization": f"Bearer {token}",
        },
    )
    with urllib.request.urlopen(request, timeout=30) as response:
        return json.load(response)


def _required(name: str) -> str:
    value = os.environ.get(name)
    if not value:
        raise SystemExit(f"{name} is not set")
    return value


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description="Build the repository badge")
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args(argv)

    repo = _required("GITHUB_REPOSITORY")
    token = _required("GITHUB_TOKEN")
    labels = facts(
        _fetch(f"/repos/{repo}", token),
        _fetch(f"/repos/{repo}/releases/latest", token),
    )
    write_badges(labels, args.out)
    print(f"repo badge: {' '.join(labels)}")


if __name__ == "__main__":
    main()
