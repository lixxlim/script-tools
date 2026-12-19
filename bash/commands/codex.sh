# Run Codex with a model and session picker
(
    script_path=${BASH_SOURCE[0]}
    [[ "$script_path" == */* ]] || script_path="./$script_path"
    codex_lib="${script_path%/*}/../../lib"
    if command -v python3 >/dev/null 2>&1; then
        python3 -B "$codex_lib/codex_prompt.py" "$@"
    else
        sh "$codex_lib/codex_fallback.sh" "$@"
    fi
)
