conansnap_execute_command() {
    local cwd=$1
    local command=$2
    local shell_mode=$3
    local quiet=$4
    shift 4

    CONANSNAP_INTERNAL_ERROR=0
    if ! conansnap_materialize_text "$cwd"; then
        CONANSNAP_INTERNAL_ERROR=1
        return 125
    fi
    cwd=$CONANSNAP_VALUE
    if [[ $shell_mode == 1 ]]; then
        if ! conansnap_materialize_shell_text "$command"; then
            CONANSNAP_INTERNAL_ERROR=1
            return 125
        fi
    elif ! conansnap_materialize_text "$command"; then
        CONANSNAP_INTERNAL_ERROR=1
        return 125
    fi
    command=$CONANSNAP_VALUE

    local -A environment=()
    local name assignment value
    environment[PATH]=$CONANSNAP_SYSTEM_PATH
    for name in HOME SHELL TMPDIR LANG LC_ALL LC_CTYPE TZ; do
        if [[ -v $name ]]; then
            environment["$name"]=${!name}
        fi
    done
    for assignment in "$@"; do
        name=${assignment%%=*}
        value=${assignment#*=}
        if ! conansnap_materialize_text "$value"; then
            CONANSNAP_INTERNAL_ERROR=1
            return 125
        fi
        environment["$name"]=$CONANSNAP_VALUE
    done

    if ! CDPATH= cd -P -- "$cwd"; then
        conansnap_error "cannot enter operation working directory: $cwd"
        CDPATH= cd -P -- "$CONANSNAP_ROOT"
        CONANSNAP_INTERNAL_ERROR=1
        return 125
    fi
    environment[PWD]=$PWD
    local -a arguments=()
    for name in "${!environment[@]}"; do
        arguments+=("$name=${environment["$name"]}")
    done
    if [[ $shell_mode == 1 ]]; then
        if [[ $quiet == 1 ]]; then
            /usr/bin/env -i "${arguments[@]}" /bin/sh -c "$command" >/dev/null 2>&1
        else
            /usr/bin/env -i "${arguments[@]}" /bin/sh -c "$command"
        fi
    else
        if [[ $quiet == 1 ]]; then
            /usr/bin/env -i "${arguments[@]}" "$command" >/dev/null 2>&1
        else
            /usr/bin/env -i "${arguments[@]}" "$command"
        fi
    fi
    local actual_status=$?
    if ! CDPATH= cd -P -- "$CONANSNAP_ROOT"; then
        conansnap_error "cannot restore snapshot working directory: $CONANSNAP_ROOT"
        CONANSNAP_INTERNAL_ERROR=1
        return 125
    fi
    return "$actual_status"
}
