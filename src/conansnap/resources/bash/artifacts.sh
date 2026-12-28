conansnap_collect_artifacts() {
    local -a raw_roots=()
    local -a patterns=()
    local reading_roots=1
    local argument
    while (($#)); do
        argument=$1
        shift
        if [[ $reading_roots == 1 && $argument == -- ]]; then
            reading_roots=0
        elif [[ $reading_roots == 1 ]]; then
            raw_roots+=("$argument")
        else
            patterns+=("$argument")
        fi
    done
    if ((${#patterns[@]} == 0)); then
        conansnap_error "artifact glob list is empty"
        return 1
    fi

    local IFS=
    local -A seen_files=()
    local -A basename_files=()
    local -a files=()
    local raw_root root pattern candidate candidate_dir candidate_base canonical_dir canonical
    for raw_root in "${raw_roots[@]}"; do
        if ! conansnap_materialize_text "$raw_root"; then
            return 1
        fi
        root=$CONANSNAP_VALUE
        if [[ ! -d $root ]]; then
            conansnap_error "artifact build root is not a directory: $root"
            return 1
        fi
        if ! root=$(CDPATH= cd -P -- "$root" && pwd -P); then
            conansnap_error "cannot canonicalize artifact build root: $raw_root"
            return 1
        fi
        for pattern in "${patterns[@]}"; do
            if [[ -z $pattern || $pattern == /* || "/$pattern/" == *"/../"* ]]; then
                conansnap_error "unsafe artifact glob: $pattern"
                return 1
            fi
            CONANSNAP_MATCHES=("$root"/$pattern)
            for candidate in "${CONANSNAP_MATCHES[@]}"; do
                if [[ ! -f $candidate || -L $candidate ]]; then
                    continue
                fi
                candidate_dir=${candidate%/*}
                candidate_base=${candidate##*/}
                if ! canonical_dir=$(CDPATH= cd -P -- "$candidate_dir" && pwd -P); then
                    conansnap_error "cannot canonicalize artifact directory: $candidate_dir"
                    return 1
                fi
                canonical=$canonical_dir/$candidate_base
                if [[ $canonical != "$root"/* ]]; then
                    continue
                fi
                if [[ -z ${seen_files["$canonical"]+present} ]]; then
                    seen_files["$canonical"]=1
                    files+=("$canonical")
                fi
            done
        done
    done

    if ((${#files[@]} == 0)); then
        conansnap_error "no CPack artifacts matched the configured globs"
        return 1
    fi

    local file basename previous
    for file in "${files[@]}"; do
        basename=${file##*/}
        previous=${basename_files["$basename"]-}
        if [[ -n $previous && $previous != "$file" ]]; then
            conansnap_error "artifact basename collision for $basename: $previous and $file"
            return 1
        fi
        basename_files["$basename"]=$file
    done

    local artifact_root=${CONANSNAP_SNAPSHOT_ROOTS[out-artifact]}
    local copied nonempty=0
    for file in "${files[@]}"; do
        basename=${file##*/}
        copied=$artifact_root/$basename
        if ! cp -p -- "$file" "$copied"; then
            conansnap_error "failed to copy artifact: $file"
            return 1
        fi
        if [[ -f $copied && -s $copied ]]; then
            nonempty=1
        fi
    done
    if [[ $nonempty != 1 ]]; then
        conansnap_error "CPack artifacts contain no non-empty regular file"
        return 1
    fi
    return 0
}
