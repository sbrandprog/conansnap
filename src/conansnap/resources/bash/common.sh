if ((BASH_VERSINFO[0] < 4 || (BASH_VERSINFO[0] == 4 && BASH_VERSINFO[1] < 4))); then
    printf 'conansnap: Bash >= 4.4 is required\n' >&2
    exit 1
fi

set +e +f +u +x
set -o pipefail
unset GLOBIGNORE
shopt -s dotglob globstar nullglob
shopt -u nocaseglob failglob

PATH=$CONANSNAP_SYSTEM_PATH
export PATH

CONANSNAP_SCRIPT_PATH=${BASH_SOURCE[0]}
if ! CONANSNAP_ROOT=$(CDPATH= cd -P -- "$(dirname -- "$CONANSNAP_SCRIPT_PATH")" && pwd -P); then
    printf 'conansnap: cannot determine snapshot root\n' >&2
    exit 1
fi

declare -A CONANSNAP_SNAPSHOT_PATHS=()
declare -A CONANSNAP_SNAPSHOT_ROOTS=()
declare -A CONANSNAP_EXTERNAL_ROOTS=()
declare -A CONANSNAP_PREPARED_NODES=()
declare -a CONANSNAP_MATCHES=()
CONANSNAP_VALUE=
CONANSNAP_INTERNAL_ERROR=0
CONANSNAP_RESOLUTION_PATH=${CONANSNAP_SYSTEM_PATH:-}

conansnap_error() {
    printf 'conansnap: %s\n' "$*" >&2
}

conansnap_initialize_roots() {
    local identifier
    for identifier in "${!CONANSNAP_SNAPSHOT_PATHS[@]}"; do
        CONANSNAP_SNAPSHOT_ROOTS["$identifier"]=$CONANSNAP_ROOT/${CONANSNAP_SNAPSHOT_PATHS["$identifier"]}
    done
}

conansnap_resolve_external_executable() {
    local basename=$1
    if [[ -z $basename || $basename == *"/"* || $basename == "." || $basename == ".." ]]; then
        conansnap_error "invalid external executable name: $basename"
        return 1
    fi
    local search_path
    if [[ -v CONANSNAP_RESOLUTION_PATH ]]; then
        search_path=$CONANSNAP_RESOLUTION_PATH
    else
        search_path=$CONANSNAP_SYSTEM_PATH
    fi
    local saved_path=$PATH resolved status
    PATH=$search_path
    resolved=$(command -v -- "$basename" 2>/dev/null)
    status=$?
    PATH=$saved_path
    if [[ $status -ne 0 || -z $resolved ]]; then
        conansnap_error "external executable not found in PATH: $basename"
        return 1
    fi
    if [[ $resolved != */* ]]; then
        conansnap_error "external executable resolved to non-file command: $basename"
        return 1
    fi
    if [[ $resolved != /* ]]; then
        resolved=$PWD/$resolved
    fi
    if [[ ! -f $resolved || ! -x $resolved ]]; then
        conansnap_error "resolved external executable is not executable: $basename -> $resolved"
        return 1
    fi
    CONANSNAP_REPLACEMENT=$resolved
}

conansnap_materialize_text() {
    local text=$1
    if [[ $text != *"@@SNAPSHOT_"* ]]; then
        CONANSNAP_VALUE=$text
        return 0
    fi
    local result= rest index=0 length=${#text} prefix
    while ((index < length)); do
        rest=${text:index}
        if [[ $rest == "@@SNAPSHOT_"* ]]; then
            if ! conansnap_placeholder_at "$rest"; then
                conansnap_error "unknown snapshot placeholder in: $rest"
                return 1
            fi
            result+=$CONANSNAP_REPLACEMENT
            index=$((index + ${#CONANSNAP_PLACEHOLDER}))
            continue
        fi
        if [[ $rest == *"@@SNAPSHOT_"* ]]; then
            prefix=${rest%%"@@SNAPSHOT_"*}
            result+=$prefix
            index=$((index + ${#prefix}))
            continue
        fi
        result+=$rest
        break
    done
    CONANSNAP_VALUE=$result
}

conansnap_placeholder_at() {
    local text=$1
    local identifier needle rest basename placeholder
    CONANSNAP_PLACEHOLDER=
    CONANSNAP_REPLACEMENT=
    if [[ $text == "@@SNAPSHOT_EXTERNAL_EXECUTABLE:"* ]]; then
        rest=${text#@@SNAPSHOT_EXTERNAL_EXECUTABLE:}
        basename=${rest%%@@*}
        if [[ $rest == "$basename@@"* ]]; then
            if ! conansnap_resolve_external_executable "$basename"; then
                return 1
            fi
            CONANSNAP_PLACEHOLDER="@@SNAPSHOT_EXTERNAL_EXECUTABLE:${basename}@@"
            return 0
        fi
    fi
    for identifier in "${!CONANSNAP_SNAPSHOT_ROOTS[@]}"; do
        needle="@@SNAPSHOT_ROOT:${identifier}@@"
        if [[ $text == "$needle"* ]]; then
            CONANSNAP_PLACEHOLDER=$needle
            CONANSNAP_REPLACEMENT=${CONANSNAP_SNAPSHOT_ROOTS["$identifier"]}
            return 0
        fi
    done
    for identifier in "${!CONANSNAP_EXTERNAL_ROOTS[@]}"; do
        needle="@@SNAPSHOT_EXTERNAL_ROOT:${identifier}@@"
        if [[ $text == "$needle"* ]]; then
            CONANSNAP_PLACEHOLDER=$needle
            CONANSNAP_REPLACEMENT=${CONANSNAP_EXTERNAL_ROOTS["$identifier"]}
            return 0
        fi
    done
    return 1
}

conansnap_escape_single_quoted() {
    local rest=$1
    local result= prefix
    while [[ $rest == *"'"* ]]; do
        prefix=${rest%%"'"*}
        result+=$prefix
        result+="'\"'\"'"
        rest=${rest#*"'"}
    done
    CONANSNAP_ESCAPED=$result$rest
}

conansnap_escape_double_quoted() {
    local value=$1
    local result= character
    local index
    for ((index = 0; index < ${#value}; index++)); do
        character=${value:index:1}
        case $character in
            \\|\$|\`|\") result+=\\$character ;;
            *) result+=$character ;;
        esac
    done
    CONANSNAP_ESCAPED=$result
}

conansnap_materialize_shell_text() {
    local text=$1
    local result= mode=unquoted character rest
    local index=0
    while ((index < ${#text})); do
        rest=${text:index}
        if [[ $rest == "@@SNAPSHOT_"* ]]; then
            if ! conansnap_placeholder_at "$rest"; then
                conansnap_error "unknown snapshot placeholder in shell text: $rest"
                return 1
            fi
            case $mode in
                single)
                    conansnap_escape_single_quoted "$CONANSNAP_REPLACEMENT"
                    result+=$CONANSNAP_ESCAPED
                    ;;
                double)
                    conansnap_escape_double_quoted "$CONANSNAP_REPLACEMENT"
                    result+=$CONANSNAP_ESCAPED
                    ;;
                unquoted)
                    conansnap_escape_single_quoted "$CONANSNAP_REPLACEMENT"
                    result+="'$CONANSNAP_ESCAPED'"
                    ;;
            esac
            index=$((index + ${#CONANSNAP_PLACEHOLDER}))
            continue
        fi
        character=${text:index:1}
        result+=$character
        index=$((index + 1))
        case $mode in
            single)
                if [[ $character == "'" ]]; then
                    mode=unquoted
                fi
                ;;
            double)
                if [[ $character == '"' ]]; then
                    mode=unquoted
                elif [[ $character == \\ && $index -lt ${#text} ]]; then
                    result+=${text:index:1}
                    index=$((index + 1))
                fi
                ;;
            unquoted)
                case $character in
                    "'") mode=single ;;
                    '"') mode=double ;;
                    \\)
                        if ((index < ${#text})); then
                            result+=${text:index:1}
                            index=$((index + 1))
                        fi
                        ;;
                esac
                ;;
        esac
    done
    CONANSNAP_VALUE=$result
}

conansnap_escape_cmake() {
    local value=$1
    local mode=$2
    local result= character
    local index
    for ((index = 0; index < ${#value}; index++)); do
        character=${value:index:1}
        if [[ $character == $'\n' || $character == $'\r' ]]; then
            conansnap_error "cannot represent a newline in a relocated CMake path"
            return 1
        fi
        case $character in
            \\|\$|\"|\;) result+=\\$character ;;
            [[:space:]]|\#|\(|\))
                if [[ $mode == unquoted ]]; then
                    result+=\\$character
                else
                    result+=$character
                fi
                ;;
            *) result+=$character ;;
        esac
    done
    CONANSNAP_ESCAPED=$result
}

conansnap_materialize_cmake_text() {
    local text=$1
    local result= mode=unquoted character rest opener bracket_closer
    local bracket_equals=0
    local index=0
    while ((index < ${#text})); do
        rest=${text:index}
        if [[ $mode == bracket || $mode == bracket-comment ]]; then
            bracket_closer=']'
            for ((opener = 0; opener < bracket_equals; opener++)); do
                bracket_closer+='='
            done
            bracket_closer+=']'
            if [[ $rest == "$bracket_closer"* ]]; then
                result+=$bracket_closer
                index=$((index + ${#bracket_closer}))
                mode=unquoted
                continue
            fi
        fi
        if [[ $mode != comment && $mode != bracket-comment && $rest == "@@SNAPSHOT_"* ]]; then
            if ! conansnap_placeholder_at "$rest"; then
                conansnap_error "unknown snapshot placeholder in CMake text: $rest"
                return 1
            fi
            if [[ $mode == bracket ]]; then
                if [[ $CONANSNAP_REPLACEMENT == *"$bracket_closer"* ]]; then
                    conansnap_error "relocated path closes a CMake bracket argument"
                    return 1
                fi
                result+=$CONANSNAP_REPLACEMENT
            else
                if ! conansnap_escape_cmake "$CONANSNAP_REPLACEMENT" "$mode"; then
                    return 1
                fi
                result+=$CONANSNAP_ESCAPED
            fi
            index=$((index + ${#CONANSNAP_PLACEHOLDER}))
            continue
        fi
        if [[ $mode == unquoted && $rest =~ ^\#\[=*\[ ]]; then
            opener=${BASH_REMATCH[0]}
            result+=$opener
            index=$((index + ${#opener}))
            bracket_equals=$((${#opener} - 3))
            mode=bracket-comment
            continue
        fi
        if [[ $mode == unquoted && $rest =~ ^\[=*\[ ]]; then
            opener=${BASH_REMATCH[0]}
            result+=$opener
            index=$((index + ${#opener}))
            bracket_equals=$((${#opener} - 2))
            mode=bracket
            continue
        fi
        character=${text:index:1}
        result+=$character
        index=$((index + 1))
        case $mode in
            comment)
                if [[ $character == $'\n' ]]; then
                    mode=unquoted
                fi
                ;;
            double)
                if [[ $character == '"' ]]; then
                    mode=unquoted
                elif [[ $character == \\ && $index -lt ${#text} ]]; then
                    result+=${text:index:1}
                    index=$((index + 1))
                fi
                ;;
            unquoted)
                case $character in
                    \#) mode=comment ;;
                    '"') mode=double ;;
                    \\)
                        if ((index < ${#text})); then
                            result+=${text:index:1}
                            index=$((index + 1))
                        fi
                        ;;
                esac
                ;;
        esac
    done
    CONANSNAP_VALUE=$result
}

conansnap_escape_json_string() {
    local value=$1
    local result= character
    local index code
    for ((index = 0; index < ${#value}; index++)); do
        character=${value:index:1}
        case $character in
            \\|\") result+=\\$character ;;
            $'\n') result+='\n' ;;
            $'\r') result+='\r' ;;
            $'\t') result+='\t' ;;
            $'\b') result+='\b' ;;
            $'\f') result+='\f' ;;
            *)
                printf -v code '%d' "'$character"
                if ((code < 32)); then
                    conansnap_error "cannot represent a control character in a relocated JSON path"
                    return 1
                fi
                result+=$character
                ;;
        esac
    done
    CONANSNAP_ESCAPED=$result
}

conansnap_materialize_json_text() {
    local text=$1
    local result= character rest
    local in_string=0
    local index=0
    while ((index < ${#text})); do
        rest=${text:index}
        if [[ $rest == "@@SNAPSHOT_"* ]]; then
            if [[ $in_string != 1 ]]; then
                conansnap_error "snapshot placeholder outside a JSON string: $rest"
                return 1
            fi
            if ! conansnap_placeholder_at "$rest"; then
                conansnap_error "unknown snapshot placeholder in JSON text: $rest"
                return 1
            fi
            if ! conansnap_escape_json_string "$CONANSNAP_REPLACEMENT"; then
                return 1
            fi
            result+=$CONANSNAP_ESCAPED
            index=$((index + ${#CONANSNAP_PLACEHOLDER}))
            continue
        fi
        character=${text:index:1}
        result+=$character
        index=$((index + 1))
        if [[ $in_string == 1 && $character == \\ && $index -lt ${#text} ]]; then
            result+=${text:index:1}
            index=$((index + 1))
        elif [[ $character == '"' ]]; then
            if [[ $in_string == 1 ]]; then
                in_string=0
            else
                in_string=1
            fi
        fi
    done
    CONANSNAP_VALUE=$result
}
