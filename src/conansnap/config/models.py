import re
from pathlib import PurePosixPath, PureWindowsPath
from typing import Annotated, Literal

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StringConstraints,
    field_validator,
    model_validator,
)

from conansnap.matching import GlobMatcher

NonEmptyString = Annotated[str, StringConstraints(min_length=1)]


class StrictModel(BaseModel):
    model_config = ConfigDict(
        extra="forbid",
        strict=True,
        validate_assignment=True,
        validate_default=True,
    )


class ProjectConfig(StrictModel):
    root: NonEmptyString
    recipe: NonEmptyString = "conanfile.py"

    @field_validator("recipe")
    @classmethod
    def validate_recipe(cls, value: str) -> str:
        posix_path = PurePosixPath(value)
        windows_path = PureWindowsPath(value)
        if (
            posix_path.is_absolute()
            or windows_path.is_absolute()
            or windows_path.root
            or windows_path.drive
        ):
            raise ValueError("'recipe' must be a relative path")
        return value


class ConanProfilesConfig(StrictModel):
    host: NonEmptyString
    build: NonEmptyString | None = None


class ConanOptionsConfig(StrictModel):
    host: dict[str, str] = Field(default_factory=dict)
    build: dict[str, str] = Field(default_factory=dict)


class ConanConfig(StrictModel):
    lockfile: NonEmptyString
    profiles: ConanProfilesConfig
    options: ConanOptionsConfig = Field(default_factory=ConanOptionsConfig)


class ConfigInstallSource(StrictModel):
    source: NonEmptyString
    type: Literal["dir", "file", "git", "url"]
    args: str | None = None


class ConanHomeConfig(StrictModel):
    path: NonEmptyString | None = None
    config_install: list[ConfigInstallSource] = Field(min_length=1)


class ExternalToolsConfig(StrictModel):
    exclude: list[str] = Field(default_factory=list)


class SystemDependencyConfig(StrictModel):
    name: NonEmptyString
    roots: list[NonEmptyString] = Field(default_factory=list)


class PrerequisitesConfig(StrictModel):
    system_roots: list[NonEmptyString] = Field(default_factory=list)
    dependencies: list[SystemDependencyConfig] = Field(default_factory=list)


class CleanupBuiltinConfig(StrictModel):
    enabled: bool = True


class CleanupLicenseBuiltinConfig(StrictModel):
    enabled: bool = False


class CleanupBuiltinsConfig(StrictModel):
    docs: CleanupBuiltinConfig = Field(default_factory=CleanupBuiltinConfig)
    ci: CleanupBuiltinConfig = Field(default_factory=CleanupBuiltinConfig)
    vcs: CleanupBuiltinConfig = Field(default_factory=CleanupBuiltinConfig)
    conan: CleanupBuiltinConfig = Field(default_factory=CleanupBuiltinConfig)
    just: CleanupBuiltinConfig = Field(default_factory=CleanupBuiltinConfig)
    license: CleanupLicenseBuiltinConfig = Field(default_factory=CleanupLicenseBuiltinConfig)


class CleanupRule(StrictModel):
    glob: str | None = None
    regex: str | None = None

    @field_validator("glob")
    @classmethod
    def validate_glob(cls, value: str | None) -> str | None:
        if value is not None:
            GlobMatcher(value)
        return value

    @model_validator(mode="after")
    def validate_engine(self) -> "CleanupRule":
        if (self.glob is None) == (self.regex is None):
            raise ValueError("exactly one of 'glob' or 'regex' must be specified")
        if self.regex is not None:
            try:
                re.compile(self.regex)
            except re.error as exc:
                raise ValueError(f"invalid regular expression: {exc}") from exc
        return self


class CleanupSelector(StrictModel):
    main: bool | None = None
    package: NonEmptyString | None = None
    version: NonEmptyString | None = None
    context: Literal["host", "build"] | None = None

    @model_validator(mode="after")
    def validate_selection(self) -> "CleanupSelector":
        if self.main is not None:
            if not self.main:
                raise ValueError("'main' must be true when specified")
            if self.package is not None or self.version is not None or self.context is not None:
                raise ValueError("'main' cannot be combined with package selector fields")
        elif self.package is None:
            raise ValueError("either 'main: true' or 'package' must be specified")
        return self


class CleanupBuiltinOverride(StrictModel):
    enabled: bool | None = None


class CleanupBuiltinsOverride(StrictModel):
    docs: CleanupBuiltinOverride | None = None
    ci: CleanupBuiltinOverride | None = None
    vcs: CleanupBuiltinOverride | None = None
    conan: CleanupBuiltinOverride | None = None
    just: CleanupBuiltinOverride | None = None
    license: CleanupBuiltinOverride | None = None


class CleanupOverrideSettings(StrictModel):
    enabled: bool | None = None
    builtins: CleanupBuiltinsOverride | None = None
    rules: list[CleanupRule] | None = None
    allowlist: list[str] | None = None

    @field_validator("allowlist")
    @classmethod
    def validate_allowlist(cls, value: list[str] | None) -> list[str] | None:
        if value is not None:
            for pattern in value:
                GlobMatcher(pattern)
        return value


class CleanupOverride(StrictModel):
    select: CleanupSelector
    settings: CleanupOverrideSettings


class CleanupConfig(StrictModel):
    enabled: bool = True
    builtins: CleanupBuiltinsConfig = Field(default_factory=CleanupBuiltinsConfig)
    rules: list[CleanupRule] = Field(default_factory=list)
    allowlist: list[str] = Field(default_factory=list)
    overrides: list[CleanupOverride] = Field(default_factory=list)

    @field_validator("allowlist")
    @classmethod
    def validate_allowlist(cls, value: list[str]) -> list[str]:
        for pattern in value:
            GlobMatcher(pattern)
        return value


class GeneratedCaptureRule(StrictModel):
    glob: NonEmptyString
    target_name: NonEmptyString | None = None
    required: bool = True

    @field_validator("glob")
    @classmethod
    def validate_glob(cls, value: str) -> str:
        GlobMatcher(value)
        return value

    @field_validator("target_name")
    @classmethod
    def validate_target_name(cls, value: str | None) -> str | None:
        if value is None:
            return None
        if value in {".", ".."} or "/" in value or "\\" in value:
            raise ValueError("'target_name' must be a single file name")
        if PurePosixPath(value).is_absolute() or PureWindowsPath(value).is_absolute():
            raise ValueError("'target_name' must not be absolute")
        return value


class ArtifactsConfig(StrictModel):
    globs: list[NonEmptyString] = Field(min_length=1)

    @field_validator("globs")
    @classmethod
    def validate_globs(cls, values: list[str]) -> list[str]:
        for value in values:
            posix_path = PurePosixPath(value)
            windows_path = PureWindowsPath(value)
            if posix_path.is_absolute() or windows_path.is_absolute() or windows_path.root:
                raise ValueError(f"artifact glob must be relative: {value!r}")
        return values


class DebugConfig(StrictModel):
    enabled: bool = False


class ConansnapConfig(StrictModel):
    version: int
    project: ProjectConfig
    output: NonEmptyString
    conan: ConanConfig
    conan_home: ConanHomeConfig
    external_tools: ExternalToolsConfig = Field(default_factory=ExternalToolsConfig)
    prerequisites: PrerequisitesConfig = Field(default_factory=PrerequisitesConfig)
    environment: dict[str, str] = Field(default_factory=dict)
    cleanup: CleanupConfig = Field(default_factory=CleanupConfig)
    generated_capture: list[GeneratedCaptureRule] = Field(default_factory=list)
    artifacts: ArtifactsConfig
    debug: DebugConfig = Field(default_factory=DebugConfig)

    @field_validator("version")
    @classmethod
    def validate_version(cls, value: int) -> int:
        if value != 1:
            raise ValueError("only configuration version 1 is supported")
        return value
