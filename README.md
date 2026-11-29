# research-journal

A [Claude Code](https://claude.com/claude-code) skill for keeping a research project's journal and drawing the
project as a subway map.

![example map](example/subway.png)

- **One journal file** (`journal/journal.md`): a short summary at the top, numbered entries newest first (each
  answer first), and a log of the rules fixed before results and their outcomes. Old entries fold into toggles,
  so the page stays short.
- **One map** (`journal/subway.yaml` → PNG): every idea is a branch, like a git feature branch. It merges into the
  main line only when a result shows it helps, ends in a cross when dropped, and otherwise stays open. Planned work
  sits above the "today" line, dashed.
- **Two scripts** keep them honest:
  - `scripts/journal_check.py` finds gaps (entries mentioned but missing, a summary that disagrees with what is
    running, a stale contents list) and, with `--fix`, rebuilds the contents and folds old entries.
  - `scripts/subway_map.py` draws the map and refuses to draw one that breaks the rules (a branch merging
    without a result, planned work below today, an entry without a station).

The full conventions, the entry template and the checklists for launching an experiment and for recording its
results are in [SKILL.md](SKILL.md). A small invented project is in [example/](example/).

## Install

```bash
git clone <this repository> ~/.claude/skills/research-journal
pip install pyyaml pillow        # plus the DejaVu fonts, or matplotlib (which bundles them)
```

Claude Code then uses the skill when you ask it to start, update or tidy a project journal or its map. To start
a journal, copy `templates/journal.md` and `templates/subway.yaml` into your project's `journal/` folder. Project-
specific rules go in `journal/conventions.md`, which overrides the skill.

## Use without Claude

```bash
python scripts/journal_check.py journal/journal.md --fix
python scripts/subway_map.py journal/subway.yaml journal/figures/subway.png          # compact
python scripts/subway_map.py journal/subway.yaml journal/figures/subway_full.png --full
```

Maps are dark by default; `--light` gives a white background.
