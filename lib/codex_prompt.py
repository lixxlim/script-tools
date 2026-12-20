import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile

from codex_history import label, printable


PRESETS = (
    ("Terra low", "gpt-6.1-terra", "low"),
    ("Terra medium", "gpt-6.1-terra", "medium"),
    ("Sol medium", "gpt-6.2-sol", "medium"),
    ("Sol high", "gpt-6.2-sol", "high"),
    ("Astra high", "gpt-6.3-astra", "high"),
    ("Astra extrahigh", "gpt-6.3-astra", "xhigh"),
)
DEFAULT_PRESET = 2


def fallback_prompt():
    if shutil.which("gum") and sys.stdin.isatty() and sys.stderr.isatty():
        width = shutil.get_terminal_size().columns
        result = subprocess.run(["gum", "input", "--prompt", "Codex> ", "--width", str(width)],
                                stdout=subprocess.PIPE, text=True)
        if result.returncode in (130, -2):
            raise KeyboardInterrupt
        if result.returncode == 0:
            return result.stdout.rstrip("\n")
        print("gum 입력이 실패하여 기본 입력 모드로 전환합니다.", file=sys.stderr)
    if sys.stdin.isatty():
        print("Codex> ", file=sys.stderr, end="", flush=True)
    return sys.stdin.readline().rstrip("\n")


def run_with_spinner(args, diagnostics):
    if not (sys.stdin.isatty() and sys.stdout.isatty() and sys.stderr.isatty()
            and os.environ.get("TERM") not in (None, "", "dumb")):
        return subprocess.run(args, stderr=diagnostics).returncode

    frames = "⠋⠙⠹⠸⠼⠴⠦⠧⠇⠏"
    try:
        frames.encode(sys.stderr.encoding or "ascii")
    except UnicodeEncodeError:
        frames = ".oOo"

    # Hold the answer until the spinner has been cleared from the terminal.
    with tempfile.TemporaryFile() as answer:
        with subprocess.Popen(args, stdout=answer, stderr=diagnostics) as process:
            frame = 0
            try:
                while True:
                    try:
                        code = process.wait(timeout=0.1)
                        break
                    except subprocess.TimeoutExpired:
                        title = f"{frames[frame % len(frames)]} Waiting for Codex"
                        width = shutil.get_terminal_size().columns
                        print(f"\r{title[:max(0, width - 1)]}", end="", file=sys.stderr, flush=True)
                        frame += 1
            except KeyboardInterrupt:
                process.kill()
                raise
            finally:
                if frame:
                    print("\r\x1b[K", end="", file=sys.stderr, flush=True)
        answer.seek(0)
        shutil.copyfileobj(answer, sys.stdout.buffer)
        sys.stdout.buffer.flush()
    return code


def run_codex(preset, session, prompt):
    _, model, effort = preset
    args = ["codex", "exec"]
    if session:
        args.append("resume")
    args.extend(["--model", model, "-c", f'model_reasoning_effort="{effort}"', "--"])
    if session:
        args.append(session.session_id)
    args.append(prompt)
    safe_prompt = "".join(c for c in prompt if c in "\n\t" or printable(c))
    if sys.stdout.isatty() and os.environ.get("TERM") not in (None, "", "dumb") and not os.environ.get("NO_COLOR"):
        safe_prompt = f"\x1b[90m{safe_prompt}\x1b[0m"
    print(safe_prompt, "---", sep="\n", flush=True)
    with tempfile.TemporaryFile() as diagnostics:
        returncode = run_with_spinner(args, diagnostics)
        if returncode:
            code = returncode if returncode > 0 else 128 - returncode
            print(f"Codex 실행에 실패했습니다 (종료 코드: {code}).", file=sys.stderr)
            diagnostics.seek(max(0, diagnostics.tell() - 16384))
            lines = [label(line) for line in diagnostics.read().decode(errors="replace").splitlines()]
            errors = [line for line in lines if re.search(r"\b(error|failed|fatal|unauthorized|denied)\b", line, re.I)]
            for line in (errors or [line for line in lines if line])[-5:]:
                print(line, file=sys.stderr)
            return code
    return 0


def main():
    if not shutil.which("codex"):
        print("codex 명령을 찾지 못했습니다.", file=sys.stderr)
        return 1
    try:
        preset, session = PRESETS[DEFAULT_PRESET], None
        if len(sys.argv) > 1:
            prompt = " ".join(sys.argv[1:])
        elif sys.stdin.isatty() and sys.stderr.isatty() and os.environ.get("TERM") not in (None, "", "dumb"):
            try:
                import codex_ui as picker
            except ImportError as error:
                if error.name not in ("curses", "_curses"):
                    raise
                fallback = Path(__file__).with_name("codex_fallback.sh")
                os.execvp("sh", ["sh", str(fallback)])
            # Curses uses stdout, so route its display to the terminal on stderr.
            saved_stdout = os.dup(1)
            try:
                os.dup2(2, 1)
                try:
                    preset, session, prompt = picker.interactive_prompt(PRESETS, DEFAULT_PRESET)
                except picker.curses.error:
                    print("모델과 세션 선택기를 열지 못했습니다. 기본 입력 모드로 전환합니다.", file=sys.stderr)
                    prompt = fallback_prompt()
            finally:
                os.dup2(saved_stdout, 1)
                os.close(saved_stdout)
        else:
            prompt = fallback_prompt()
        if not prompt.strip():
            print("입력 내용이 비어 있어 실행하지 않았습니다.", file=sys.stderr)
            return 1
        return run_codex(preset, session, prompt)
    except KeyboardInterrupt:
        return 130
    except (OSError, ValueError) as error:
        print(f"Codex: {label(str(error))}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
