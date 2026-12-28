import hashlib
from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class NodeKey:
    reference: str
    package_id: str | None
    context: str

    @classmethod
    def from_context(cls, node: "NodeContext") -> "NodeKey":
        return cls(node.reference, node.package_id, node.context)


@dataclass(frozen=True)
class NodeContext:
    reference: str
    package_id: str | None
    context: str
    recipe_folder: str | None
    source_folder: str | None
    build_folder: str | None
    generators_folder: str | None
    package_folder: str | None
    consumer: bool = False

    @property
    def key(self) -> NodeKey:
        return NodeKey.from_context(self)

    @property
    def stable_id(self) -> str:
        if self.consumer:
            return "main"
        identity = "\0".join([self.reference, self.package_id or "", self.context])
        digest = hashlib.sha256(identity.encode("utf-8")).hexdigest()[:20]
        return f"node-{digest}"

    @property
    def identity(self) -> tuple[str, str | None, str, bool]:
        return self.reference, self.package_id, self.context, self.consumer

    @classmethod
    def from_conanfile(cls, conanfile: Any) -> "NodeContext":
        node = getattr(conanfile, "_conan_node", None)
        reference = str(getattr(conanfile, "display_name", ""))
        package_id: str | None = None
        context = ""
        if node is not None:
            reference_object = conanfile.ref
            repr_notime = getattr(reference_object, "repr_notime", None)
            reference = repr_notime() if callable(repr_notime) else str(reference_object)
            package_reference = conanfile.pref
            raw_package_id = getattr(package_reference, "package_id", None)
            package_id = str(raw_package_id) if raw_package_id is not None else None
            context = str(conanfile.context)

        def folder(name: str) -> str | None:
            value = getattr(conanfile, name, None)
            return str(value) if value is not None else None

        return cls(
            reference=reference,
            package_id=package_id,
            context=context,
            recipe_folder=folder("recipe_folder"),
            source_folder=folder("source_folder"),
            build_folder=folder("build_folder"),
            generators_folder=folder("generators_folder"),
            package_folder=folder("package_folder"),
            consumer=bool(getattr(conanfile, "_conan_is_consumer", False)),
        )
