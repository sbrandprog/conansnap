conansnap_reset() {
    if ! rm -rf -- "$CONANSNAP_ROOT/work" "$CONANSNAP_ROOT/out"; then
        conansnap_error "failed to clean working and output directories"
        return 1
    fi
    local identifier
    for identifier in "${!CONANSNAP_SNAPSHOT_ROOTS[@]}"; do
        if ! mkdir -p -- "${CONANSNAP_SNAPSHOT_ROOTS["$identifier"]}"; then
            conansnap_error "failed to create root: ${CONANSNAP_SNAPSHOT_ROOTS["$identifier"]}"
            return 1
        fi
    done
    if ! mkdir -p -- "$CONANSNAP_ROOT/out/install" "$CONANSNAP_ROOT/out/artifact"; then
        conansnap_error "failed to create output directories"
        return 1
    fi
}

conansnap_materialize_file() {
    local path=$1
    local text_format=$2
    local content=
    if IFS= read -r -d '' content <"$path"; then
        conansnap_error "generated text template contains a NUL byte: $path"
        return 1
    fi
    case $text_format in
        shell)
            if ! conansnap_materialize_shell_text "$content"; then
                return 1
            fi
            ;;
        cmake)
            if ! conansnap_materialize_cmake_text "$content"; then
                return 1
            fi
            ;;
        json)
            if ! conansnap_materialize_json_text "$content"; then
                return 1
            fi
            ;;
        plain)
            if ! conansnap_materialize_text "$content"; then
                return 1
            fi
            ;;
        *)
            conansnap_error "unsupported generated template format: $text_format"
            return 1
            ;;
    esac
    if [[ $CONANSNAP_VALUE == "$content" ]]; then
        return 0
    fi

    local restore_read_only=0
    local actual_status
    if [[ ! -w $path ]]; then
        if ! chmod u+w -- "$path"; then
            conansnap_error "cannot make generated template writable: $path"
            return 1
        fi
        restore_read_only=1
    fi
    printf '%s' "$CONANSNAP_VALUE" >"$path"
    actual_status=$?
    if [[ $restore_read_only == 1 ]]; then
        if ! chmod u-w -- "$path"; then
            conansnap_error "cannot restore generated template mode: $path"
            return 1
        fi
    fi
    if [[ $actual_status -ne 0 ]]; then
        conansnap_error "failed to materialize generated template: $path"
        return 1
    fi
}

conansnap_prepare_node() {
    local node_id=$1
    local source_root_id=$2
    local generators_root_id=$3
    shift 3
    if [[ -n ${CONANSNAP_PREPARED_NODES["$node_id"]+present} ]]; then
        return 0
    fi

    local frozen_source=$CONANSNAP_ROOT/sources/$node_id
    local source_root=${CONANSNAP_SNAPSHOT_ROOTS["$source_root_id"]}
    if [[ ! -d $frozen_source ]]; then
        conansnap_error "frozen source is missing for node $node_id: $frozen_source"
        return 1
    fi
    if ! mkdir -p -- "$source_root" || ! cp -pR -- "$frozen_source/." "$source_root/"; then
        conansnap_error "failed to copy frozen source for node $node_id"
        return 1
    fi

    if [[ -n $generators_root_id ]]; then
        local generated_source=$CONANSNAP_ROOT/generated/$node_id
        local generators_root=${CONANSNAP_SNAPSHOT_ROOTS["$generators_root_id"]}
        local relative_path destination text_format
        if [[ ! -d $generated_source ]]; then
            conansnap_error "generated templates are missing for node $node_id: $generated_source"
            return 1
        fi
        if ! mkdir -p -- "$generators_root" || ! cp -pR -- "$generated_source/." "$generators_root/"; then
            conansnap_error "failed to copy generated templates for node $node_id"
            return 1
        fi
        while (($#)); do
            if (($# < 2)); then
                conansnap_error "invalid generated template mapping for node $node_id"
                return 1
            fi
            text_format=$1
            relative_path=$2
            shift 2
            destination=$generators_root/$relative_path
            if [[ ! -f $destination || -L $destination ]]; then
                conansnap_error "generated text template is not a regular file: $destination"
                return 1
            fi
            if ! conansnap_materialize_file "$destination" "$text_format"; then
                return 1
            fi
        done
    fi
    CONANSNAP_PREPARED_NODES["$node_id"]=1
}

conansnap_run_command() {
    local operation_id=$1
    local expected_status=$2
    local shell_mode=$3
    local quiet=$4
    local cpack=$5
    local cwd=$7
    local command=$8
    shift 8

    conansnap_execute_command "$cwd" "$command" "$shell_mode" "$quiet" "$@"
    local actual_status=$?
    if [[ $CONANSNAP_INTERNAL_ERROR == 1 ]]; then
        return 1
    fi
    if [[ $cpack == 1 && $actual_status -ne 0 ]]; then
        conansnap_error "CPack operation $operation_id failed with status $actual_status"
        return 1
    fi
    if [[ $actual_status -ne $expected_status ]]; then
        conansnap_error "operation $operation_id returned $actual_status; expected $expected_status"
        return 1
    fi
    return 0
}
