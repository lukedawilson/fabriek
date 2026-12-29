#!/usr/bin/env python3
"""Build the repository badge that ships with the docs site.

The badge shows the latest release, stars, and forks in the style of the
docs header, for pages that cannot run the header's own script. It is an
SVG meant for an ``<img>`` element, which cannot load web fonts, so the
characters are drawn from IBM Plex Sans outlines and the icons from GitHub
Octicons. ``NOTICES`` holds their copyright notices, which are also written
into every published badge.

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

NOTICES = """\
Icons: GitHub Octicons, https://github.com/primer/octicons

MIT License

Copyright (c) 2025 GitHub Inc.

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.

Characters: outlines from IBM Plex Sans, https://github.com/IBM/plex

Copyright (c) 2017 IBM Corp. with Reserved Font Name "Plex"
Licensed under the SIL Open Font License, Version 1.1:
https://openfontlicense.org
"""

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

# Advance width and outline per character, in 1/1000 em, y axis up. Covers
# counts and every canonical PEP 440 version that can be published.
GLYPHS = {
    "!": (
        284,
        "M162 185 H122 L98 495 V698 H186 V495 ZM142 -12 Q111 -12 96 4 "
        "Q81 20 81 46 V59 Q81 85 96 101 Q111 117 142 117 Q174 117 188 "
        "101 Q203 85 203 59 V46 Q203 20 188 4 Q174 -12 142 -12 Z"
    ),
    "a": (
        534,
        "M505 0 H460 Q428 0 408 14 Q388 27 379 51 Q370 75 370 106 V113 "
        "L401 84 H366 Q350 37 310 12 Q271 -12 217 -12 Q135 -12 90 30 "
        "Q44 72 44 144 Q44 193 68 226 Q92 260 140 278 Q189 295 264 295 "
        "H366 V346 Q366 401 336 430 Q306 459 244 459 Q198 459 166 438 "
        "Q134 417 113 382 L65 427 Q86 468 132 498 Q178 528 248 528 Q341 "
        "528 394 482 Q446 436 446 354 V70 H505 ZM366 235 H260 Q192 235 "
        "160 215 Q128 195 128 157 V136 Q128 98 156 77 Q184 56 230 56 "
        "Q270 56 300 68 Q331 81 348 102 Q366 124 366 150 Z"
    ),
    "b": (
        580,
        "M85 0 V740 H165 V432 H169 Q189 481 228 504 Q267 528 320 528 "
        "Q385 528 432 495 Q479 462 504 402 Q530 341 530 258 Q530 176 "
        "504 115 Q479 54 432 21 Q385 -12 320 -12 Q267 -12 230 12 Q192 "
        "36 169 84 H165 V0 ZM298 60 Q366 60 405 102 Q444 145 444 214 "
        "V302 Q444 371 405 414 Q366 456 298 456 Q262 456 232 443 Q201 "
        "430 183 408 Q165 386 165 357 V165 Q165 132 183 108 Q201 85 232 "
        "72 Q262 60 298 60 Z"
    ),
    "c": (
        503,
        "M277 -12 Q168 -12 108 61 Q47 134 47 258 Q47 382 108 455 Q168 "
        "528 277 528 Q354 528 401 494 Q448 460 470 407 L403 373 Q389 "
        "413 356 435 Q324 457 277 457 Q206 457 170 414 Q133 370 133 302 "
        "V214 Q133 147 170 103 Q206 59 277 59 Q326 59 361 82 Q396 105 "
        "417 149 L475 110 Q450 55 400 22 Q351 -12 277 -12 Z"
    ),
    "d": (
        580,
        "M415 0 V84 H411 Q388 36 350 12 Q313 -12 260 -12 Q196 -12 148 "
        "21 Q101 54 76 115 Q50 176 50 258 Q50 341 76 402 Q101 462 148 "
        "495 Q196 528 260 528 Q313 528 352 504 Q391 481 411 432 H415 "
        "V740 H495 V0 ZM282 60 Q319 60 349 72 Q379 85 397 108 Q415 132 "
        "415 165 V357 Q415 386 397 408 Q379 430 349 443 Q319 456 282 "
        "456 Q215 456 176 414 Q136 371 136 302 V214 Q136 145 176 102 "
        "Q215 60 282 60 Z"
    ),
    "e": (
        549,
        "M279 -12 Q209 -12 157 22 Q105 55 76 116 Q47 176 47 258 Q47 340 "
        "76 400 Q105 461 157 494 Q209 528 279 528 Q348 528 398 496 Q448 "
        "463 475 406 Q502 349 502 276 V238 H131 V214 Q131 147 172 102 "
        "Q212 58 284 58 Q333 58 370 81 Q406 104 426 147 L483 106 Q458 "
        "54 405 21 Q352 -12 279 -12 ZM279 461 Q236 461 202 441 Q169 421 "
        "150 386 Q131 350 131 305 V298 H416 V309 Q416 355 399 389 Q382 "
        "423 351 442 Q320 461 279 461 Z"
    ),
    "o": (
        560,
        "M280 -12 Q211 -12 158 22 Q106 55 76 116 Q47 176 47 258 Q47 340 "
        "76 400 Q106 461 158 494 Q211 528 280 528 Q349 528 402 494 Q454 "
        "461 484 400 Q513 340 513 258 Q513 176 484 116 Q454 55 402 22 "
        "Q349 -12 280 -12 ZM280 59 Q345 59 386 99 Q427 139 427 221 V295 "
        "Q427 377 386 417 Q345 457 280 457 Q216 457 174 417 Q133 377 "
        "133 295 V221 Q133 139 174 99 Q216 59 280 59 Z"
    ),
    "p": (
        580,
        "M85 -200 V516 H165 V432 H169 Q189 481 228 504 Q267 528 320 528 "
        "Q385 528 432 495 Q479 462 504 402 Q530 341 530 258 Q530 176 "
        "504 115 Q479 54 432 21 Q385 -12 320 -12 Q267 -12 230 12 Q192 "
        "36 169 84 H165 V-200 ZM298 60 Q366 60 405 102 Q444 145 444 214 "
        "V302 Q444 371 405 414 Q366 456 298 456 Q262 456 232 443 Q201 "
        "430 183 408 Q165 386 165 357 V165 Q165 132 183 108 Q201 85 232 "
        "72 Q262 60 298 60 Z"
    ),
    "r": (
        367,
        "M165 0 H85 V516 H165 V421 H170 Q179 446 198 468 Q217 489 247 "
        "502 Q277 516 319 516 H350 V436 H303 Q260 436 229 424 Q198 413 "
        "182 394 Q165 375 165 350 Z"
    ),
    "s": (
        487,
        "M240 -12 Q169 -12 120 16 Q71 43 36 89 L93 135 Q123 98 160 77 "
        "Q197 56 246 56 Q297 56 326 78 Q354 100 354 140 Q354 170 334 "
        "192 Q315 214 264 221 L223 227 Q176 234 138 250 Q100 267 78 298 "
        "Q57 328 57 376 Q57 453 110 490 Q162 528 241 528 Q283 528 316 "
        "518 Q348 508 374 490 Q400 471 421 445 L368 397 Q351 421 318 "
        "440 Q285 460 235 460 Q186 460 160 438 Q134 417 134 380 Q134 "
        "343 160 326 Q185 308 233 300 L273 294 Q359 281 395 244 Q431 "
        "208 431 149 Q431 99 408 63 Q385 27 342 8 Q299 -12 240 -12 Z"
    ),
    "t": (
        351,
        "M299 0 H199 Q158 0 136 24 Q114 48 114 85 V446 H29 V516 H77 "
        "Q103 516 112 526 Q122 537 122 563 V659 H194 V516 H307 V446 "
        "H194 V70 H299 Z"
    ),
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
        f'aria-label="{name}" fill="{colour}">'
        f'<!--\n{NOTICES}-->{"".join(parts)}</svg>\n'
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
