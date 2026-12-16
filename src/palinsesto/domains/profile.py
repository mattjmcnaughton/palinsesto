"""The public profile: one static page from the owner's own records.

It shows only the sections the owner turned on: the latest sent session, albums
given five stars in the last eight weeks, and the most played genres and artists.
Nothing else in the records reaches it. Every text is escaped, the page carries
no script, and its one style block is allowed by hash, so `HEADERS` can forbid
everything else.
"""

import hashlib
import html
import math
import re
from base64 import b64encode
from calendar import day_name, month_abbr
from collections import Counter
from dataclasses import dataclass
from datetime import date, timedelta

from palinsesto.domains.candidates import genre_name
from palinsesto.domains.playlist_names import session_name

SECTIONS = ("session", "five_stars", "most_played")
# Lowercase letters, digits and inner hyphens, 2 to 30 characters.
HANDLE = re.compile(r"[a-z0-9][a-z0-9-]{0,28}[a-z0-9]")
FIVE_STAR_WEEKS = 8
WINDOWS = (("4 weeks", 28), ("12 weeks", 84), ("All time", None))
TOP = 5
# The genre palette from web/frontend/src/index.css, light then dark.
PALETTE = {
    "jazz": ("#d29200", "#f2c14e"),
    "rnb": ("#e0613b", "#f08a6b"),
    "electronic": ("#2a8bd0", "#7fc4e8"),
    "ambient": ("#2d9d69", "#9ad6b4"),
    "rock": ("#d4467d", "#e89ab5"),
    "folk": ("#a6873a", "#d9c79a"),
    "hiphop": ("#7a58e0", "#b9a3f0"),
    "reggae": ("#7a9e12", "#c9de6a"),
    "unsorted": ("#8b8f99", "#6f7580"),
}


@dataclass(frozen=True)
class Page:
    handle: str
    body: bytes
    # Covers the page shows but has no saved copy of yet: name to source URL.
    wanted: dict[str, str]


# A cover's saved copy: 24 hex characters from its source URL.
COVER = re.compile(r"[0-9a-f]{24}")


def cover_name(url: str) -> str:
    return hashlib.sha256(url.encode()).hexdigest()[:24]


def headers(style: bytes, body: bytes) -> dict[str, str]:
    """The response headers for a page: its ETag and a policy allowing only its
    own style block, so nothing else on it can run or load."""
    digest = b64encode(hashlib.sha256(style).digest()).decode()
    return {
        **HEADERS,
        "ETag": '"' + hashlib.sha256(body).hexdigest()[:32] + '"',
        "Content-Security-Policy": csp(digest),
    }


def settings_of(stored: dict | None) -> dict:
    """The stored setting with every key: off, no address, no section."""
    stored = stored or {}
    return {
        "on": bool(stored.get("on")),
        "handle": stored.get("handle", ""),
        "name": stored.get("name", ""),
        "sections": [s for s in SECTIONS if s in stored.get("sections", [])],
    }


def page(
    data: dict, stored: dict | None, today: date, covers: frozenset[str] = frozenset()
) -> Page | None:
    """The page for a Workspace's desk records, or None while it is off.

    `covers` names the saved cover copies; an album without one shows its genre."""
    profile = settings_of(stored)
    if not profile["on"] or not HANDLE.fullmatch(profile["handle"]):
        return None
    genres: dict[str, str] = {}
    wanted: dict[str, str] = {}

    def swatch(album: dict) -> str:
        """The album's saved cover, or its genre's colour until one is saved."""
        url = album.get("image_url") or ""
        if url.startswith("https://"):
            name = cover_name(url)
            if name in covers:
                return f'<img class="cover" src="/p/covers/{name}.jpg" alt="">'
            wanted[name] = url
        return f'<i class="dot tile {css(album["genre"])}"></i>'

    def css(genre: str) -> str:
        """A class per genre on the page, so no slug reaches the markup."""
        return genres.setdefault(genre, f"g{len(genres)}")

    parts = {
        "session": latest_session(data, css, swatch),
        "five_stars": five_stars(data, today, swatch),
        "most_played": most_played(data, today, css),
    }
    sections = "".join(parts[s] for s in profile["sections"])
    style = STYLE + "".join(
        f".{css}{{--c:{colour(genre)}}}" for genre, css in genres.items()
    )
    name = profile["name"] or profile["handle"]
    body = (
        '<!doctype html><html lang="en"><head><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width, initial-scale=1">'
        '<meta name="robots" content="noindex, nofollow">'
        f"<title>{esc(name)} · Palinsesto</title><style>{style}</style></head>"
        f'<body><main><header><div class="avatar">{esc(name[:1].upper())}</div>'
        f'<div><h1>{esc(name)}</h1><div class="sub">Palinsesto</div></div></header>'
        f"{sections}</main></body></html>"
    ).encode()
    return Page(profile["handle"], body, wanted)


def latest_session(data: dict, css, swatch) -> str:
    sent = [s for s in data["spin_sessions"] if s["sent"]]
    if not sent:
        return ""
    session = sent[-1]
    ids = session["sent"].get("album_ids") or [
        e["album_id"] for e in session["entries"]
    ]
    albums = [data["albums"][i] for i in ids if i in data["albums"]]
    if not albums:
        return ""
    day = date.fromisoformat(session["starts_on"])
    title = session_name(session, data.get("playlist_names") or {})
    seconds = sum(a["seconds"] for a in albums)
    count = f"{len(albums)} album{'' if len(albums) == 1 else 's'}"
    meta = f"{day_label(day)} · {count} · {length(seconds)}"
    rows = "".join(
        row(
            swatch(a),
            a["title"],
            f"{artists(data, a)} · {a['released'][:4]}",
        )
        for a in albums
    )
    return (
        '<section><h2>Latest session</h2><div class="session">'
        f"{clock(albums, seconds, css)}<div><h3>{esc(title)}</h3>"
        f'<div class="sub">{esc(meta)}</div></div></div><ol>{rows}</ol></section>'
    )


def clock(albums: list[dict], total: int, css) -> str:
    """The session's albums as arcs of one turn, coloured by genre."""
    radius, at, arcs = 30, 0.0, []
    circumference = 2 * math.pi * radius
    for a in albums:
        share = a["seconds"] / total * circumference if total else 0
        arcs.append(
            f'<circle class="arc {css(a["genre"])}" cx="38" cy="38" r="{radius}" '
            f'stroke-dasharray="{max(share - 1.5, 0.5):.2f} {circumference:.2f}" '
            f'stroke-dashoffset="{-at:.2f}" transform="rotate(-90 38 38)"/>'
        )
        at += share
    return (
        '<svg class="clock" width="76" height="76" viewBox="0 0 76 76" '
        'aria-hidden="true"><circle class="track" cx="38" cy="38" r="30"/>'
        f"{''.join(arcs)}</svg>"
    )


def played(data: dict):
    """Each played entry with its session's day: closed sessions, Missed aside."""
    for s in data["spin_sessions"]:
        if s["closed"]:
            day = date.fromisoformat(s["starts_on"])
            for e in s["entries"]:
                if not e["missed"] and e["album_id"] in data["albums"]:
                    yield day, e


def five_stars(data: dict, today: date, swatch) -> str:
    since = today - timedelta(weeks=FIVE_STAR_WEEKS)
    latest: dict[str, date] = {}
    for day, e in played(data):
        if e["stars"] == 5 and day >= since:
            latest[e["album_id"]] = day
    if not latest:
        return ""
    newest = sorted(latest.items(), key=lambda item: item[1], reverse=True)[:10]
    rows = "".join(
        row(
            swatch(data["albums"][i]),
            data["albums"][i]["title"],
            artists(data, data["albums"][i]),
            month_abbr[day.month],
        )
        for i, day in newest
    )
    return f"<section><h2>Five stars</h2><ul>{rows}</ul></section>"


def most_played(data: dict, today: date, css) -> str:
    plays = list(played(data))
    windows = []
    for label, days in WINDOWS:
        since = today - timedelta(days=days) if days else date.min
        albums = [data["albums"][e["album_id"]] for day, e in plays if day >= since]
        if albums:
            windows.append((label, albums))
    if not windows:
        return ""
    radios = "".join(
        f'<input type="radio" name="w" id="w{n}"{" checked" if n == 0 else ""}>'
        for n in range(len(windows))
    )
    tabs = "".join(
        f'<label for="w{n}">{label}</label>' for n, (label, _) in enumerate(windows)
    )
    panels = "".join(
        f'<div class="panel p{n}">{window(data, albums, css)}</div>'
        for n, (_, albums) in enumerate(windows)
    )
    return (
        f'<section><h2>Most played</h2>{radios}<div class="tabs">{tabs}</div>'
        f"{panels}</section>"
    )


def window(data: dict, albums: list[dict], css) -> str:
    genres = Counter(a["genre"] for a in albums if a["genre"] != "unsorted")
    by_artist = Counter(i for a in albums for i in a["artist_ids"])
    bar = legend = ""
    if genres:
        total, x, rects = sum(genres.values()), 0.0, []
        for genre, n in genres.most_common():
            rects.append(
                f'<rect class="{css(genre)}" x="{x:.2f}" width="{n / total * 100:.2f}" '
                'height="12"/>'
            )
            x += n / total * 100
        bar = (
            '<svg class="bar" viewBox="0 0 100 12" preserveAspectRatio="none" '
            f'aria-hidden="true">{"".join(rects)}</svg>'
        )
        legend = "".join(
            f"<span>{dot(css(g))}{esc(genre_name(g))}</span>"
            for g, _ in genres.most_common(TOP)
        )
        legend = f'<div class="legend">{legend}</div>'
    rows = "".join(
        f'<li><div class="t"><b>{esc(data["artists"][i]["name"])}</b></div>'
        f'<span class="n">{n} album{"" if n == 1 else "s"}</span></li>'
        for i, n in by_artist.most_common(TOP)
        if i in data["artists"]
    )
    return f"{bar}{legend}<ol>{rows}</ol>"


def dot(css: str) -> str:
    return f'<i class="dot {css}"></i>'


def row(lead: str, title: str, sub: str, side: str = "") -> str:
    end = f'<span class="n">{esc(side)}</span>' if side else ""
    return (
        f'<li>{lead}<div class="t"><b>{esc(title)}</b><span>{esc(sub)}</span></div>'
        f"{end}</li>"
    )


def artists(data: dict, album: dict) -> str:
    return ", ".join(
        data["artists"][i]["name"] for i in album["artist_ids"] if i in data["artists"]
    )


def day_label(day: date) -> str:
    return f"{day_name[day.weekday()][:3]} {day.day} {month_abbr[day.month]}"


def length(seconds: int) -> str:
    hours, minutes = divmod(round(seconds / 60), 60)
    return f"{hours} h {minutes} min" if hours else f"{minutes} min"


def colour(genre: str) -> str:
    """The palette pair, or the stable hue lib/desk.ts genreColor gives a new genre."""
    if genre in PALETTE:
        light, dark = PALETTE[genre]
        return f"light-dark({light},{dark})"
    hue = 0
    for ch in genre:
        hue = (hue * 31 + ord(ch)) % 360
    return f"light-dark(hsl({hue} 55% 45%),hsl({hue} 45% 70%))"


def esc(text: str) -> str:
    return html.escape(text, quote=True)


def csp(style_digest: str) -> str:
    return (
        f"default-src 'none'; style-src 'sha256-{style_digest}'; img-src 'self'; "
        "base-uri 'none'; "
        "form-action 'none'; frame-ancestors 'none'"
    )


HEADERS = {
    "Cache-Control": "public, max-age=300",
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "no-referrer",
    "X-Robots-Tag": "noindex, nofollow",
    "Cross-Origin-Resource-Policy": "same-origin",
}

STYLE = (
    ":root{color-scheme:light dark;--paper:light-dark(#f8f8f4,#111218);"
    "--surface:light-dark(#fff,#1b1c24);--well:light-dark(#efefe9,#22232c);"
    "--ink:light-dark(#161821,#ecebe4);--muted:light-dark(#62636c,#9c9da8);"
    "--rule:light-dark(#deded8,#2e2f3a);--accent:light-dark(#1c64a8,#7fc4e8)}"
    "*{box-sizing:border-box}"
    "body{margin:0;background:var(--paper);color:var(--ink);"
    "font:500 14px/1.4 system-ui,sans-serif;font-variant-numeric:tabular-nums}"
    "main{max-width:560px;margin:0 auto;padding:20px 16px 32px}"
    "header{display:flex;align-items:center;gap:12px;margin-bottom:18px}"
    ".avatar{width:40px;height:40px;border-radius:50%;background:var(--accent);"
    "color:var(--paper);display:grid;place-items:center;font-weight:700}"
    "h1{font-size:20px;margin:0}.sub{color:var(--muted);font-size:13px}"
    "section{background:var(--surface);border:1px solid var(--rule);"
    "border-radius:14px;padding:14px;margin-bottom:12px}"
    "h2{font-size:12px;text-transform:uppercase;letter-spacing:.06em;"
    "color:var(--muted);margin:0 0 10px}"
    ".session{display:flex;gap:14px;align-items:center}"
    ".session h3{margin:0;font-size:16px}"
    ".clock{flex:none}.clock circle{fill:none;stroke-width:10}"
    ".clock .track{stroke:var(--well)}.arc{stroke:var(--c)}"
    "ol,ul{list-style:none;margin:10px 0 0;padding:0}"
    "li{display:flex;gap:10px;align-items:center;padding:7px 0;"
    "border-top:1px solid var(--rule)}li:first-child{border-top:0}"
    ".cover{width:40px;height:40px;border-radius:6px;flex:none;object-fit:cover;"
    "background:var(--well)}"
    ".dot.tile{width:40px;height:40px;border-radius:6px}"
    ".dot{width:10px;height:10px;border-radius:3px;flex:none;background:var(--c)}"
    ".t{flex:1;min-width:0}.t b{display:block;font-weight:600;white-space:nowrap;"
    "overflow:hidden;text-overflow:ellipsis}.t span,.n{color:var(--muted);"
    "font-size:13px}.n{flex:none}"
    "input[name=w]{position:absolute;opacity:0;pointer-events:none}"
    ".tabs{display:flex;gap:6px;margin-bottom:10px}"
    ".tabs label{padding:3px 10px;border-radius:999px;border:1px solid var(--rule);"
    "font-size:12px;color:var(--muted);cursor:pointer}"
    ".panel{display:none}"
    + "".join(
        f"#w{n}:checked~.tabs label[for=w{n}]{{background:var(--ink);"
        "color:var(--paper);border-color:var(--ink)}"
        f"#w{n}:focus-visible~.tabs label[for=w{n}]{{outline:2px solid var(--accent);"
        "outline-offset:2px}"
        f"#w{n}:checked~.p{n}{{display:block}}"
        for n in range(len(WINDOWS))
    )
    + ".bar{display:block;width:100%;height:12px;border-radius:6px;margin:4px 0 8px}"
    ".bar rect{fill:var(--c)}"
    ".legend{display:flex;flex-wrap:wrap;gap:4px 12px;font-size:12px;"
    "color:var(--muted)}.legend span{display:flex;align-items:center;gap:4px}"
    ".legend .dot{width:8px;height:8px;border-radius:2px}"
)
