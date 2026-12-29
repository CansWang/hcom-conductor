#!/usr/bin/env bash
# Standalone Linux installer. Keep the entry point last for curl | bash.
set -eu

fail() { printf 'ERROR: %s\n' "$*" >&2; errors=$((errors + 1)); }
warn() { printf 'WARNING: %s\n' "$*" >&2; }

detect_shell() {
    local parent=''
    if [[ -r /proc/$PPID/comm ]]; then
        IFS= read -r parent < "/proc/$PPID/comm" || :
    fi
    case $parent in
        bash|zsh|fish|sh|dash|ksh|tcsh|csh|nu|xonsh) printf '%s' "$parent" ;;
        *) printf '%s' "${SHELL:-unknown}" ;;
    esac
}

probe() {
    local tool=$1 flag=$2 advice=$3 version
    local -a limit=()
    if ! type -P "$tool" >/dev/null; then
        fail "$tool is missing. $advice"
        return
    fi
    if type -P timeout >/dev/null; then limit=(timeout 12); fi
    if ! version=$("${limit[@]}" "$tool" "$flag" </dev/null 2>&1) || [[ -z $version ]]; then
        fail "$tool $flag failed. $advice"
        return
    fi
    if [[ $tool == python3 ]] && ! "${limit[@]}" python3 -I -B -c 'import sys; sys.exit(sys.version_info < (3, 9))' </dev/null; then
        fail "Python 3.9 or later required. $advice"
        return
    fi
    printf 'OK  %s  %s\n' "$tool" "${version%%$'\n'*}"
}

check_source() {
    local dir=$1 origin
    if [[ ! -d $dir/.git || ! -x $dir/hcom-project || ! -f $dir/hco_panel.py || ! -f $dir/templates/PROTOCOL.md ||
          ! -f $dir/templates/PLAN.template.md || ! -f $dir/templates/README.md ]]; then
        fail "Expected a complete HCOM Conductor checkout at $dir. Existing files will be preserved."
        return
    fi
    origin=$(git -C "$dir" config --get remote.origin.url 2>/dev/null || :)
    case ${origin%.git} in
        https://github.com/CansWang/hcom-conductor|git@github.com:CansWang/hcom-conductor) ;;
        *) fail "Unrecognized checkout at $dir. Existing files will be preserved." ;;
    esac
}

plan_path() {
    local part
    local -a parts
    IFS=: read -r -a parts <<< "$PATH"
    for part in "${parts[@]}"; do
        if [[ ${part%/} == "$bin" || $part -ef $bin ]]; then
            printf 'OK  %s is on PATH\n' "$bin"
            return
        fi
    done
    # Also find prerequisites already installed in the user bin directory.
    export PATH="$bin:$PATH"
    path_missing=1
    activate="export PATH=\"\$HOME/.local/bin:\$PATH\""
    case $shell in
        bash) profile=$HOME/.bashrc ;;
        zsh) profile=${ZDOTDIR:-$HOME}/.zshrc ;;
        fish)
            profile=${XDG_CONFIG_HOME:-$HOME/.config}/fish/config.fish
            activate="set -gx PATH \"\$HOME/.local/bin\" \$PATH"
            ;;
        sh|dash) profile=$HOME/.profile ;;
        *) warn "Unknown shell '$shell'. Add $bin to PATH manually. No profile will be changed."
           activate='' ;;
    esac
    if [[ $edit_path == 0 ]]; then
        warn "PATH is missing $bin. Shell profile editing is disabled."
        profile=''
    fi
    if [[ -n $profile ]]; then
        if [[ $profile != /* || -L $profile || ( -e $profile && ( ! -f $profile || ! -w $profile ) ) ]]; then
            warn "Cannot safely edit $profile. Configure PATH manually."
            profile=''
        elif [[ -f $profile ]] && grep -Fqx '# HCOM Conductor user commands' "$profile"; then
            printf 'PATH entry already configured in %s\n' "$profile"
            profile=''
        else
            printf 'PATH missing %s. Will configure %s after checks pass.\n' "$bin" "$profile"
        fi
    fi
}

configure_path() {
    [[ -n $profile ]] || return 0
    mkdir -p -- "${profile%/*}"
    {
        printf '\n# HCOM Conductor user commands\n'
        if [[ $shell == fish ]]; then
            printf '%s\n' "if not contains -- \"\$HOME/.local/bin\" \$PATH" "    $activate" 'end'
        else
            printf '%s\n' "case \":\$PATH:\" in" "    *\":\$HOME/.local/bin:\"*) ;;" "    *) $activate ;;" 'esac'
        fi
    } >> "$profile"
    printf 'Configured %s. Reopen your terminal to pick up the change.\n' "$profile"
}

main() {
    local errors=0 check=0 edit_path=1 path_missing=0 profile='' activate='' shell
    local url=https://github.com/CansWang/hcom-conductor.git
    shell=$(detect_shell)
    while (( $# )); do
        case $1 in
            --check) check=1 ;;
            --no-modify-path) edit_path=0 ;;
            --shell) shift; shell=${1:?Specify bash, zsh, fish, sh or dash} ;;
            --help|-h) echo 'Usage: bash install.sh [--check] [--shell NAME] [--no-modify-path]'; return ;;
            *) echo "Unknown option: $1" >&2; return 2 ;;
        esac
        shift
    done
    shell=${shell##*/}
    if [[ ${HOME:-} != /* || ! -d $HOME ]]; then
        fail 'HOME must be an existing absolute directory.'
        return 1
    fi
    local bin=$HOME/.local/bin dest=$HOME/.hco link=$HOME/.local/bin/hco found resolved
    printf 'Shell: %s\n' "$shell"
    if [[ $OSTYPE != linux* ]]; then fail 'HCOM Conductor requires Linux.'; fi
    if [[ -d $bin ]]; then
        printf 'Found %s\n' "$bin"
    elif [[ -e $bin || -L $bin || ( -e $HOME/.local && ! -d $HOME/.local ) ]]; then
        fail "$bin is not a usable directory."
    else
        printf 'Will create %s after checks pass.\n' "$bin"
    fi
    plan_path
    probe python3 --version 'Install Python 3.9+ (on recent Debian/Ubuntu: sudo apt install python3).'
    probe git --version 'On Debian/Ubuntu run: sudo apt install git'
    probe tmux -V 'On Debian/Ubuntu run: sudo apt install tmux'
    probe hcom --version 'Run: uv tool install hcom'
    probe claude --version 'Run: curl -fsSL https://claude.ai/install.sh | bash'
    probe codex --version 'Run: npm install -g @openai/codex'
    for found in mkdir ln readlink grep; do
        type -P "$found" >/dev/null || fail "Missing $found. Install the system core utilities and grep."
    done
    found=$(type -P hco || :)
    if [[ -n $found && ! $found -ef $link ]]; then
        fail "Another hco is already on PATH at $found. Resolve the conflict first."
    fi
    if [[ -L $link ]]; then
        resolved=$(readlink -f -- "$link" || :)
        if [[ $resolved == */hcom-project && -x $resolved ]]; then
            dest=${resolved%/*}
        else
            fail "Existing link $link is unrelated or broken. Inspect it before retrying."
        fi
    elif [[ -e $link ]]; then
        fail "Refusing to replace $link."
    fi
    if [[ -e $dest || -L $dest ]]; then
        if type -P git >/dev/null; then check_source "$dest"; fi
    elif [[ ! -w $HOME ]]; then
        fail "Cannot create $dest."
    fi
    if [[ ! -L $link && -d $bin && ! -w $bin ]]; then fail "Cannot write to $bin."; fi
    if (( errors )); then
        printf 'Stopped before installation. Fix %d error(s) and retry.\n' "$errors" >&2
        return 1
    fi
    if (( check )); then
        echo 'Prerequisites passed. Check only, no installation performed.'
        return
    fi
    if [[ ! -d $dest ]]; then
        git clone -- "$url" "$dest" </dev/null
    fi
    mkdir -p -- "$bin"
    if [[ ! -L $link ]]; then ln -sT -- "$dest/hcom-project" "$link"; fi
    "$link" --help >/dev/null
    configure_path
    if (( path_missing )) && [[ -n $activate ]]; then
        printf 'To use hco in this terminal now, run: %s\n' "$activate"
    fi
    printf 'Ready: %s\nRun hco --help or start a feature from a Git checkout.\n' "$link"
}

main "$@"
