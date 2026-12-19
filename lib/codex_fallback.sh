# Basic prompt entry for systems without Python.
if ! command -v codex >/dev/null 2>&1; then
    printf '%s\n' 'codex 명령을 찾지 못했습니다.' >&2
    exit 1
fi

read_prompt() {
    if [ -t 0 ]; then
        printf 'Codex> ' >&2
    fi
    IFS= read -r prompt_text || [ -n "$prompt_text" ]
}

if [ "$#" -gt 0 ]; then
    prompt_text="$*"
elif [ -t 0 ] && [ -t 2 ] && command -v gum >/dev/null 2>&1; then
    prompt_text=$(gum input --prompt 'Codex> ') || {
        gum_status=$?
        [ "$gum_status" -eq 130 ] && exit 130
        printf '%s\n' 'gum 입력이 실패하여 기본 입력 모드로 전환합니다.' >&2
        read_prompt || exit 1
    }
else
    read_prompt || exit 1
fi

case "$prompt_text" in
    *[![:space:]]*) ;;
    *) printf '%s\n' '입력 내용이 비어 있어 실행하지 않았습니다.' >&2; exit 1 ;;
esac

codex_diagnostics=$(mktemp) || exit 1
trap 'rm -f -- "$codex_diagnostics"' EXIT
trap 'exit 130' INT
trap 'exit 143' TERM
if [ -t 1 ] && [ "${TERM:-dumb}" != dumb ] && [ -z "${NO_COLOR:-}" ]; then
    printf '\033[90m%s\033[0m\n' "$prompt_text"
else
    printf '%s\n' "$prompt_text"
fi
printf '%s\n' '---'
codex exec --model gpt-6.2-sol -c 'model_reasoning_effort="medium"' -- "$prompt_text" 2>"$codex_diagnostics" || {
    codex_status=$?
    printf 'Codex 실행에 실패했습니다 (종료 코드: %s).\n' "$codex_status" >&2
    tail -n 5 "$codex_diagnostics" >&2
    exit "$codex_status"
}
