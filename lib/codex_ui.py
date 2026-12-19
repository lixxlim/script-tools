import curses
from datetime import date, timedelta
from functools import lru_cache
import os
import sys
import unicodedata

from codex_history import History, label, printable


PASTE_START = "\x1b[200~"
PASTE_END = "\x1b[201~"


def cell_width(char):
    if unicodedata.category(char) in ("Mn", "Me", "Cf"):
        return 0
    return 2 if unicodedata.east_asian_width(char) in ("W", "F") else 1


def fit(text, width, ellipsis=False):
    used = 0
    for index, char in enumerate(text):
        used += cell_width(char)
        if used > width:
            return fit(text[:index], width - 1) + "…" if ellipsis and width else text[:index]
    return text


def put(screen, row, col, text, style=0, ellipsis=False, *, right=None):
    height, width = screen.getmaxyx()
    boundary = width - 1 if right is None else min(width - 1, right)
    if row < height and col < boundary:
        screen.addstr(row, col, fit(text, boundary - col, ellipsis), style)


def get_styles():
    selected = curses.A_REVERSE | curses.A_BOLD
    project = curses.A_NORMAL
    assistant = curses.A_BOLD
    if curses.has_colors() and not os.environ.get("NO_COLOR"):
        try:
            curses.use_default_colors()
            curses.init_pair(1, curses.COLOR_BLACK, curses.COLOR_CYAN)
            curses.init_pair(2, curses.COLOR_CYAN, -1)
            curses.init_pair(3, curses.COLOR_GREEN, -1)
            selected = curses.color_pair(1) | curses.A_BOLD
            project = curses.color_pair(2)
            assistant = curses.color_pair(3) | curses.A_BOLD
        except curses.error:
            pass
    return selected, project, assistant


def draw_presets(screen, presets, selected, style, width):
    # Keep the active preset visible even in narrow terminals.
    first = 0
    while sum(len(p[0]) + 3 for p in presets[first:selected]) + len(presets[selected][0]) + 2 >= width and first < selected:
        first += 1
    col = 0
    for index in range(first, len(presets)):
        name = f"[{presets[index][0]}]"
        put(screen, 0, col, name, style if index == selected else curses.A_DIM)
        col += len(name) + 1


def prompt_lines(prompt, cursor, width):
    lines = [""]
    col = 0
    position = (0, 0)
    for index, char in enumerate(prompt):
        size = 4 - col % 4 if char == "\t" else cell_width(char)
        if char != "\n" and col + size >= width and col:
            lines.append("")
            col = 0
            if char == "\t":
                size = 4
        if index == cursor:
            position = (len(lines) - 1, col)
        if char == "\n":
            lines.append("")
            col = 0
        else:
            lines[-1] += " " * size if char == "\t" else char
            col += size
    if cursor == len(prompt):
        position = (len(lines) - 1, col)
    return lines, position


def session_rows(sessions, today):
    previous = None
    rows = []
    positions = [0]
    for index, session in enumerate(sessions, 1):
        day = session.updated.date()
        if day != previous:
            heading = {today: "Today", today - timedelta(days=1): "Yesterday"}.get(day, day.isoformat())
            rows.append((None, heading))
            previous = day
        positions.append(len(rows))
        rows.append((index, session))
    return rows, positions


def draw_history(screen, rows, focus, selected, start, count, row, selected_style, project_style, width, show_all):
    start = min(start, focus, max(0, len(rows) - count))
    start = max(start, focus - count + 1) if count else 0
    project_width = min(22, width // 3) if show_all and width >= 24 else 0
    for offset, (index, value) in enumerate(rows[start:start + count]):
        y = row + offset
        if index is None:
            put(screen, y, 0, value, curses.A_DIM, right=width)
            continue
        active = index == selected
        style = selected_style if active else curses.A_NORMAL
        if active and width:
            screen.chgat(y, 0, width, style)
        put(screen, y, 0, "❯ " if active else "  ", style, right=width)
        title_col = 2
        if width >= 22:
            put(screen, y, 2, value.updated.strftime("%H:%M"), style if active else curses.A_DIM, right=width)
            title_col = 9
        if project_width:
            project = label(value.cwd.name) if value.cwd else ""
            put(screen, y, title_col, fit(project, project_width, True), style if active else project_style, right=width)
            title_col += project_width + 2
        put(screen, y, title_col, value.title, style, True, right=width)
    return start


@lru_cache(maxsize=64)
def preview_lines(messages, width, height):
    if height == 1:
        role, text = messages[-1]
        first_line = text.split("\n", 1)[0].expandtabs(4)
        return ((role, fit(f"{role}  {first_line}", width, True)),)

    messages = messages[-(height // 2):]
    blocks = []
    for role, text in messages:
        excerpt = text[:width * height]
        lines, _ = prompt_lines(excerpt, 0, width + 1)
        blocks.append((role, lines, len(excerpt) < len(text)))
    budgets = [1] * len(blocks)
    for _ in range(height - 2 * len(blocks)):
        candidates = [i for i, (_, lines, _) in enumerate(blocks) if budgets[i] < len(lines)]
        if not candidates:
            break
        index = min(candidates, key=lambda i: (budgets[i], -i))
        budgets[index] += 1

    output = []
    for (role, lines, truncated), budget in zip(blocks, budgets):
        output.append((role, role))
        if len(lines) > budget or truncated:
            lines = lines[:budget]
            lines[-1] = fit(lines[-1], width - 1) + "…"
        output.extend((None, line) for line in lines)
    return tuple(output)


def draw_session_preview(screen, row, divider, session, user_style, assistant_style):
    height, width = screen.getmaxyx()
    footer = height - 1
    col = divider + 2
    if col >= width - 1:
        return
    for y in range(row, height):
        put(screen, y, divider, "│", curses.A_DIM)
    put(screen, footer, col, "Preview", curses.A_DIM)
    if row >= footer:
        return
    if session is None:
        put(screen, row, col, "Start a new session", curses.A_DIM, True)
        return
    model, messages = session.preview
    put(screen, row, col, session.title, curses.A_BOLD, True)
    body = row + 1
    if footer - row >= 7:
        put(screen, row + 1, col, f"{model or 'Unknown model'}  ·  {session.updated:%Y-%m-%d %H:%M}", curses.A_DIM, True)
        put(screen, row + 2, col, label(str(session.cwd)) if session.cwd else "Unknown project", curses.A_DIM, True)
        body = row + 4
    row_count = footer - body
    if row_count <= 0:
        return
    if not messages:
        put(screen, body, col, "No recent messages", curses.A_DIM, True)
        return

    available = width - col - 1
    styles = {"You": user_style | curses.A_BOLD, "Codex": assistant_style}
    for y, (role, line) in enumerate(preview_lines(messages, available, row_count), body):
        put(screen, y, col, line, styles.get(role, 0))


def read_key(screen):
    key = screen.get_wch()
    if key != "\x1b":
        return key, ""
    # Curses decodes cursor keys. Read the remaining bytes of the paste marker.
    screen.timeout(80)
    try:
        for expected in PASTE_START[1:]:
            if screen.get_wch() != expected:
                return key, ""
    except curses.error:
        return key, ""
    finally:
        screen.timeout(-1)

    paste = []
    while True:
        char = screen.get_wch()
        if isinstance(char, str):
            paste.append(char)
            if char == "~" and "".join(paste[-len(PASTE_END):]) == PASTE_END:
                content = "".join(paste[:-len(PASTE_END)]).replace("\r\n", "\n").replace("\r", "\n")
                return PASTE_START, "".join(c for c in content if c in "\n\t" or printable(c))
        elif char == curses.KEY_RESIZE:
            continue


def read_prompt(screen, history, presets, default_preset):
    curses.nonl()
    selected_style, project_style, assistant_style = get_styles()
    preset = default_preset
    selected = start = cursor = 0
    prompt = []
    show_all = empty = False
    row_cache = {}
    while True:
        screen.erase()
        height, width = screen.getmaxyx()
        draw_presets(screen, presets, preset, selected_style, width)
        lines, (cursor_row, cursor_col) = prompt_lines(prompt, cursor, max(2, width - 7))
        prompt_height = min(len(lines), max(1, min(4, height - 8)))
        prompt_start = max(0, cursor_row - prompt_height + 1)
        for offset, line in enumerate(lines[prompt_start:prompt_start + prompt_height]):
            put(screen, 1 + offset, 0, "Codex> " if prompt_start + offset == 0 else "       ",
                curses.A_REVERSE if empty else 0)
            put(screen, 1 + offset, 7, line)
        pane_top = 1 + prompt_height
        footer = height - 1
        list_share = 40 if width < 80 else 35 if width <= 120 else 30
        divider = width * list_share // 100
        list_width = max(0, divider - 1)
        count = max(0, footer - pane_top - 1)
        sessions = history.get(show_all, max(count + 1, selected + 1))
        session = sessions[selected - 1] if selected else None
        scope = "All projects" if show_all else "Current project"
        more = "" if history.done else "+"
        status = f"{scope}  ·  {len(sessions)}{more}"
        if len(status) > list_width:
            status = f"{scope} · {len(sessions)}{more}"
        if len(status) > list_width:
            status = f"{'All' if show_all else 'Project'} · {len(sessions)}{more}"
        put(screen, footer, 0, status, curses.A_DIM, right=list_width)
        if pane_top < footer:
            if selected == 0 and list_width:
                screen.chgat(pane_top, 0, list_width, selected_style)
            put(screen, pane_top, 0, ("❯ " if selected == 0 else "  ") + "+new session",
                selected_style if selected == 0 else 0, right=list_width)
        row_key = (date.today(), len(sessions))
        cached = row_cache.get(show_all)
        if cached is None or cached[0] != row_key:
            cached = row_key, session_rows(sessions, row_key[0])
            row_cache[show_all] = cached
        rows, positions = cached[1]
        start = draw_history(screen, rows, positions[selected], selected, start, count, pane_top + 1,
                             selected_style, project_style, list_width, show_all)
        draw_session_preview(screen, min(pane_top, footer), divider, session, project_style, assistant_style)
        screen.move(min(height - 1, 1 + cursor_row - prompt_start), min(width - 1, 7 + cursor_col))
        screen.refresh()

        key, paste = read_key(screen)
        empty = False
        if key == curses.KEY_LEFT:
            preset = max(0, preset - 1)
        elif key == curses.KEY_RIGHT:
            preset = min(len(presets) - 1, preset + 1)
        elif key == curses.KEY_UP:
            selected = max(0, selected - 1)
        elif key == curses.KEY_DOWN and count:
            selected = min(len(sessions), selected + 1)
        elif key == "\x10":
            show_all = not show_all
            selected = start = 0
        elif key in ("\n", "\r", curses.KEY_ENTER):
            if "".join(prompt).strip():
                return presets[preset], session, "".join(prompt)
            empty = True
        elif key == "\x1b" or (key == "\x04" and not prompt):
            raise KeyboardInterrupt
        elif key in ("\b", "\x7f", curses.KEY_BACKSPACE):
            if cursor:
                cursor -= 1
                del prompt[cursor]
        elif key in ("\x04", curses.KEY_DC):
            del prompt[cursor:cursor + 1]
        elif key in ("\x01", curses.KEY_HOME):
            cursor = 0
        elif key in ("\x05", curses.KEY_END):
            cursor = len(prompt)
        elif key == "\x02":
            cursor = max(0, cursor - 1)
        elif key == "\x06":
            cursor = min(len(prompt), cursor + 1)
        elif key == PASTE_START or isinstance(key, str) and printable(key):
            inserted = paste if key == PASTE_START else key
            prompt[cursor:cursor] = inserted
            cursor += len(inserted)


def interactive_prompt(presets, default_preset):
    sys.stderr.write("\x1b[?2004h")
    sys.stderr.flush()
    try:
        return curses.wrapper(read_prompt, History(), presets, default_preset)
    finally:
        sys.stderr.write("\x1b[?2004l")
        sys.stderr.flush()
