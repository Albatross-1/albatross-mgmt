"""등록된 Terraform 폴더에서 원본과 적용본을 선택한다."""

import json
from pathlib import Path
from uuid import UUID
from ..terraform_configurations import (
    DEFAULT,
    WORKTREE,
    AppliedConfiguration,
    ConfigurationChoice,
    TEAM_DEFAULTS_FILE,
    catalog_source,
    catalogue,
    configuration_modes,
    has_root_files,
)
from .contracts import ExecutionError


class ConfigurationSources:
    def configuration_root(self, plan_id: UUID) -> Path:
        return self.runtime / f"configuration-{plan_id}"

    def applied_configuration(self) -> AppliedConfiguration | None:
        try:
            return AppliedConfiguration.model_validate_json(self.applied_configuration_path.read_bytes())
        except FileNotFoundError:
            return None

    def active_configuration_root(self, active: AppliedConfiguration | None = None) -> Path | None:
        active = active or self.applied_configuration()
        if not active or active.configuration_id == DEFAULT:
            return None
        path = self.configuration_root(active.plan_id)
        if path.is_symlink() or not path.is_dir() or path.resolve() != path:
            raise ExecutionError("configuration_unavailable")
        return path

    @staticmethod
    def configuration_options(path: Path | None) -> dict:
        return {"configuration": path} if path is not None else {}

    def configurations(self):
        active = self.applied_configuration()
        names = self.configuration_catalog()
        worktree = self.worktree_source() is not None
        choices = [ConfigurationChoice(id=name, label=name) for name in names]
        if worktree:
            label = "연결한 Terraform 작업 폴더" if self.target.bound_vpc_id else "Git 작업 트리"
            choices.insert(0, ConfigurationChoice(id=WORKTREE, label=label))
        elif not choices and not self.target.configuration_id:
            choices.append(ConfigurationChoice(id=DEFAULT, label="기본 구성"))
        selected = next((name for name in (active.configuration_id if active else None, self.target.configuration_id)
                         if any(choice.id == name for choice in choices)), None)
        selected = selected or (choices[0].id if choices else self.target.configuration_id)
        return {"active_configuration_id": selected, "configurations": choices}

    def configuration_catalog(self):
        if self.target.bound_vpc_id:
            return {}
        catalog = catalogue()
        if self.target.terraform_only:
            name = self.target.configuration_id
            root = catalog.get(name)
            return {name: root} if root and "terraform" in configuration_modes(root) else {}
        mode = "existing" if self.target.vpc_id else "new"
        choices = {}
        for name, root in catalog.items():
            modes = configuration_modes(root)
            if mode in modes:
                choices[name] = root
            elif mode == "new" and "terraform" in modes and (
                not self.target.web_managed or name == self.target.configuration_id
            ):
                # Preserve pre-existing custom registrations and legacy runner roots.
                choices[name] = root
        return choices

    def worktree_source(self) -> Path | None:
        if self.target.bound_vpc_id:
            return self.root if has_root_files(self.root) else None
        if self.target.configuration_id:
            return None
        if directory := catalog_source():
            source = directory / self.target.stack_id
            if not source.is_symlink() and source.is_dir() and has_root_files(source):
                return source
        return None

    def resolve_configuration(self, name: str) -> Path | None:
        if self.target.terraform_only and name != self.target.configuration_id:
            raise ExecutionError("configuration_not_found")
        configurations = self.configuration_catalog()
        if name == DEFAULT and not (self.target.configuration_id or self.worktree_source() or configurations):
            return None
        if name == WORKTREE:
            source = self.worktree_source()
            if source is None:
                raise ExecutionError("configuration_unavailable")
            return source
        if path := configurations.get(name):
            return path
        raise ExecutionError("configuration_not_found")

    def checkout_inputs(self, destination: Path):
        files = {
            input_path.name for input_path in self.root.iterdir() if input_path.name.endswith((".tfvars", ".tfvars.json"))
        }
        # The team installer writes this registered input file. Keep local PEM inputs with the snapshot.
        inputs = self.root / "terraform.tfvars.json"
        values = json.loads(inputs.read_bytes()) if inputs.is_file() else {}
        if directory := values.get("lab_certificate_directory"):
            roles = ["alb", "vpn"] if values.get("client_vpn") else ["alb"]
            files.update(str(Path(directory) / f"{role}{suffix}") for role in roles
                         for suffix in (".crt", ".key", "-ca.crt"))
        for name in sorted(files):
            relative = Path(name)
            if relative.is_absolute() or ".." in relative.parts:
                raise ExecutionError("configuration_unavailable")
            source = self.root / relative
            if source.resolve(strict=True) != source or not source.is_file():
                raise ExecutionError("configuration_unavailable")
            target = destination / relative
            if name == TEAM_DEFAULTS_FILE and target.is_file() and not target.is_symlink():
                continue
            if target.exists() or target.is_symlink():
                raise ExecutionError("configuration_unavailable")
            target.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
            data = source.read_bytes()
            target.write_bytes(data)
            target.chmod(0o600)
