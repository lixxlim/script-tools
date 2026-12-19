# 모델과 세션을 선택하여 Codex 실행
(
    script_path=${(%):-%x}
    codex_lib="${script_path:h}/../../lib"
    if command -v python3 >/dev/null 2>&1; then
        python3 -B "$codex_lib/codex_prompt.py" "$@"
    else
        sh "$codex_lib/codex_fallback.sh" "$@"
    fi
)
