conansnap_file_next() {
    CONANSNAP_FILE_CURRENT=${CONANSNAP_FILE_ARGS[$CONANSNAP_FILE_INDEX]-}
    CONANSNAP_FILE_INDEX=$((CONANSNAP_FILE_INDEX + 1))
}

conansnap_file_read_string() {
    conansnap_file_next
    CONANSNAP_FILE_STRING=$CONANSNAP_FILE_CURRENT
}

conansnap_file_read_optional() {
    conansnap_file_next
    if [[ $CONANSNAP_FILE_CURRENT == 1 ]]; then
        conansnap_file_next
        CONANSNAP_FILE_HAS_OPTIONAL=1
        CONANSNAP_FILE_OPTIONAL=$CONANSNAP_FILE_CURRENT
    else
        CONANSNAP_FILE_HAS_OPTIONAL=0
        CONANSNAP_FILE_OPTIONAL=
    fi
}

conansnap_file_read_list() {
    conansnap_file_next
    local count=$CONANSNAP_FILE_CURRENT
    CONANSNAP_FILE_LIST=()
    local item
    for ((item = 0; item < count; item++)); do
        conansnap_file_next
        CONANSNAP_FILE_LIST+=("$CONANSNAP_FILE_CURRENT")
    done
}

conansnap_file_materialize_path() {
    if ! conansnap_materialize_text "$1"; then
        return 1
    fi
    CONANSNAP_FILE_PATH=$CONANSNAP_VALUE
}

conansnap_file_hex_to_escaped() {
    local hex=$1 result=
    while [[ -n $hex ]]; do
        result+="\\x${hex:0:2}"
        hex=${hex:2}
    done
    CONANSNAP_ESCAPED=$result
}

conansnap_file_umask_value() {
    local value
    value=$(umask)
    CONANSNAP_FILE_UMASK=$((8#$value))
}

conansnap_file_apply_mode() {
    local path=$1 mode=$2
    conansnap_file_umask_value
    local effective=$((mode & ~CONANSNAP_FILE_UMASK))
    local octal
    printf -v octal '%o' "$effective"
    if ! chmod "$octal" -- "$path"; then
        conansnap_error "failed to set mode on $path"
        return 1
    fi
}

conansnap_file_mkdir_parent() {
    local path=$1 parent
    if [[ $path == */* ]]; then
        parent=${path%/*}
        if [[ -z $parent ]]; then
            parent=/
        fi
        if ! mkdir -p -- "$parent"; then
            conansnap_error "failed to create parent directory: $parent"
            return 1
        fi
    fi
}

conansnap_file_write_text_content() {
    local path=$1 content=$2 content_hex=$3 append=$4
    if [[ -n $content_hex ]]; then
        conansnap_file_hex_to_escaped "$content_hex"
        if [[ $append == 1 ]]; then
            if ! { printf '%b' "$CONANSNAP_ESCAPED" >>"$path"; }; then
                conansnap_error "failed to write file: $path"
                return 1
            fi
        else
            if ! { printf '%b' "$CONANSNAP_ESCAPED" >"$path"; }; then
                conansnap_error "failed to write file: $path"
                return 1
            fi
        fi
        return 0
    fi
    if ! conansnap_materialize_text "$content"; then
        return 1
    fi
    if [[ $append == 1 ]]; then
        if ! { printf '%s' "$CONANSNAP_VALUE" >>"$path"; }; then
            conansnap_error "failed to write file: $path"
            return 1
        fi
    else
        if ! { printf '%s' "$CONANSNAP_VALUE" >"$path"; }; then
            conansnap_error "failed to write file: $path"
            return 1
        fi
    fi
}

conansnap_file_write_hex() {
    local path=$1 content_hex=$2 append=$3
    conansnap_file_hex_to_escaped "$content_hex"
    if [[ $append == 1 ]]; then
        if ! { printf '%b' "$CONANSNAP_ESCAPED" >>"$path"; }; then
            conansnap_error "failed to write file: $path"
            return 1
        fi
    else
        if ! { printf '%b' "$CONANSNAP_ESCAPED" >"$path"; }; then
            conansnap_error "failed to write file: $path"
            return 1
        fi
    fi
}

conansnap_file_pattern_match() {
    local value=$1 pattern=$2 ignore_case=$3
    if [[ $ignore_case == 1 ]]; then
        local lower_value=${value,,}
        local lower_pattern=${pattern,,}
        [[ $lower_value == $lower_pattern ]]
    else
        [[ $value == $pattern ]]
    fi
}

conansnap_file_is_excluded() {
    local value=$1 ignore_case=$2
    shift 2
    local pattern
    for pattern in "$@"; do
        if conansnap_file_pattern_match "$value" "$pattern" "$ignore_case"; then
            return 0
        fi
    done
    return 1
}

conansnap_file_conan_copy() {
    local pattern_count=$1
    shift
    local -a patterns=()
    local index
    for ((index = 0; index < pattern_count; index++)); do
        patterns+=("$1")
        shift
    done
    local src=$1 dst=$2 keep_path=$3 excludes_count=$4
    shift 4
    local -a excludes=()
    for ((index = 0; index < excludes_count; index++)); do
        excludes+=("$1")
        shift
    done
    local ignore_case=$1 overwrite_equal=$2
    if ! conansnap_file_materialize_path "$src"; then return 1; fi
    src=$CONANSNAP_FILE_PATH
    if ! conansnap_file_materialize_path "$dst"; then return 1; fi
    dst=$CONANSNAP_FILE_PATH
    if [[ ! -d $src ]]; then
        conansnap_error "copy source is not a directory: $src"
        return 1
    fi
    local src_clean=${src%/}
    if [[ -z $src_clean ]]; then src_clean=/; fi
    local dst_clean=${dst%/}
    if [[ -z $dst_clean ]]; then dst_clean=/; fi
    local -a find_args=("$src_clean" -mindepth 1)
    if [[ $dst_clean == "$src_clean"/* ]]; then
        find_args=("$src_clean" -path "$dst_clean" -prune -o -mindepth 1 -print0)
    else
        find_args+=(-print0)
    fi
    local entry relative name matched pattern dest parent
    while IFS= read -r -d '' entry; do
        if [[ $entry == "$dst_clean" || $entry == "$dst_clean"/* ]]; then
            continue
        fi
        relative=${entry#"$src_clean"/}
        if [[ -d $entry && ! -L $entry ]]; then
            continue
        fi
        local skip=0 ancestor=$relative
        while :; do
            if conansnap_file_is_excluded "$ancestor" "$ignore_case" "${excludes[@]}"; then
                skip=1
                break
            fi
            if [[ $ancestor != */* ]]; then
                break
            fi
            ancestor=${ancestor%/*}
        done
        if [[ $skip == 1 ]]; then
            continue
        fi
        matched=0
        for pattern in "${patterns[@]}"; do
            if conansnap_file_pattern_match "$relative" "$pattern" "$ignore_case"; then
                matched=1
                break
            fi
        done
        if [[ $matched != 1 ]]; then
            continue
        fi
        if [[ $keep_path == 1 ]]; then
            dest="$dst_clean/$relative"
        else
            name=${relative##*/}
            dest="$dst_clean/$name"
        fi
        if ! conansnap_file_mkdir_parent "$dest"; then
            return 1
        fi
        if [[ -L $entry ]]; then
            rm -f -- "$dest"
            if ! ln -s -- "$(readlink -- "$entry")" "$dest"; then
                conansnap_error "failed to copy symbolic link: $entry"
                return 1
            fi
        else
            if [[ $overwrite_equal == 0 && -f $dest ]] && cmp -s -- "$entry" "$dest"; then
                continue
            fi
            if ! cp -p -- "$entry" "$dest"; then
                conansnap_error "failed to copy file: $entry"
                return 1
            fi
        fi
    done < <(find "${find_args[@]}")
    return 0
}

conansnap_file_conan_save() {
    local path=$1 content=$2 content_hex=$3 append=$4
    if ! conansnap_file_materialize_path "$path"; then return 1; fi
    path=$CONANSNAP_FILE_PATH
    if ! conansnap_file_mkdir_parent "$path"; then return 1; fi
    conansnap_file_write_text_content "$path" "$content" "$content_hex" "$append"
}

conansnap_file_conan_rename() {
    local src=$1 dst=$2
    if ! conansnap_file_materialize_path "$src"; then return 1; fi
    src=$CONANSNAP_FILE_PATH
    if ! conansnap_file_materialize_path "$dst"; then return 1; fi
    dst=$CONANSNAP_FILE_PATH
    if [[ -e $dst || -L $dst ]]; then
        conansnap_error "rename destination already exists: $dst"
        return 1
    fi
    if ! mv -T -- "$src" "$dst"; then
        conansnap_error "failed to rename $src to $dst"
        return 1
    fi
}

conansnap_file_replace_regex() {
    local file=$1 search=$2 replace=$3 strict=$4 flags=$5
    if ! command -v perl >/dev/null 2>&1; then
        conansnap_error "perl is required to replay regex replace_in_file"
        return 1
    fi
    local temp="$file.conansnap-replace.$$"
    SEARCH="$search" REPLACE="$replace" STRICT="$strict" FLAGS="$flags" \
        perl -0777 -e '
            sub expand_template {
                my ($template, $captures, $named) = @_;
                my $out = "";
                my $i = 0;
                my $length = length($template);
                while ($i < $length) {
                    my $c = substr($template, $i, 1);
                    if ($c eq "\\" && $i + 1 < $length) {
                        my $next = substr($template, $i + 1, 1);
                        if ($next =~ /[0-9]/) {
                            my $num = $next;
                            $i += 2;
                            while ($i < $length && substr($template, $i, 1) =~ /[0-9]/) {
                                $num .= substr($template, $i, 1);
                                $i++;
                            }
                            my $index = $num - 1;
                            my $value = ($index >= 0 && $index < scalar(@$captures)) ? $captures->[$index] : undef;
                            $out .= defined($value) ? $value : "";
                            next;
                        }
                        if ($next eq "g" && $i + 2 < $length && substr($template, $i + 2, 1) eq "<") {
                            my $end = index($template, ">", $i + 3);
                            if ($end >= 0) {
                                my $key = substr($template, $i + 3, $end - $i - 3);
                                my $value;
                                if ($key =~ /^[0-9]+$/) {
                                    my $index = $key - 1;
                                    $value = ($index >= 0 && $index < scalar(@$captures)) ? $captures->[$index] : undef;
                                } else {
                                    $value = $named->{$key};
                                }
                                $out .= defined($value) ? $value : "";
                                $i = $end + 1;
                                next;
                            }
                        }
                        if ($next eq "\\") { $out .= "\\"; $i += 2; next; }
                        if ($next eq "n") { $out .= "\n"; $i += 2; next; }
                        if ($next eq "t") { $out .= "\t"; $i += 2; next; }
                        $out .= $next;
                        $i += 2;
                        next;
                    }
                    $out .= $c;
                    $i++;
                }
                return $out;
            }
            my $search = $ENV{SEARCH};
            my $replace = $ENV{REPLACE};
            my $strict = $ENV{STRICT} + 0;
            my $flags = $ENV{FLAGS} + 0;
            my $inline = "";
            $inline .= "m" if $flags & 8;
            $inline .= "i" if $flags & 2;
            $inline .= "s" if $flags & 16;
            $inline .= "x" if $flags & 64;
            my $pattern = $inline ne "" ? "(?$inline)$search" : $search;
            local $/;
            my $content = <STDIN>;
            $content = "" unless defined $content;
            my $count = 0;
            $count = ($content =~ s/$pattern/expand_template($replace, [$1, $2, $3, $4, $5, $6, $7, $8, $9], {%+})/ge);
            if ($count == 0) {
                if ($strict) { exit 2; }
                exit 3;
            }
            print $content;
        ' <"$file" >"$temp"
    local status=$?
    if [[ $status -eq 3 ]]; then
        rm -f -- "$temp"
        return 0
    fi
    if [[ $status -ne 0 ]]; then
        rm -f -- "$temp"
        conansnap_error "regex replace_in_file failed for $file"
        return 1
    fi
    if ! mv -f -- "$temp" "$file"; then
        rm -f -- "$temp"
        conansnap_error "failed to replace contents of $file"
        return 1
    fi
    return 0
}

conansnap_file_conan_replace_in_file() {
    local file=$1 search=$2 replace=$3 strict=$4 regex=$5 flags=$6
    if ! conansnap_file_materialize_path "$file"; then return 1; fi
    file=$CONANSNAP_FILE_PATH
    if ! conansnap_materialize_text "$search"; then return 1; fi
    search=$CONANSNAP_VALUE
    if ! conansnap_materialize_text "$replace"; then return 1; fi
    replace=$CONANSNAP_VALUE
    if [[ $regex == 1 ]]; then
        conansnap_file_replace_regex "$file" "$search" "$replace" "$strict" "$flags"
        return $?
    fi
    if [[ ! -f $file ]]; then
        conansnap_error "replace_in_file target is not a file: $file"
        return 1
    fi
    local content=
    IFS= read -r -d '' content <"$file" || true
    if [[ $content != *"$search"* ]]; then
        if [[ $strict == 1 ]]; then
            conansnap_error "replace_in_file did not find search text in $file"
            return 1
        fi
        return 0
    fi
    if [[ -z $search ]]; then
        conansnap_error "empty literal search text is not supported"
        return 1
    fi
    shopt -u patsub_replacement 2>/dev/null || true
    content=${content//"$search"/"$replace"}
    if ! { printf '%s' "$content" >"$file"; }; then
        conansnap_error "failed to write replaced file: $file"
        return 1
    fi
}

conansnap_file_conan_patch() {
    local root=$1 patch_hex=$2 strip=$3 fuzz=$4
    if ! conansnap_file_materialize_path "$root"; then return 1; fi
    root=$CONANSNAP_FILE_PATH
    if ! command -v patch >/dev/null 2>&1; then
        conansnap_error "patch utility is required to replay conan patch operation"
        return 1
    fi
    conansnap_file_hex_to_escaped "$patch_hex"
    local -a patch_args=(-d "$root" -p "$strip" --batch --forward --no-backup-if-mismatch)
    if [[ $fuzz == 1 ]]; then
        patch_args+=(-F 2)
    else
        patch_args+=(-F 0)
    fi
    if [[ ${patch_hex,,} == *"4040534e415053484f545f"* ]]; then
        local raw_patch
        raw_patch=$(printf '%b' "$CONANSNAP_ESCAPED")
        if ! conansnap_materialize_text "$raw_patch"; then
            return 1
        fi
        raw_patch=$CONANSNAP_VALUE
        if ! { printf '%s\n' "$raw_patch" | patch "${patch_args[@]}"; }; then
            conansnap_error "failed to apply patch in $root"
            return 1
        fi
    elif ! { printf '%b' "$CONANSNAP_ESCAPED" | patch "${patch_args[@]}"; }; then
        conansnap_error "failed to apply patch in $root"
        return 1
    fi
}

conansnap_file_replace_prefix_in_pc_file() {
    local pc_file=$1 prefix=$2
    if ! conansnap_file_materialize_path "$pc_file"; then return 1; fi
    pc_file=$CONANSNAP_FILE_PATH
    if ! conansnap_materialize_text "$prefix"; then return 1; fi
    prefix=$CONANSNAP_VALUE
    if [[ ! -f $pc_file ]]; then
        conansnap_error "pc file not found: $pc_file"
        return 1
    fi
    local content=
    IFS= read -r -d '' content <"$pc_file" || true
    local escaped_prefix=${prefix//\\/\\\\}
    escaped_prefix=${escaped_prefix//&/\\&}
    escaped_prefix=${escaped_prefix//\//\\/}
    content=$(printf '%s' "$content" | sed -E "s|^prefix=.*$|prefix=${escaped_prefix}|")
    if ! { printf '%s' "$content" >"$pc_file"; }; then
        conansnap_error "failed to update pc file: $pc_file"
        return 1
    fi
}

conansnap_file_conan_rm() {
    local pattern=$1 folder=$2 recursive=$3 excludes_count=$4
    shift 4
    local -a excludes=()
    local index
    for ((index = 0; index < excludes_count; index++)); do
        excludes+=("$1")
        shift
    done
    if ! conansnap_file_materialize_path "$folder"; then return 1; fi
    folder=$CONANSNAP_FILE_PATH
    if [[ ! -d $folder ]]; then
        return 0
    fi
    local -a find_args=("$folder" -mindepth 1)
    if [[ $recursive == 1 ]]; then
        find_args+=(-print0)
    else
        find_args+=(-maxdepth 1 -print0)
    fi
    local entry name excluded
    while IFS= read -r -d '' entry; do
        if [[ -d $entry && ! -L $entry ]]; then
            continue
        fi
        name=${entry##*/}
        if ! conansnap_file_pattern_match "$name" "$pattern" 0; then
            continue
        fi
        if conansnap_file_is_excluded "$name" 0 "${excludes[@]}"; then
            continue
        fi
        if ! rm -- "$entry"; then
            conansnap_error "failed to remove file: $entry"
            return 1
        fi
    done < <(find "${find_args[@]}")
}

conansnap_file_conan_rmdir() {
    local path=$1
    if ! conansnap_file_materialize_path "$path"; then return 1; fi
    path=$CONANSNAP_FILE_PATH
    if [[ -d $path && ! -L $path ]]; then
        if ! rm -rf -- "$path"; then
            conansnap_error "failed to remove directory: $path"
            return 1
        fi
    fi
}

conansnap_file_conan_mkdir() {
    local path=$1
    if ! conansnap_file_materialize_path "$path"; then return 1; fi
    path=$CONANSNAP_FILE_PATH
    if [[ -e $path || -L $path ]]; then
        return 0
    fi
    if ! mkdir -p -- "$path"; then
        conansnap_error "failed to create directory: $path"
        return 1
    fi
}

conansnap_file_untargz() {
    local filename=$1 destination=$2 pattern=$3 strip_root=$4 excludes_count=$5
    shift 5
    local -a excludes=()
    local index
    for ((index = 0; index < excludes_count; index++)); do
        excludes+=("$1")
        shift
    done
    if ! conansnap_file_materialize_path "$filename"; then return 1; fi
    filename=$CONANSNAP_FILE_PATH
    if ! conansnap_file_materialize_path "$destination"; then return 1; fi
    destination=$CONANSNAP_FILE_PATH
    if ! command -v tar >/dev/null 2>&1; then
        conansnap_error "tar utility is required for archive replay"
        return 1
    fi
    if ! mkdir -p -- "$destination"; then
        conansnap_error "failed to create extraction destination: $destination"
        return 1
    fi
    local -a tar_args=(-xf "$filename" -C "$destination")
    if [[ $strip_root == 1 ]]; then
        tar_args+=(--strip-components=1)
    fi
    local exclude
    for exclude in "${excludes[@]}"; do
        tar_args+=(--exclude="$exclude")
    done
    if [[ -n $pattern ]]; then
        tar_args+=(--wildcards)
        if ! tar "${tar_args[@]}" "$pattern"; then
            conansnap_error "failed to extract archive: $filename"
            return 1
        fi
    else
        if ! tar "${tar_args[@]}"; then
            conansnap_error "failed to extract archive: $filename"
            return 1
        fi
    fi
}

conansnap_file_conan_unzip() {
    local filename=$1 destination=$2 keep_permissions=$3
    local has_pattern=$4 pattern=$5 strip_root=$6 excludes_count=$7
    shift 7
    local -a excludes=()
    local index
    for ((index = 0; index < excludes_count; index++)); do
        excludes+=("$1")
        shift
    done
    if ! conansnap_file_materialize_path "$filename"; then return 1; fi
    filename=$CONANSNAP_FILE_PATH
    if ! conansnap_file_materialize_path "$destination"; then return 1; fi
    destination=$CONANSNAP_FILE_PATH
    case $filename in
        *.tar.gz|*.tgz|*.tbz2|*.tar.bz2|*.tar|*.tar.xz|*.txz)
            if [[ $has_pattern == 1 ]]; then
                conansnap_file_untargz "$filename" "$destination" "$pattern" "$strip_root" \
                    "${#excludes[@]}" "${excludes[@]}"
            else
                conansnap_file_untargz "$filename" "$destination" "" "$strip_root" \
                    "${#excludes[@]}" "${excludes[@]}"
            fi
            return $?
            ;;
    esac
    if [[ $filename == *.gz ]]; then
        if ! command -v gzip >/dev/null 2>&1; then
            conansnap_error "gzip utility is required for archive replay"
            return 1
        fi
        local target
        if [[ $destination == "." ]]; then
            target=${filename%.gz}
        else
            target=$destination
        fi
        if ! conansnap_file_mkdir_parent "$target"; then return 1; fi
        if ! gzip -dc -- "$filename" >"$target"; then
            conansnap_error "failed to extract gzip file: $filename"
            return 1
        fi
        return 0
    fi
    if ! command -v unzip >/dev/null 2>&1; then
        conansnap_error "unzip utility is required for archive replay"
        return 1
    fi
    if ! mkdir -p -- "$destination"; then
        conansnap_error "failed to create extraction destination: $destination"
        return 1
    fi
    local extract_destination=$destination
    local temp=
    if [[ $strip_root == 1 ]]; then
        temp="$destination/.conansnap-strip-$$"
        extract_destination=$temp
        if ! mkdir -p -- "$temp"; then
            conansnap_error "failed to create temporary extraction directory: $temp"
            return 1
        fi
    fi
    local -a unzip_args=(-o -q "$filename" -d "$extract_destination")
    if [[ $has_pattern == 1 ]]; then
        unzip_args+=("$pattern")
    elif ((${#excludes[@]} > 0)); then
        unzip_args+=("*")
    fi
    if ((${#excludes[@]} > 0)); then
        unzip_args+=(-x)
        unzip_args+=("${excludes[@]}")
    fi
    if ! unzip "${unzip_args[@]}"; then
        if [[ -n $temp ]]; then rm -rf -- "$temp"; fi
        conansnap_error "failed to extract zip archive: $filename"
        return 1
    fi
    if [[ $strip_root == 1 ]]; then
        local -a entries=()
        local entry
        while IFS= read -r -d '' entry; do
            entries+=("$entry")
        done < <(find "$temp" -mindepth 1 -maxdepth 1 -print0)
        if ((${#entries[@]} != 1)) || [[ ! -d ${entries[0]} ]]; then
            rm -rf -- "$temp"
            conansnap_error "zip archive cannot be stripped with one root folder: $filename"
            return 1
        fi
        if ! cp -a -- "${entries[0]}/." "$destination/"; then
            rm -rf -- "$temp"
            conansnap_error "failed to move stripped zip contents: $filename"
            return 1
        fi
        rm -rf -- "$temp"
    fi
}

conansnap_file_pathlib_write_text() {
    local path=$1 content=$2 content_hex=$3
    if ! conansnap_file_materialize_path "$path"; then return 1; fi
    path=$CONANSNAP_FILE_PATH
    conansnap_file_write_text_content "$path" "$content" "$content_hex" 0
}

conansnap_file_pathlib_write_bytes() {
    local path=$1 content_hex=$2
    if ! conansnap_file_materialize_path "$path"; then return 1; fi
    path=$CONANSNAP_FILE_PATH
    conansnap_file_write_hex "$path" "$content_hex" 0
}

conansnap_file_pathlib_touch() {
    local path=$1 mode=$2 exist_ok=$3
    if ! conansnap_file_materialize_path "$path"; then return 1; fi
    path=$CONANSNAP_FILE_PATH
    local existed=0
    if [[ -e $path || -L $path ]]; then existed=1; fi
    if [[ $existed == 1 && $exist_ok == 0 ]]; then
        conansnap_error "touch target already exists: $path"
        return 1
    fi
    if ! touch -- "$path"; then
        conansnap_error "failed to touch: $path"
        return 1
    fi
    if [[ $existed == 0 ]]; then
        conansnap_file_apply_mode "$path" "$mode"
    fi
}

conansnap_file_pathlib_mkdir() {
    local path=$1 mode=$2 parents=$3 exist_ok=$4
    if ! conansnap_file_materialize_path "$path"; then return 1; fi
    path=$CONANSNAP_FILE_PATH
    if [[ -e $path || -L $path ]]; then
        if [[ $exist_ok == 1 && -d $path && ! -L $path ]]; then
            return 0
        fi
        conansnap_error "mkdir target already exists: $path"
        return 1
    fi
    if [[ $parents == 1 ]]; then
        if ! mkdir -p -- "$path"; then
            conansnap_error "failed to create directory: $path"
            return 1
        fi
    else
        if ! mkdir -- "$path"; then
            conansnap_error "failed to create directory: $path"
            return 1
        fi
    fi
    conansnap_file_apply_mode "$path" "$mode"
}

conansnap_file_pathlib_rename() {
    local src=$1 dst=$2
    if ! conansnap_file_materialize_path "$src"; then return 1; fi
    src=$CONANSNAP_FILE_PATH
    if ! conansnap_file_materialize_path "$dst"; then return 1; fi
    dst=$CONANSNAP_FILE_PATH
    if ! mv -f -T -- "$src" "$dst"; then
        conansnap_error "failed to rename $src to $dst"
        return 1
    fi
}

conansnap_file_pathlib_unlink() {
    local path=$1 missing_ok=$2
    if ! conansnap_file_materialize_path "$path"; then return 1; fi
    path=$CONANSNAP_FILE_PATH
    if [[ ! -e $path && ! -L $path ]]; then
        if [[ $missing_ok == 1 ]]; then
            return 0
        fi
        conansnap_error "unlink target does not exist: $path"
        return 1
    fi
    if ! rm -- "$path"; then
        conansnap_error "failed to unlink: $path"
        return 1
    fi
}

conansnap_file_remove() {
    local path=$1
    if ! conansnap_file_materialize_path "$path"; then return 1; fi
    path=$CONANSNAP_FILE_PATH
    if ! rm -- "$path"; then
        conansnap_error "failed to remove: $path"
        return 1
    fi
}

conansnap_file_rename() {
    local src=$1 dst=$2
    if ! conansnap_file_materialize_path "$src"; then return 1; fi
    src=$CONANSNAP_FILE_PATH
    if ! conansnap_file_materialize_path "$dst"; then return 1; fi
    dst=$CONANSNAP_FILE_PATH
    if ! mv -f -T -- "$src" "$dst"; then
        conansnap_error "failed to rename $src to $dst"
        return 1
    fi
}

conansnap_file_os_mkdir() {
    local path=$1 mode=$2
    if ! conansnap_file_materialize_path "$path"; then return 1; fi
    path=$CONANSNAP_FILE_PATH
    if [[ -e $path || -L $path ]]; then
        conansnap_error "mkdir target already exists: $path"
        return 1
    fi
    if ! mkdir -- "$path"; then
        conansnap_error "failed to create directory: $path"
        return 1
    fi
    conansnap_file_apply_mode "$path" "$mode"
}

conansnap_file_os_makedirs() {
    local path=$1 mode=$2 exist_ok=$3
    if ! conansnap_file_materialize_path "$path"; then return 1; fi
    path=$CONANSNAP_FILE_PATH
    if [[ -e $path || -L $path ]]; then
        if [[ $exist_ok == 1 && -d $path && ! -L $path ]]; then
            return 0
        fi
        conansnap_error "makedirs target already exists: $path"
        return 1
    fi
    if ! mkdir -p -- "$path"; then
        conansnap_error "failed to create directories: $path"
        return 1
    fi
    conansnap_file_apply_mode "$path" "$mode"
}

conansnap_file_os_rmdir() {
    local path=$1
    if ! conansnap_file_materialize_path "$path"; then return 1; fi
    path=$CONANSNAP_FILE_PATH
    if ! rmdir -- "$path"; then
        conansnap_error "failed to remove directory: $path"
        return 1
    fi
}

conansnap_file_os_removedirs() {
    local path=$1
    if ! conansnap_file_materialize_path "$path"; then return 1; fi
    path=$CONANSNAP_FILE_PATH
    if ! rmdir -- "$path"; then
        conansnap_error "failed to remove directory: $path"
        return 1
    fi
    local current=$path parent
    while :; do
        parent=$(dirname -- "$current")
        if [[ $parent == "$current" ]]; then
            break
        fi
        if ! rmdir -- "$parent" 2>/dev/null; then
            break
        fi
        current=$parent
    done
}

conansnap_file_os_chmod() {
    local path=$1 mode=$2 follow=$3
    if ! conansnap_file_materialize_path "$path"; then return 1; fi
    path=$CONANSNAP_FILE_PATH
    local octal
    printf -v octal '%o' "$mode"
    local -a mode_args=()
    if [[ $follow == 0 ]]; then mode_args+=(-h); fi
    if ! chmod "${mode_args[@]}" "$octal" -- "$path"; then
        conansnap_error "failed to chmod: $path"
        return 1
    fi
}

conansnap_file_os_chown() {
    local path=$1 uid=$2 gid=$3 follow=$4
    if ! conansnap_file_materialize_path "$path"; then return 1; fi
    path=$CONANSNAP_FILE_PATH
    local -a chown_args=()
    if [[ $follow == 0 ]]; then chown_args+=(-h); fi
    if ! chown "${chown_args[@]}" "$uid:$gid" -- "$path"; then
        conansnap_error "failed to chown: $path"
        return 1
    fi
}

conansnap_file_os_truncate() {
    local path=$1 length=$2
    if ! conansnap_file_materialize_path "$path"; then return 1; fi
    path=$CONANSNAP_FILE_PATH
    if ! truncate -s "$length" -- "$path"; then
        conansnap_error "failed to truncate: $path"
        return 1
    fi
}

conansnap_file_ns_to_timestamp() {
    local ns=$1 seconds fraction
    seconds=$((ns / 1000000000))
    fraction=$((ns % 1000000000))
    printf -v CONANSNAP_TIMESTAMP '%d.%09d' "$seconds" "$fraction"
}

conansnap_file_os_utime() {
    local path=$1 has_atime=$2 atime_ns=$3 has_mtime=$4 mtime_ns=$5 follow=$6
    if ! conansnap_file_materialize_path "$path"; then return 1; fi
    path=$CONANSNAP_FILE_PATH
    local -a touch_args=()
    if [[ $follow == 0 ]]; then
        touch_args+=(-h)
    fi
    if [[ $has_atime == 1 && $has_mtime == 1 ]]; then
        conansnap_file_ns_to_timestamp "$atime_ns"
        if ! touch "${touch_args[@]}" -a -d "@$CONANSNAP_TIMESTAMP" -- "$path"; then
            conansnap_error "failed to update access time: $path"
            return 1
        fi
        conansnap_file_ns_to_timestamp "$mtime_ns"
        if ! touch "${touch_args[@]}" -m -d "@$CONANSNAP_TIMESTAMP" -- "$path"; then
            conansnap_error "failed to update modification time: $path"
            return 1
        fi
    else
        if ! touch "${touch_args[@]}" -- "$path"; then
            conansnap_error "failed to update timestamps: $path"
            return 1
        fi
    fi
}

conansnap_file_copy_destination() {
    local src=$1 dst=$2
    if [[ -d $dst ]]; then
        CONANSNAP_FILE_DEST="$dst/${src##*/}"
    else
        CONANSNAP_FILE_DEST=$dst
    fi
}

conansnap_file_shutil_copyfile() {
    local src=$1 dst=$2 follow=$3
    if ! conansnap_file_materialize_path "$src"; then return 1; fi
    src=$CONANSNAP_FILE_PATH
    if ! conansnap_file_materialize_path "$dst"; then return 1; fi
    dst=$CONANSNAP_FILE_PATH
    if [[ $follow == 0 && -L $src ]]; then
        if ! ln -s -- "$(readlink -- "$src")" "$dst"; then
            conansnap_error "failed to copy symbolic link: $src"
            return 1
        fi
        return 0
    fi
    if [[ -d $dst ]]; then
        conansnap_error "copyfile destination is a directory: $dst"
        return 1
    fi
    if ! cp -- "$src" "$dst"; then
        conansnap_error "failed to copy file: $src"
        return 1
    fi
}

conansnap_file_shutil_copymode() {
    local src=$1 dst=$2
    local follow=${3:-1}
    if ! conansnap_file_materialize_path "$src"; then return 1; fi
    src=$CONANSNAP_FILE_PATH
    if ! conansnap_file_materialize_path "$dst"; then return 1; fi
    dst=$CONANSNAP_FILE_PATH
    local -a chmod_args=(--reference="$src")
    if [[ $follow == 0 ]]; then chmod_args+=(-h); fi
    if ! chmod "${chmod_args[@]}" -- "$dst"; then
        conansnap_error "failed to copy mode from $src to $dst"
        return 1
    fi
}

conansnap_file_shutil_copystat() {
    local src=$1 dst=$2
    local follow=${3:-1}
    if ! conansnap_file_materialize_path "$src"; then return 1; fi
    src=$CONANSNAP_FILE_PATH
    if ! conansnap_file_materialize_path "$dst"; then return 1; fi
    dst=$CONANSNAP_FILE_PATH
    if ! conansnap_file_shutil_copymode "$src" "$dst" "$follow"; then
        return 1
    fi
    local -a touch_args=(-r "$src")
    if [[ $follow == 0 ]]; then touch_args+=(-h); fi
    if ! touch "${touch_args[@]}" -- "$dst"; then
        conansnap_error "failed to copy timestamps from $src to $dst"
        return 1
    fi
}

conansnap_file_shutil_copy() {
    local api=$1 src=$2 dst=$3 follow=$4
    if ! conansnap_file_materialize_path "$src"; then return 1; fi
    src=$CONANSNAP_FILE_PATH
    if ! conansnap_file_materialize_path "$dst"; then return 1; fi
    dst=$CONANSNAP_FILE_PATH
    conansnap_file_copy_destination "$src" "$dst"
    dst=$CONANSNAP_FILE_DEST
    if [[ $follow == 0 && -L $src ]]; then
        conansnap_file_shutil_copyfile "$src" "$dst" 0
        return $?
    fi
    if [[ $api == copy2 ]]; then
        if ! cp -p -- "$src" "$dst"; then
            conansnap_error "failed to copy file: $src"
            return 1
        fi
    else
        if ! cp -- "$src" "$dst"; then
            conansnap_error "failed to copy file: $src"
            return 1
        fi
        if [[ $api == copy ]]; then
            conansnap_file_shutil_copymode "$src" "$dst" "$follow"
        fi
    fi
}

conansnap_file_shutil_copytree() {
    local src=$1 dst=$2 symlinks=$3 dirs_exist_ok=$4 copy_function=$5
    if ! conansnap_file_materialize_path "$src"; then return 1; fi
    src=$CONANSNAP_FILE_PATH
    if ! conansnap_file_materialize_path "$dst"; then return 1; fi
    dst=$CONANSNAP_FILE_PATH
    if [[ ! -d $src ]]; then
        conansnap_error "copytree source is not a directory: $src"
        return 1
    fi
    if [[ -e $dst || -L $dst ]]; then
        if [[ $dirs_exist_ok == 0 || ! -d $dst || -L $dst ]]; then
            conansnap_error "copytree destination already exists: $dst"
            return 1
        fi
    else
        if ! mkdir -p -- "$dst"; then
            conansnap_error "failed to create destination directory: $dst"
            return 1
        fi
    fi
    local -a copy_args=()
    if [[ $symlinks == 1 ]]; then
        copy_args=(-a)
    else
        copy_args=(-R -L)
        if [[ $copy_function == copy2 ]]; then
            copy_args+=(--preserve=mode,timestamps)
        elif [[ $copy_function == copy ]]; then
            copy_args+=(--preserve=mode)
        fi
    fi
    if ! cp "${copy_args[@]}" -- "$src/." "$dst/"; then
        conansnap_error "failed to copy directory tree: $src"
        return 1
    fi
}

conansnap_file_shutil_move() {
    local src=$1 dst=$2
    if ! conansnap_file_materialize_path "$src"; then return 1; fi
    src=$CONANSNAP_FILE_PATH
    if ! conansnap_file_materialize_path "$dst"; then return 1; fi
    dst=$CONANSNAP_FILE_PATH
    if ! mv -- "$src" "$dst"; then
        conansnap_error "failed to move $src to $dst"
        return 1
    fi
}

conansnap_file_shutil_rmtree() {
    local path=$1 ignore_errors=$2
    if ! conansnap_file_materialize_path "$path"; then return 1; fi
    path=$CONANSNAP_FILE_PATH
    if [[ $ignore_errors == 1 ]]; then
        rm -rf -- "$path" 2>/dev/null || true
        return 0
    fi
    if [[ -L $path || ! -d $path ]]; then
        conansnap_error "rmtree target is not a directory: $path"
        return 1
    fi
    if ! rm -rf -- "$path"; then
        conansnap_error "failed to remove directory tree: $path"
        return 1
    fi
}

conansnap_file_shutil_chown() {
    local path=$1 has_user=$2 user=$3 has_group=$4 group=$5
    if ! conansnap_file_materialize_path "$path"; then return 1; fi
    path=$CONANSNAP_FILE_PATH
    if [[ $has_user == 0 && $has_group == 0 ]]; then
        conansnap_error "chown requires user or group"
        return 1
    fi
    local spec=
    if [[ $has_user == 1 ]]; then spec+=$user; fi
    if [[ $has_group == 1 ]]; then spec+=":$group"; fi
    if ! chown "$spec" -- "$path"; then
        conansnap_error "failed to chown: $path"
        return 1
    fi
}

conansnap_run_file_operation() {
    local operation_id=$1 api=$2 cwd=$3
    local resolution_path_set=$4 resolution_path=$5
    shift 5
    CONANSNAP_FILE_ARGS=("$@")
    CONANSNAP_FILE_INDEX=0
    if ! conansnap_materialize_text "$cwd"; then
        CONANSNAP_INTERNAL_ERROR=1
        return 1
    fi
    cwd=$CONANSNAP_VALUE
    if ! CDPATH= cd -P -- "$cwd"; then
        conansnap_error "cannot enter file operation working directory: $cwd"
        CDPATH= cd -P -- "$CONANSNAP_ROOT"
        CONANSNAP_INTERNAL_ERROR=1
        return 1
    fi
    local saved_resolution_path=$CONANSNAP_RESOLUTION_PATH
    if [[ $resolution_path_set == 1 ]]; then
        if ! conansnap_materialize_text "$resolution_path"; then
            CONANSNAP_RESOLUTION_PATH=$saved_resolution_path
            CDPATH= cd -P -- "$CONANSNAP_ROOT"
            CONANSNAP_INTERNAL_ERROR=1
            return 1
        fi
        CONANSNAP_RESOLUTION_PATH=$CONANSNAP_VALUE
    else
        CONANSNAP_RESOLUTION_PATH=$CONANSNAP_SYSTEM_PATH
    fi
    local status=0
    local path content content_hex append mode exist_ok parents missing_ok
    local src dst follow function_name symlinks dirs_exist_ok ignore_errors
    local pattern folder recursive strict regex flags prefix pc_file
    local filename destination keep_permissions strip_root
    local root patch_hex strip fuzz
    local user group has_user=0 has_group=0
    local uid gid length has_atime=0 atime_ns= has_mtime=0 mtime_ns=
    local filename_saved destination_saved
    case $api in
        conan.copy)
            conansnap_file_read_list
            local -a _patterns=("${CONANSNAP_FILE_LIST[@]}")
            conansnap_file_read_string; src=$CONANSNAP_FILE_STRING
            conansnap_file_read_string; dst=$CONANSNAP_FILE_STRING
            conansnap_file_read_string; local keep_path=$CONANSNAP_FILE_STRING
            conansnap_file_read_list
            local -a _excludes=("${CONANSNAP_FILE_LIST[@]}")
            conansnap_file_read_string; local ignore_case=$CONANSNAP_FILE_STRING
            conansnap_file_read_string; local overwrite_equal=$CONANSNAP_FILE_STRING
            conansnap_file_conan_copy "${#_patterns[@]}" "${_patterns[@]}" \
                "$src" "$dst" "$keep_path" "${#_excludes[@]}" "${_excludes[@]}" \
                "$ignore_case" "$overwrite_equal" || status=$?
            ;;
        conan.save)
            conansnap_file_read_string; path=$CONANSNAP_FILE_STRING
            conansnap_file_read_string; content=$CONANSNAP_FILE_STRING
            conansnap_file_read_string; content_hex=$CONANSNAP_FILE_STRING
            conansnap_file_read_string; append=$CONANSNAP_FILE_STRING
            conansnap_file_read_string
            conansnap_file_conan_save "$path" "$content" "$content_hex" "$append" || status=$?
            ;;
        conan.rename)
            conansnap_file_read_string; src=$CONANSNAP_FILE_STRING
            conansnap_file_read_string; dst=$CONANSNAP_FILE_STRING
            conansnap_file_conan_rename "$src" "$dst" || status=$?
            ;;
        conan.replace_in_file)
            conansnap_file_read_string; path=$CONANSNAP_FILE_STRING
            conansnap_file_read_string; local search=$CONANSNAP_FILE_STRING
            conansnap_file_read_string; local replace=$CONANSNAP_FILE_STRING
            conansnap_file_read_string; strict=$CONANSNAP_FILE_STRING
            conansnap_file_read_string
            conansnap_file_read_string; regex=$CONANSNAP_FILE_STRING
            conansnap_file_read_string; flags=$CONANSNAP_FILE_STRING
            conansnap_file_conan_replace_in_file "$path" "$search" "$replace" \
                "$strict" "$regex" "$flags" || status=$?
            ;;
        conan.patch)
            conansnap_file_read_string; root=$CONANSNAP_FILE_STRING
            conansnap_file_read_optional
            conansnap_file_read_optional
            conansnap_file_read_string; patch_hex=$CONANSNAP_FILE_STRING
            conansnap_file_read_string; strip=$CONANSNAP_FILE_STRING
            conansnap_file_read_string; fuzz=$CONANSNAP_FILE_STRING
            conansnap_file_conan_patch "$root" "$patch_hex" "$strip" "$fuzz" || status=$?
            ;;
        conan.replace_prefix_in_pc_file)
            conansnap_file_read_string; pc_file=$CONANSNAP_FILE_STRING
            conansnap_file_read_string; prefix=$CONANSNAP_FILE_STRING
            conansnap_file_replace_prefix_in_pc_file "$pc_file" "$prefix" || status=$?
            ;;
        conan.rm)
            conansnap_file_read_string; pattern=$CONANSNAP_FILE_STRING
            conansnap_file_read_string; folder=$CONANSNAP_FILE_STRING
            conansnap_file_read_string; recursive=$CONANSNAP_FILE_STRING
            conansnap_file_read_list
            conansnap_file_conan_rm "$pattern" "$folder" "$recursive" \
                "${#CONANSNAP_FILE_LIST[@]}" "${CONANSNAP_FILE_LIST[@]}" || status=$?
            ;;
        conan.rmdir)
            conansnap_file_read_string; path=$CONANSNAP_FILE_STRING
            conansnap_file_conan_rmdir "$path" || status=$?
            ;;
        conan.mkdir)
            conansnap_file_read_string; path=$CONANSNAP_FILE_STRING
            conansnap_file_conan_mkdir "$path" || status=$?
            ;;
        conan.unzip)
            conansnap_file_read_string; filename=$CONANSNAP_FILE_STRING
            conansnap_file_read_string; destination=$CONANSNAP_FILE_STRING
            conansnap_file_read_string; keep_permissions=$CONANSNAP_FILE_STRING
            conansnap_file_read_optional
            pattern=$CONANSNAP_FILE_OPTIONAL
            local has_pattern=$CONANSNAP_FILE_HAS_OPTIONAL
            conansnap_file_read_string; strip_root=$CONANSNAP_FILE_STRING
            conansnap_file_read_optional
            conansnap_file_read_list
            conansnap_file_conan_unzip "$filename" "$destination" "$keep_permissions" \
                "$has_pattern" "$pattern" "$strip_root" \
                "${#CONANSNAP_FILE_LIST[@]}" "${CONANSNAP_FILE_LIST[@]}" || status=$?
            ;;
        conan.untargz)
            conansnap_file_read_string; filename=$CONANSNAP_FILE_STRING
            conansnap_file_read_string; destination=$CONANSNAP_FILE_STRING
            conansnap_file_read_optional
            pattern=$CONANSNAP_FILE_OPTIONAL
            local has_pattern=$CONANSNAP_FILE_HAS_OPTIONAL
            conansnap_file_read_string; strip_root=$CONANSNAP_FILE_STRING
            conansnap_file_read_optional
            conansnap_file_read_list
            local tar_pattern=
            if [[ $has_pattern == 1 ]]; then tar_pattern=$pattern; fi
            conansnap_file_untargz "$filename" "$destination" "$tar_pattern" "$strip_root" \
                "${#CONANSNAP_FILE_LIST[@]}" "${CONANSNAP_FILE_LIST[@]}" || status=$?
            ;;
        pathlib.write_text)
            conansnap_file_read_string; path=$CONANSNAP_FILE_STRING
            conansnap_file_read_string; content=$CONANSNAP_FILE_STRING
            conansnap_file_read_string; content_hex=$CONANSNAP_FILE_STRING
            conansnap_file_read_string
            conansnap_file_read_string
            conansnap_file_read_optional
            conansnap_file_pathlib_write_text "$path" "$content" "$content_hex" || status=$?
            ;;
        pathlib.write_bytes)
            conansnap_file_read_string; path=$CONANSNAP_FILE_STRING
            conansnap_file_read_string; content_hex=$CONANSNAP_FILE_STRING
            conansnap_file_pathlib_write_bytes "$path" "$content_hex" || status=$?
            ;;
        pathlib.touch)
            conansnap_file_read_string; path=$CONANSNAP_FILE_STRING
            conansnap_file_read_string; mode=$CONANSNAP_FILE_STRING
            conansnap_file_read_string; exist_ok=$CONANSNAP_FILE_STRING
            conansnap_file_pathlib_touch "$path" "$mode" "$exist_ok" || status=$?
            ;;
        pathlib.mkdir)
            conansnap_file_read_string; path=$CONANSNAP_FILE_STRING
            conansnap_file_read_string; mode=$CONANSNAP_FILE_STRING
            conansnap_file_read_string; parents=$CONANSNAP_FILE_STRING
            conansnap_file_read_string; exist_ok=$CONANSNAP_FILE_STRING
            conansnap_file_pathlib_mkdir "$path" "$mode" "$parents" "$exist_ok" || status=$?
            ;;
        pathlib.rename|pathlib.replace)
            conansnap_file_read_string; src=$CONANSNAP_FILE_STRING
            conansnap_file_read_string; dst=$CONANSNAP_FILE_STRING
            conansnap_file_pathlib_rename "$src" "$dst" || status=$?
            ;;
        pathlib.unlink)
            conansnap_file_read_string; path=$CONANSNAP_FILE_STRING
            conansnap_file_read_string; missing_ok=$CONANSNAP_FILE_STRING
            conansnap_file_pathlib_unlink "$path" "$missing_ok" || status=$?
            ;;
        pathlib.rmdir)
            conansnap_file_read_string; path=$CONANSNAP_FILE_STRING
            conansnap_file_os_rmdir "$path" || status=$?
            ;;
        os.remove|os.unlink)
            conansnap_file_read_string; path=$CONANSNAP_FILE_STRING
            conansnap_file_remove "$path" || status=$?
            ;;
        os.rename|os.replace)
            conansnap_file_read_string; src=$CONANSNAP_FILE_STRING
            conansnap_file_read_string; dst=$CONANSNAP_FILE_STRING
            conansnap_file_rename "$src" "$dst" || status=$?
            ;;
        os.mkdir)
            conansnap_file_read_string; path=$CONANSNAP_FILE_STRING
            conansnap_file_read_string; mode=$CONANSNAP_FILE_STRING
            conansnap_file_os_mkdir "$path" "$mode" || status=$?
            ;;
        os.makedirs)
            conansnap_file_read_string; path=$CONANSNAP_FILE_STRING
            conansnap_file_read_string; mode=$CONANSNAP_FILE_STRING
            conansnap_file_read_string; exist_ok=$CONANSNAP_FILE_STRING
            conansnap_file_os_makedirs "$path" "$mode" "$exist_ok" || status=$?
            ;;
        os.rmdir)
            conansnap_file_read_string; path=$CONANSNAP_FILE_STRING
            conansnap_file_os_rmdir "$path" || status=$?
            ;;
        os.removedirs)
            conansnap_file_read_string; path=$CONANSNAP_FILE_STRING
            conansnap_file_os_removedirs "$path" || status=$?
            ;;
        os.chmod)
            conansnap_file_read_string; path=$CONANSNAP_FILE_STRING
            conansnap_file_read_string; mode=$CONANSNAP_FILE_STRING
            conansnap_file_read_string; follow=$CONANSNAP_FILE_STRING
            conansnap_file_os_chmod "$path" "$mode" "$follow" || status=$?
            ;;
        os.chown)
            conansnap_file_read_string; path=$CONANSNAP_FILE_STRING
            conansnap_file_read_string; uid=$CONANSNAP_FILE_STRING
            conansnap_file_read_string; gid=$CONANSNAP_FILE_STRING
            conansnap_file_read_string; follow=$CONANSNAP_FILE_STRING
            conansnap_file_os_chown "$path" "$uid" "$gid" "$follow" || status=$?
            ;;
        os.truncate)
            conansnap_file_read_string; path=$CONANSNAP_FILE_STRING
            conansnap_file_read_string; length=$CONANSNAP_FILE_STRING
            conansnap_file_os_truncate "$path" "$length" || status=$?
            ;;
        os.utime)
            conansnap_file_read_string; path=$CONANSNAP_FILE_STRING
            conansnap_file_read_optional
            has_atime=$CONANSNAP_FILE_HAS_OPTIONAL
            atime_ns=$CONANSNAP_FILE_OPTIONAL
            conansnap_file_read_optional
            has_mtime=$CONANSNAP_FILE_HAS_OPTIONAL
            mtime_ns=$CONANSNAP_FILE_OPTIONAL
            conansnap_file_read_string; follow=$CONANSNAP_FILE_STRING
            conansnap_file_os_utime "$path" "$has_atime" "$atime_ns" \
                "$has_mtime" "$mtime_ns" "$follow" || status=$?
            ;;
        shutil.copy|shutil.copy2|shutil.copyfile|shutil.copymode|shutil.copystat)
            conansnap_file_read_string; src=$CONANSNAP_FILE_STRING
            conansnap_file_read_string; dst=$CONANSNAP_FILE_STRING
            conansnap_file_read_string; follow=$CONANSNAP_FILE_STRING
            case $api in
                shutil.copy) conansnap_file_shutil_copy copy "$src" "$dst" "$follow" || status=$? ;;
                shutil.copy2) conansnap_file_shutil_copy copy2 "$src" "$dst" "$follow" || status=$? ;;
                shutil.copyfile) conansnap_file_shutil_copyfile "$src" "$dst" "$follow" || status=$? ;;
                shutil.copymode) conansnap_file_shutil_copymode "$src" "$dst" "$follow" || status=$? ;;
                shutil.copystat) conansnap_file_shutil_copystat "$src" "$dst" "$follow" || status=$? ;;
            esac
            ;;
        shutil.copytree)
            conansnap_file_read_string; src=$CONANSNAP_FILE_STRING
            conansnap_file_read_string; dst=$CONANSNAP_FILE_STRING
            conansnap_file_read_string; symlinks=$CONANSNAP_FILE_STRING
            conansnap_file_read_string
            conansnap_file_read_string; dirs_exist_ok=$CONANSNAP_FILE_STRING
            conansnap_file_read_string; function_name=$CONANSNAP_FILE_STRING
            conansnap_file_shutil_copytree "$src" "$dst" "$symlinks" \
                "$dirs_exist_ok" "$function_name" || status=$?
            ;;
        shutil.move)
            conansnap_file_read_string; src=$CONANSNAP_FILE_STRING
            conansnap_file_read_string; dst=$CONANSNAP_FILE_STRING
            conansnap_file_read_string
            conansnap_file_shutil_move "$src" "$dst" || status=$?
            ;;
        shutil.rmtree)
            conansnap_file_read_string; path=$CONANSNAP_FILE_STRING
            conansnap_file_read_string; ignore_errors=$CONANSNAP_FILE_STRING
            conansnap_file_shutil_rmtree "$path" "$ignore_errors" || status=$?
            ;;
        shutil.chown)
            conansnap_file_read_string; path=$CONANSNAP_FILE_STRING
            conansnap_file_read_optional
            has_user=$CONANSNAP_FILE_HAS_OPTIONAL
            user=$CONANSNAP_FILE_OPTIONAL
            conansnap_file_read_optional
            has_group=$CONANSNAP_FILE_HAS_OPTIONAL
            group=$CONANSNAP_FILE_OPTIONAL
            conansnap_file_shutil_chown "$path" "$has_user" "$user" \
                "$has_group" "$group" || status=$?
            ;;
        *)
            conansnap_error "unsupported file operation API: $api"
            status=1
            ;;
    esac
    CONANSNAP_RESOLUTION_PATH=$saved_resolution_path
    if ! CDPATH= cd -P -- "$CONANSNAP_ROOT"; then
        conansnap_error "cannot restore snapshot working directory: $CONANSNAP_ROOT"
        CONANSNAP_INTERNAL_ERROR=1
        return 1
    fi
    if [[ $status -ne 0 ]]; then
        conansnap_error "file operation $operation_id ($api) failed"
        return 1
    fi
    return 0
}
