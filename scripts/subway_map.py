"""Draw a research project as a subway map: one branch per idea, like git branches.

Reads a subway.yaml (format: templates/subway.yaml and SKILL.md) and writes a PNG. Vertical, newest at the top
like `git log --graph`: the lines run on the left, one row of text per event on the right, so the picture keeps
its width however many experiments are added. Dropped ideas sit left of the main line (grey), everything else
right of it (short-lived and merged ideas nearest). Dashed = not done yet; dotted = parked. The compact map
collapses older closed history into summary rows (`collapse:`); --full draws everything.

Before drawing, the map's rules are checked (check_spec); any broken rule stops the script with a list of what to
fix. With a journal next to the spec (or --journal), every entry must have a station and every station label
that looks like an entry ID must have an entry.

The picture is shaped to fit a screen without scrolling: its width is the smallest at which width >= --aspect x
height (default 1.2), and row texts longer than that wrap onto another line. A page that shrinks the picture to
its own width then shows it whole, with the text as large as the number of rows allows. --width fixes the width
instead (0 = one line per row, as wide as the longest text).

Usage: python subway_map.py journal/subway.yaml journal/figures/subway.png [--full] [--light] [--aspect A]
       [--width PX] [--journal PATH]
Needs: pyyaml, pillow, and the DejaVu fonts (system package, or bundled with matplotlib).
Design: Kevin Smith (2026), with Claude.
"""

import argparse
import datetime
import math
import re
import sys
from pathlib import Path

import yaml
from PIL import Image, ImageDraw, ImageFont

PALETTES = {  # background, text, muted text, faint guides, dropped lines
    "dark": ((13, 17, 23), (230, 237, 243), (139, 148, 158), (48, 54, 61), (110, 118, 129)),
    "light": ((255, 255, 255), (31, 35, 40), (101, 109, 118), (216, 222, 228), (140, 149, 159)),
}
BG, FG, MUTED, FAINT, DEAD = PALETTES["dark"]
LANE, RH, TODAY_H, LW = 46, 48, 76, 8        # lane spacing, row height, height of the "today" row, line width
LINE_H = 37                                  # extra height per wrapped line of row text
TOP = 140                                    # height of the title block
ENTRY = re.compile(r"E\d+")                  # journal entry IDs: E1, E2, ...
KINDS_PAST = {"kept", "measure", "done", "merged", "highlight", "dead", "hold", "parked", "running"}
KINDS_FUTURE = {"planned", "goal"}
ENDS = {"open", "merged", "dead"}


def find_font(style: str) -> str:
    """Path of DejaVu Sans in a style ("", "Bold", "Oblique"): system font folders, then matplotlib's copy."""
    name = f"DejaVuSans{'-' + style if style else ''}.ttf"
    for d in ("/usr/share/fonts/dejavu", "/usr/share/fonts/truetype/dejavu", "/usr/share/fonts/TTF",
              "/Library/Fonts", str(Path.home() / "Library/Fonts"), "C:/Windows/Fonts"):
        if (Path(d) / name).exists():
            return str(Path(d) / name)
    try:
        import matplotlib
        p = Path(matplotlib.get_data_path()) / "fonts" / "ttf" / name
        if p.exists():
            return str(p)
    except ImportError:
        pass
    sys.exit(f"font {name} not found: install the DejaVu fonts or matplotlib")


def rgb(h):
    return tuple(int(h[i : i + 2], 16) for i in (1, 3, 5))


def curve(a, b, n=24):
    """Smooth S-curve from a to b (vertical tangents at both ends), as a list of points."""
    (x1, y1), (x2, y2) = a, b
    ym = (y1 + y2) / 2
    pts = []
    for i in range(n + 1):
        t = i / n
        x = (1 - t) ** 3 * x1 + 3 * (1 - t) ** 2 * t * x1 + 3 * (1 - t) * t ** 2 * x2 + t ** 3 * x2
        y = (1 - t) ** 3 * y1 + 3 * (1 - t) ** 2 * t * ym + 3 * (1 - t) * t ** 2 * ym + t ** 3 * y2
        pts.append((x, y))
    return pts


def draw_path(d, pts, col, style, width=LW):
    """Polyline in a style: solid, dashed (not done yet) or dotted (parked)."""
    if style == "solid":
        d.line(pts, fill=col, width=width, joint="curve")
        for p in (pts[0], pts[-1]):
            d.ellipse((p[0] - width / 2, p[1] - width / 2, p[0] + width / 2, p[1] + width / 2), fill=col)
        return
    dash, gap, w = (14, 10, width) if style == "dashed" else (4, 9, max(3, width // 2))
    on, left = True, dash
    for (x1, y1), (x2, y2) in zip(pts, pts[1:]):
        L = math.hypot(x2 - x1, y2 - y1)
        s = 0.0
        while s < L:
            step = min(left, L - s)
            if on:
                d.line([(x1 + (x2 - x1) * s / L, y1 + (y2 - y1) * s / L),
                        (x1 + (x2 - x1) * (s + step) / L, y1 + (y2 - y1) * (s + step) / L)], fill=col, width=w)
            s += step
            left -= step
            if left <= 1e-6:
                on = not on
                left = dash if on else gap


def wrap(text: str, font, max_w: float) -> list:
    """Greedy word wrap of text into lines no wider than max_w (a single long word keeps its own line)."""
    if max_w <= 0 or font.getlength(text) <= max_w:
        return [text]
    lines, cur = [], ""
    for word in text.split(" "):
        trial = f"{cur} {word}" if cur else word
        if cur and font.getlength(trial) > max_w:
            lines.append(cur.rstrip())
            cur = word
        else:
            cur = trial
    return [ln for ln in lines + [cur.rstrip()] if ln.strip()]


LEGEND_MARKERS = [("kept", "milestone or adopted change"), ("measure", "measurement"), ("done", "done"),
                  ("highlight", "key result"), ("dead", "dropped"), ("hold", "on hold / parked"),
                  ("running", "running"), ("planned", "planned"), ("fold", "collapsed history")]


def legend_height(W: int, font, names: list) -> int:
    """Height of the legend block at width W, by the same wrapping rule as its drawing in main()."""
    ly, lx = 10, 40
    for name in names:
        lx += 58 + font.getlength(name) + 36
        if lx > W - 300:
            lx, ly = 40, ly + 44
    ly += 46
    lx = 40
    for _, txt in LEGEND_MARKERS:
        lx += 60 + font.getlength(txt) + 26
        if lx > W - 260:
            lx, ly = 40, ly + 44
    return ly + 60


def marker(d, kind, x, y, col):
    if kind in ("kept", "goal"):
        r = 17 if kind == "goal" else 14
        d.ellipse((x - r, y - r, x + r, y + r), fill=FG if kind == "kept" else BG, outline=col, width=6)
    elif kind in ("done", "merged", "measure"):
        r = 9 if kind == "measure" else 11
        d.ellipse((x - r, y - r, x + r, y + r), fill=col, outline=BG, width=3)
    elif kind == "highlight":
        d.ellipse((x - 17, y - 17, x + 17, y + 17), fill=col, outline=FG, width=4)
    elif kind == "dead":
        d.ellipse((x - 15, y - 15, x + 15, y + 15), fill=BG)
        for s in (-1, 1):
            d.line([(x - 10, y - 10 * s), (x + 10, y + 10 * s)], fill=col, width=6)
    elif kind in ("parked", "hold"):
        d.ellipse((x - 15, y - 15, x + 15, y + 15), fill=BG, outline=col, width=4)
        for dx in (-5, 5):
            d.line([(x + dx, y - 7), (x + dx, y + 7)], fill=col, width=4)
    elif kind == "running":
        d.ellipse((x - 17, y - 17, x + 17, y + 17), fill=BG, outline=col, width=3)
        d.ellipse((x - 8, y - 8, x + 8, y + 8), fill=col)
    elif kind == "planned":
        d.ellipse((x - 11, y - 11, x + 11, y + 11), fill=BG, outline=col, width=4)
    elif kind == "fold":                                  # collapsed history
        d.rounded_rectangle((x - 16, y - 10, x + 16, y + 10), radius=6, fill=BG, outline=col, width=3)
        for dx in (-7, 0, 7):
            d.ellipse((x + dx - 2, y - 2, x + dx + 2, y + 2), fill=col)


def check_spec(spec: dict, journal: str | None) -> list:
    """The map's rules (SKILL.md, "Map rules") -> list of broken ones (empty: all fine)."""
    err = []
    themes = {t["key"] for t in spec.get("themes", [])}
    if "main" not in themes:
        err.append("themes: needs a theme with key 'main' (the main line)")
    br = {b["key"]: b for b in spec.get("branches", [])}
    S = spec.get("stations", [])
    lines = {"main", *br}
    for k, b in br.items():
        if b.get("end") == "goal":
            err.append(f"branch {k}: end 'goal' is not allowed. Only the main line reaches the goal; a branch "
                       "merges into it once a result shows the idea helps (end: merged), until then it stays open")
        elif b.get("end") not in ENDS:
            err.append(f"branch {k}: end must be one of {sorted(ENDS)}, not {b.get('end')!r}")
        if b.get("theme") not in themes:
            err.append(f"branch {k}: unknown theme {b.get('theme')!r}")
        if b.get("from", "main") not in lines:
            err.append(f"branch {k}: unknown parent {b.get('from')!r}")
    todays = [t for t, s in enumerate(S) if s.get("today")]
    if len(todays) != 1:
        err.append(f"stations: exactly one {{today: true}} row is needed, found {len(todays)}")
        return err
    jt = todays[0]
    kinds = {k: [] for k in lines}
    labels = {}
    for t, s in enumerate(S):
        if s.get("today"):
            continue
        what = f"station {s.get('label') or repr(s.get('text', ''))[:40]}"
        stops = [(s.get("line"), s.get("kind"))] + [(a.get("line"), a.get("kind")) for a in s.get("also", [])]
        for line, kind in stops:
            if line not in lines:
                err.append(f"{what}: unknown line {line!r}")
                continue
            if t < jt and kind not in KINDS_PAST:
                err.append(f"{what}: kind {kind!r} below the today row; allowed there: {sorted(KINDS_PAST)}")
            if t > jt and kind not in KINDS_FUTURE:
                err.append(f"{what}: kind {kind!r} above the today row; only planned ideas and the goal belong "
                           "there (a result or a running job goes below today)")
            if kind == "goal" and line != "main":
                err.append(f"{what}: the goal sits on the main line")
            kinds[line].append(kind)
        if "text" not in s:
            err.append(f"{what}: no text")
        lab = s.get("label")
        if lab:
            if lab in labels:
                err.append(f"label {lab} used twice")
            labels[lab] = t
        if s.get("kind") == "running" and not (lab and ENTRY.fullmatch(lab)):
            err.append(f"{what}: a running station needs its journal entry's ID as label (write the entry "
                       "at submission)")
    for k, b in br.items():
        ks = kinds[k]
        if not ks:
            err.append(f"branch {k}: no stations")
        if b.get("end") == "merged" and "merged" not in ks:
            err.append(f"branch {k}: end 'merged' needs a station of kind merged (the result that adopted it)")
        if b.get("end") == "dead" and "dead" not in ks:
            err.append(f"branch {k}: end 'dead' needs a station of kind dead (where it was dropped)")
        if b.get("end") == "open" and ("merged" in ks or "dead" in ks):
            err.append(f"branch {k}: has a merged or dead station, so its end must say so, not 'open'")
    for c in spec.get("collapse") or []:
        a, z = labels.get(c.get("from")), labels.get(c.get("to"))
        if a is None or z is None:
            err.append(f"collapse {c.get('from')}–{c.get('to')}: unknown label")
        elif not a <= z < jt or any(S[t].get("kind") == "running" for t in range(a, z + 1)):
            err.append(f"collapse {c['from']}–{c['to']}: only closed history below the today row can be collapsed")
    if journal and Path(journal).exists():
        entries = set(re.findall(r"^## (E\d+)\b", Path(journal).read_text(), flags=re.M))
        named = {lab for lab in labels if ENTRY.fullmatch(lab)}
        for e in sorted(entries - named, key=lambda e: int(e[1:])):
            err.append(f"journal entry {e} has no station")
        for e in sorted(named - entries, key=lambda e: int(e[1:])):
            err.append(f"station {e} has no journal entry")
    return err


def main():
    global BG, FG, MUTED, FAINT, DEAD
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("spec")
    ap.add_argument("out")
    ap.add_argument("--full", action="store_true", help="draw every station (no collapsed rows)")
    ap.add_argument("--light", action="store_true", help="light background (default: dark)")
    ap.add_argument("--aspect", type=float, default=1.2,
                    help="width / height the picture is fitted to (default 1.2: whole on a screen)")
    ap.add_argument("--width", type=int, default=None,
                    help="fixed picture width in pixels instead of --aspect; longer row texts wrap (0 = no wrapping)")
    ap.add_argument("--journal", help="journal to check against (default: journal.md next to the spec)")
    args = ap.parse_args()
    BG, FG, MUTED, FAINT, DEAD = PALETTES["light" if args.light else "dark"]
    spec = yaml.safe_load(open(args.spec))
    broken = check_spec(spec, args.journal or str(Path(args.spec).parent / "journal.md"))
    if broken:
        sys.exit("subway map not drawn; fix these first:\n  " + "\n  ".join(broken))
    theme = {t["key"]: dict(t, col=rgb(t["colour"])) for t in spec["themes"]}
    br = {b["key"]: dict(b, **{"from": b.get("from", "main")}) for b in spec["branches"]}
    S = spec["stations"]
    n = len(S)
    jt = next(t for t, s in enumerate(S) if s.get("today"))
    idx = {s["label"]: t for t, s in enumerate(S) if s.get("label")}
    today = str(spec.get("today") or datetime.date.today())

    # collapsed ranges (compact map only)
    hidden, summary_of = set(), {}
    if not args.full:
        for c in spec.get("collapse") or []:
            a, b = idx[c["from"]], idx[c["to"]]
            hidden |= set(range(a, b + 1))
            summary_of[b] = (a, c["text"])

    # stops per line: (t, kind); merges imply a main-line stop
    st = {"main": [], **{k: [] for k in br}}
    for t, s in enumerate(S):
        if s.get("today"):
            continue
        st[s["line"]].append((t, s["kind"]))
        for a in s.get("also", []):
            st[a["line"]].append((t, a["kind"]))
    for k, b in br.items():
        if b["end"] == "merged":
            st["main"].append((max(t for t, _ in st[k]), "kept"))
    for v in st.values():
        v.sort()
    drawn = [k for k in br if any(t not in hidden for t, _ in st[k])]   # branches with a visible stop

    # lanes: dead ends left of main (negative), the rest right (short-lived first, so nearest); rows reused
    span = {}
    for k in drawn:
        first, last = st[k][0][0], st[k][-1][0]
        alive = br[k]["end"] == "open" and first < jt
        span[k] = (first - 1, max(last, jt) if alive else last)
    lane = {"main": 0}
    for sign, keys in ((-1, [k for k in drawn if br[k]["end"] == "dead"]),
                       (1, [k for k in drawn if br[k]["end"] != "dead"])):
        busy = []
        short = lambda k: br[k]["end"] == "merged" or all(kk == "planned" for _, kk in st[k])
        for k in sorted(keys, key=lambda k: (not short(k), span[k])):
            a, e = span[k]
            # a lane is reused only after a gap of one row (so one line never seems to run into the next),
            # except by planned one-stop ideas, which are clearly separate hooks
            stub = all(kk == "planned" for _, kk in st[k])
            r = next((i for i, last in enumerate(busy) if last < a or (stub and last <= a)), None)
            if r is None:
                busy.append(e)
                r = len(busy) - 1
            else:
                busy[r] = e
            lane[k] = sign * (r + 1)
    colour = {"main": theme["main"]["col"], **{k: DEAD if br[k]["end"] == "dead" else theme[br[k]["theme"]]["col"]
                                               for k in br}}

    # fonts, picture width and wrapped row texts
    FONT, BOLD, ITALIC = find_font(""), find_font("Bold"), find_font("Oblique")
    f_row, f_label, f_small = ImageFont.truetype(FONT, 32), ImageFont.truetype(FONT, 27), ImageFont.truetype(FONT, 24)
    fb_row, fb_title, fi_sum = ImageFont.truetype(BOLD, 32), ImageFont.truetype(BOLD, 38), ImageFont.truetype(ITALIC, 29)
    n_left = -min(lane.values())
    n_right = max(lane.values())
    x_main = 70 + LANE * n_left
    X = lambda k: x_main + LANE * lane[k]
    x_text = x_main + LANE * n_right + 70
    headline = spec.get("headline", "")
    font_of = lambda s: fb_row if s["kind"] in ("highlight", "goal", "merged") else f_row
    text_w = max(font_of(s).getlength(s["text"]) + 116 for s in S if not s.get("today"))
    text_w = max(text_w, fb_row.getlength(headline) + 20,
                 max([fi_sum.getlength(c["text"]) for c in spec.get("collapse") or []] + [0]) + 20)
    w_one_line = int(x_text + text_w + 50)              # every row on one line
    legend_names = [th["name"] for th in theme.values()] + ["dropped"]

    def layout(W, wrap_rows=True):
        """Rows (newest at the top) with their y, the y of every station, and the picture height, at width W."""
        room = W - x_text - 50 if wrap_rows else 0
        rows, y, ypos = [], TOP, {}
        for t in range(n - 1, -1, -1):
            if t in hidden:
                if t in summary_of:
                    a, text = summary_of[t]
                    lines = wrap(text, fi_sum, room)
                    h = RH + LINE_H * (len(lines) - 1)
                    rows.append({"kind": "summary", "y": y + h / 2, "lines": lines})
                    for u in range(a, t + 1):
                        ypos[u] = y + h / 2
                    y += h
                continue
            if S[t].get("today"):
                lines = wrap(headline, fb_row, room) if headline else []
                extra = LINE_H * max(len(lines) - 1, 0)  # wrapped headline lines sit above the divider
                ypos[t] = y + extra + TODAY_H / 2
                rows.append({"kind": "today", "y": ypos[t], "t": t, "lines": lines})
                y += TODAY_H + extra
                continue
            lines = wrap(S[t]["text"], font_of(S[t]), room - 96 if room else 0)
            h = RH + LINE_H * (len(lines) - 1)
            ypos[t] = y + h / 2
            rows.append({"kind": "station", "y": y + h / 2, "t": t, "lines": lines})
            y += h
        return rows, ypos, int(y + 20 + legend_height(W, f_small, legend_names))

    if args.width is not None:                          # fixed width
        W = w_one_line if args.width == 0 else max(args.width, x_text + 700)
        rows, ypos, H = layout(W, wrap_rows=args.width != 0)
    else:                                               # smallest width with W >= aspect * H (bisection)
        lo, hi = x_text + 700, max(w_one_line, x_text + 701)
        if hi < args.aspect * layout(hi)[2]:
            W = int(args.aspect * layout(hi)[2])        # even one line per row is too tall: widen, no wrapping
        else:
            while hi - lo > 8:
                mid = (lo + hi) // 2
                lo, hi = (mid, hi) if mid < args.aspect * layout(mid)[2] else (lo, mid)
            W = hi
        rows, ypos, H = layout(W)
    c = Image.new("RGB", (W, H), BG)
    d = ImageDraw.Draw(c)
    Y = lambda t: ypos[t]
    ytoday = Y(jt)

    def vertical(k, t1, t2, idle=False):
        """Line k between stops t1 < t2 (t1 lower on the page): solid/dotted up to today, dashed after."""
        x, y1, y2 = X(k), Y(t1), Y(t2)
        done = "dotted" if idle else "solid"
        if t1 < jt < t2:
            draw_path(d, [(x, y1), (x, ytoday)], colour[k], done)
            draw_path(d, [(x, ytoday), (x, y2)], colour[k], "dashed")
        else:
            draw_path(d, [(x, y1), (x, y2)], colour[k], "dashed" if t2 > jt else done)

    # title
    d.text((40, 40), spec["title"], fill=FG, font=fb_title)
    d.text((40, 90), "newest at the top  ·  left of the main line: dropped (grey)  ·  dashed: not done yet  ·  "
                     "E-numbers: journal entries", fill=MUTED, font=f_small)

    # today divider
    draw_path(d, [(30, ytoday), (W - 30, ytoday)], MUTED, "dashed", width=2)

    # faint guides from each row's lines to its text
    for r in rows:
        if r["kind"] == "station":
            s = S[r["t"]]
            xs = [X(s["line"])] + [X(a["line"]) for a in s.get("also", []) if a["line"] in lane]
            if s["kind"] == "merged":
                xs.append(x_main)
            draw_path(d, [(max(xs) + 24, r["y"]), (x_text - 34, r["y"])], FAINT, "dotted", width=4)

    # main line
    items = st["main"]
    for (t1, _), (t2, _) in zip(items, items[1:]):
        vertical("main", t1, t2)
    # branches
    for k in drawn:
        b, items, col = br[k], st[k], colour[k]
        t0, k0 = items[0]
        draw_path(d, curve((X(b["from"]), Y(t0 - 1)), (X(k), Y(t0))), col, "dashed" if k0 == "planned" else "solid")
        parked = [t for t, kk in items if kk == "parked"]
        for (t1, _), (t2, _) in zip(items, items[1:]):
            vertical(k, t1, t2, idle=bool(parked) and t1 >= parked[0])
        tl = items[-1][0]
        if b["end"] == "merged":
            draw_path(d, [(X(k), Y(tl)), (x_main, Y(tl))], col, "solid" if tl < jt else "dashed")
        elif b["end"] == "open" and tl < jt:
            draw_path(d, [(X(k), Y(tl)), (X(k), ytoday)], col, "dotted" if parked else "solid")

    # markers
    for line, items in st.items():
        if line not in lane:
            continue
        for t, kind in items:
            if t not in hidden:
                marker(d, kind, X(line), Y(t), colour[line])
    # rows: text
    for r in rows:
        yy = r["y"]
        if r["kind"] == "summary":
            marker(d, "fold", x_main, yy, colour["main"])
            for i, ln in enumerate(r["lines"]):
                d.text((x_text, yy + LINE_H * (i - (len(r["lines"]) - 1) / 2)), ln, fill=MUTED, font=fi_sum, anchor="lm")
        elif r["kind"] == "today":
            for i, ln in enumerate(reversed(r["lines"])):  # bottom line just above the divider
                d.text((x_text, yy - 6 - LINE_H * i), ln, fill=FG, font=fb_row, anchor="ld", stroke_width=6,
                       stroke_fill=BG)
            d.text((x_text, yy + 8), f"today, {today}", fill=MUTED, font=f_small, anchor="lt")
        else:
            s = S[r["t"]]
            d.ellipse((x_text - 22, yy - 7, x_text - 8, yy + 7), fill=colour[s["line"]])  # which line this row is on
            if s.get("label"):
                d.text((x_text, yy), s["label"], fill=MUTED, font=f_label, anchor="lm")
            bold = s["kind"] in ("highlight", "goal", "merged")
            lines = r["lines"]
            for i, ln in enumerate(lines):
                d.text((x_text + 96, yy + LINE_H * (i - (len(lines) - 1) / 2)), ln,
                       fill=MUTED if s["kind"] == "planned" else FG, font=fb_row if bold else f_row, anchor="lm")

    # legend
    ly = H - legend_height(W, f_small, legend_names) + 10
    lx = 40
    for t in list(theme.values()) + [{"name": "dropped", "col": DEAD}]:
        d.line([(lx, ly + 14), (lx + 46, ly + 14)], fill=t["col"], width=LW)
        d.text((lx + 58, ly), t["name"], fill=FG, font=f_small)
        lx += 58 + f_small.getlength(t["name"]) + 36
        if lx > W - 300:
            lx, ly = 40, ly + 44
    ly += 46
    lx = 40
    grey = tuple((a + b) // 2 for a, b in zip(FG, MUTED))
    for kind, txt in LEGEND_MARKERS:
        marker(d, kind, lx + 16, ly + 14, grey)
        d.text((lx + 44, ly), txt, fill=MUTED, font=f_small)
        lx += 60 + f_small.getlength(txt) + 26
        if lx > W - 260:
            lx, ly = 40, ly + 44
    c = c.crop((0, 0, W, min(H, ly + 60)))
    c.save(args.out, optimize=True)
    print(args.out, c.size)


if __name__ == "__main__":
    main()
