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

conansnap_error() {
    printf 'conansnap: %s\n' "$*" >&2
}

conansnap_initialize_roots() {
    local identifier
    for identifier in "${!CONANSNAP_SNAPSHOT_PATHS[@]}"; do
        CONANSNAP_SNAPSHOT_ROOTS["$identifier"]=$CONANSNAP_ROOT/${CONANSNAP_SNAPSHOT_PATHS["$identifier"]}
    done
}

conansnap_materialize_text() {
    local rest=$1
    local result=
    local identifier needle prefix
    local best_needle best_replacement best_prefix
    local best_index index offset

    while [[ $rest == *"@@SNAPSHOT_"* ]]; do
        best_index=-1
        best_needle=
        best_replacement=
        best_prefix=
        for identifier in "${!CONANSNAP_SNAPSHOT_ROOTS[@]}"; do
            needle="@@SNAPSHOT_ROOT:${identifier}@@"
            if [[ $rest == *"$needle"* ]]; then
                prefix=${rest%%"$needle"*}
                index=${#prefix}
                if ((best_index < 0 || index < best_index)); then
                    best_index=$index
                    best_needle=$needle
                    best_replacement=${CONANSNAP_SNAPSHOT_ROOTS["$identifier"]}
                    best_prefix=$prefix
                fi
            fi
        done
        for identifier in "${!CONANSNAP_EXTERNAL_ROOTS[@]}"; do
            needle="@@SNAPSHOT_EXTERNAL_ROOT:${identifier}@@"
            if [[ $rest == *"$needle"* ]]; then
                prefix=${rest%%"$needle"*}
                index=${#prefix}
                if ((best_index < 0 || index < best_index)); then
                    best_index=$index
                    best_needle=$needle
                    best_replacement=${CONANSNAP_EXTERNAL_ROOTS["$identifier"]}
                    best_prefix=$prefix
                fi
            fi
        done
        if ((best_index < 0)); then
            conansnap_error "unknown snapshot placeholder in: $rest"
            return 1
        fi
        result+=$best_prefix$best_replacement
        offset=$((best_index + ${#best_needle}))
        rest=${rest:offset}
    done
    CONANSNAP_VALUE=$result$rest
}

conansnap_placeholder_at() {
    local text=$1
    local identifier needle
    CONANSNAP_PLACEHOLDER=
    CONANSNAP_REPLACEMENT=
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
