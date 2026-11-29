"""Check a research journal for gaps, and fix the parts that can be generated.

Conventions (SKILL.md): entries are `## E<n> Title`, newest first, each followed by an italic header line whose
last `·` field is the status (`running` while jobs run), then a paragraph starting `**Answer:**` once results
are in. A section `## At a glance` holds bullets `**Latest:**`, `**Running:**` and `**Next:**`.

Errors (exit code 1):
  - an entry ID mentioned anywhere (E7, "E2–E6") has no entry; entries out of order or duplicated
  - At a glance lacks Latest, Running or Next; Running does not name exactly the running entries
  - a decision-log row marked "running" names no running entry
  - with a subway.yaml: running stations and running entries differ
  - the generated contents are stale, or old entries are not folded (run with --fix)
Warnings: an entry without header line, a finished entry without an answer, Latest longer than 3 sentences.

--fix rewrites the journal in place:
  - the contents between <!-- contents:begin --> and <!-- contents:end --> (sections, then entries; older
    entries in a toggle)
  - every entry older than the newest --open (default 5): title, header line and answer stay visible, the rest
    goes into a <details> toggle. Idempotent.

Usage: python journal_check.py journal/journal.md [--subway journal/subway.yaml] [--open 5] [--fix]
Design: Kevin Smith (2026), with Claude.
"""

import argparse
import re
import sys
from pathlib import Path

ENTRY_HEAD = re.compile(r"^## (E(\d+))\b\s*(.*)$")
MENTION = re.compile(r"(?<![\w/])E(\d+)\b")
BEGIN, END = "<!-- contents:begin -->", "<!-- contents:end -->"
TOGGLE = "<details><summary>Details</summary>"
SKIP_SECTIONS = {"Contents", "Entries (newest first)", "Entries"}


def slug(text: str) -> str:
    """GitHub's heading anchor: lower case, punctuation dropped, spaces to hyphens."""
    return re.sub(r"[^\w\- ]", "", text.strip().lower()).replace(" ", "-")


def anchors(lines: list) -> dict:
    """Heading line index -> anchor, with GitHub's -1, -2 suffixes for repeated headings."""
    seen, out = {}, {}
    for i, ln in enumerate(lines):
        m = re.match(r"^#{1,6} (.+)$", ln)
        if m:
            s = slug(m.group(1))
            out[i] = s if s not in seen else f"{s}-{seen[s]}"
            seen[s] = seen.get(s, 0) + 1
    return out


def entries(lines: list) -> list:
    """[{id, n, title, start, end, header, status}] in file order; end = index of the next ## heading or EOF."""
    heads = [i for i, ln in enumerate(lines) if ln.startswith("## ")]
    out = []
    for j, i in enumerate(heads):
        m = ENTRY_HEAD.match(lines[i])
        if not m:
            continue
        end = heads[j + 1] if j + 1 < len(heads) else len(lines)
        k = next((k for k in range(i + 1, end) if lines[k].strip()), None)
        header = lines[k].strip() if k is not None and lines[k].strip().startswith("*") else None
        status = header.strip("*").split("·")[-1].strip(" *").lower() if header else ""
        out.append({"id": m.group(1), "n": int(m.group(2)), "title": m.group(3), "start": i, "end": end,
                    "header_at": k if header else None, "status": status})
    return out


def section(lines: list, name: str):
    """(start, end) line indices of `## name` (end exclusive), or None."""
    for i, ln in enumerate(lines):
        if ln.strip() == f"## {name}":
            end = next((k for k in range(i + 1, len(lines)) if lines[k].startswith("## ")), len(lines))
            return i, end
    return None


def bullet(lines: list, sec, key: str):
    """Text of the bullet `- **key:** ...` (with its continuation lines) in a section, or None."""
    if not sec:
        return None
    for i in range(*sec):
        if lines[i].startswith(f"- **{key}") :
            text = [lines[i]]
            for k in range(i + 1, sec[1]):
                if lines[k].startswith("- ") or not lines[k].strip():
                    break
                text.append(lines[k])
            return " ".join(t.strip() for t in text)
    return None


def contents(lines: list, ents: list, n_open: int) -> list:
    """Generated contents block (without markers)."""
    anc = anchors(lines)
    ent_lines = {e["start"] for e in ents}
    secs = [(i, ln[3:].strip()) for i, ln in enumerate(lines)
            if ln.startswith("## ") and i not in ent_lines and ln[3:].strip() not in SKIP_SECTIONS]
    out = ["- " + " · ".join(f"[{name}](#{anc[i]})" for i, name in secs)]
    link = lambda e: f"  - [{e['id']} {e['title']}](#{anc[e['start']]})"
    if ents:
        out.append("- Entries (newest first):")
        out += [link(e) for e in ents[:n_open]]
        if len(ents) > n_open:
            out += ["", f"  <details><summary>Older entries ({ents[-1]['id']}–{ents[n_open]['id']})</summary>", ""]
            out += [link(e) for e in ents[n_open:]]
            out += ["", "  </details>"]
    return out


def fold(lines: list, e: dict):
    """Lines of entry e with everything after its answer paragraph in a toggle; None if nothing to fold or
    already folded."""
    body = lines[e["start"]:e["end"]]
    k = (e["header_at"] - e["start"] + 1) if e["header_at"] is not None else 1
    while k < len(body) and not body[k].strip():          # blank lines before the answer
        k += 1
    while k < len(body) and body[k].strip():              # the answer paragraph (first paragraph)
        k += 1
    tail_end = len(body)
    while tail_end > k and (not body[tail_end - 1].strip() or body[tail_end - 1].strip() == "---"):
        tail_end -= 1                                     # keep trailing blank lines and separators outside
    rest = body[k:tail_end]
    first = next((ln.strip() for ln in rest if ln.strip()), None)
    if first is None or first == TOGGLE:
        return None
    while rest and not rest[0].strip():
        rest = rest[1:]
    return body[:k] + ["", TOGGLE, ""] + rest + ["", "</details>"] + body[tail_end:]


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("journal")
    ap.add_argument("--subway", help="subway.yaml (default: next to the journal, if present)")
    ap.add_argument("--open", type=int, default=5, help="newest entries kept unfolded (default 5)")
    ap.add_argument("--fix", action="store_true", help="regenerate contents and fold old entries, in place")
    args = ap.parse_args()
    path = Path(args.journal)
    lines = path.read_text().split("\n")
    errors, warnings = [], []

    if args.fix:
        ents = entries(lines)
        for e in sorted(ents[args.open:], key=lambda e: -e["start"]):   # bottom-up keeps indices valid
            new = fold(lines, e)
            if new is not None:
                lines[e["start"]:e["end"]] = new
        if BEGIN in lines and END in lines:
            for _ in range(2):                    # twice: anchors are counted on the rewritten text
                a, z = lines.index(BEGIN), lines.index(END)
                lines[a + 1:z] = contents(lines, entries(lines), args.open)
        path.write_text("\n".join(lines))
        print(f"fixed {path}")

    ents = entries(lines)
    ids = [e["n"] for e in ents]
    if ids != sorted(ids, reverse=True) or len(set(ids)) != len(ids):
        errors.append(f"entries must be unique and newest first; found order {', '.join('E%d' % n for n in ids)}")
    have = set(ids)
    text = "\n".join(lines)
    missing = sorted({int(n) for n in MENTION.findall(text)} - have)
    if missing:
        errors.append("mentioned but no entry: " + ", ".join(f"E{n}" for n in missing))
    running = {e["id"] for e in ents if e["status"] == "running"}
    for e in ents:
        if e["header_at"] is None:
            warnings.append(f"{e['id']}: no italic header line (*date · scope · configs · commit · jobs · status*)")
        elif e["status"] != "running":
            para = " ".join(lines[e["header_at"] + 1:e["end"]]).strip()
            if not para.startswith("**Answer"):
                warnings.append(f"{e['id']}: finished, but the paragraph after the header is not the **Answer:**")

    glance = section(lines, "At a glance")
    if not glance:
        errors.append("no '## At a glance' section")
    else:
        for key in ("Latest", "Running", "Next"):
            if bullet(lines, glance, key) is None:
                errors.append(f"At a glance: no '- **{key}:**' bullet")
        latest = bullet(lines, glance, "Latest")
        if latest:
            n_sent = len(re.findall(r"[.!?](?=\s|$)", latest.split(":**", 1)[-1]))
            if n_sent > 3:
                warnings.append(f"At a glance: Latest has {n_sent} sentences; keep it to 3 short ones")
        run_text = bullet(lines, glance, "Running") or ""
        named = {f"E{n}" for n in MENTION.findall(run_text)}
        if running - named:
            errors.append(f"At a glance: Running does not name the running entries {sorted(running - named)}")
        if named - running:
            errors.append(f"At a glance: Running names entries that are not running {sorted(named - running)}")
        if not running and "nothing" not in run_text.lower():
            errors.append("At a glance: no entry is running, so Running should say 'nothing'")

    log = section(lines, "Decision log")
    if log:
        for i in range(*log):
            ln = lines[i]
            if ln.startswith("|") and ln.rstrip().endswith("|"):
                cells = [c.strip() for c in ln.strip().strip("|").split("|")]
                if cells and cells[-1].lower() == "running":
                    ref = {f"E{n}" for n in MENTION.findall(ln)}
                    if not ref & running:
                        errors.append(f"decision log line {i + 1}: marked running but names no running entry")

    sub = Path(args.subway) if args.subway else path.parent / "subway.yaml"
    if sub.exists():
        import yaml
        spec = yaml.safe_load(sub.read_text())
        stations = {s.get("label") for s in spec.get("stations", []) if s.get("kind") == "running"}
        if stations != running:
            errors.append(f"running stations {sorted(map(str, stations))} differ from running entries {sorted(running)}")

    if BEGIN in lines and END in lines:
        a, z = lines.index(BEGIN), lines.index(END)
        if lines[a + 1:z] != contents(lines, ents, args.open):
            errors.append("contents are stale: run with --fix")
    else:
        warnings.append(f"no generated contents (add {BEGIN} and {END} under '## Contents')")
    unfolded = [e["id"] for e in ents[args.open:] if fold(lines, e) is not None]
    if unfolded:
        errors.append(f"old entries not folded into toggles: {', '.join(unfolded)} (run with --fix)")

    for w in warnings:
        print("WARNING:", w)
    for e in errors:
        print("ERROR:", e)
    if not errors:
        print(f"{path}: OK ({len(ents)} entries, running: {', '.join(sorted(running)) or 'nothing'})")
    sys.exit(1 if errors else 0)


if __name__ == "__main__":
    main()
