"""등록된 Terraform 폴더에서 원본과 적용본을 선택한다."""  # 구성 원본 모듈의 책임을 문서화한다

import json  # 구성 원본에 필요한 json 모듈을 불러온다
from pathlib import Path  # pathlib에서 Path을 가져온다
from uuid import UUID  # uuid에서 UUID를 가져온다
from ..terraform_configurations import (  # terraform_configurations 모듈에서 구성 원본에 필요한 이름을 가져온다
    DEFAULT,  # 기본을 관련 항목에 포함한다
    PERSISTENT_DIRECTORY,
    WORKTREE,  # WORKTREE를 관련 항목에 포함한다
    AppliedConfiguration,  # AppliedConfiguration을 관련 항목에 포함한다
    ConfigurationChoice,  # ConfigurationChoice를 관련 항목에 포함한다
    TEAM_DEFAULTS_FILE,  # TEAM_DEFAULTS_FILE를 관련 항목에 포함한다
    catalog_source,  # 카탈로그 원본을 관련 항목에 포함한다
    catalogue,  # catalogue를 관련 항목에 포함한다
    configuration_modes,  # configuration_modes을 관련 항목에 포함한다
    initial_folders,  # 미구성 스택에서만 두 종류의 폴더를 함께 허용한다
    has_root_files,  # has_root_files을 관련 항목에 포함한다
)  # 구성 원본의 인수 구성을 마친다
from .contracts import ExecutionError  # contracts에서 ExecutionError을 가져온다


class ConfigurationSources:  # 구성 원본 관련 데이터와 동작을 ConfigurationSources 클래스에 모은다
    def configuration_root(self, plan_id: UUID) -> Path:  # 구성 원본의 configuration_root 결과를 Path 형식으로 반환한다
        return self.runtime / f"configuration-{plan_id}"  # 구성 원본 처리 결과를 호출부에 반환한다

    def applied_configuration(self) -> AppliedConfiguration | None:  # 구성 원본의 applied_configuration 결과를 AppliedConfiguration | None 형식으로 반환한다
        try:  # 구성 원본 작업 중 발생할 예외를 이 범위에서 처리한다
            return AppliedConfiguration.model_validate_json(self.applied_configuration_path.read_bytes())  # model_validate_json 호출 결과를 반환한다
        except FileNotFoundError:  # 구성 원본에서 FileNotFoundError을 받아 처리한다
            return None  # 구성 원본 결과가 없음을 반환한다

    def active_configuration_root(self, active: AppliedConfiguration | None = None) -> Path | None:  # 구성 원본의 active_configuration_root 결과를 Path | None 형식으로 반환한다
        active = active or self.applied_configuration()  # 활성 값을 결정할 조건을 비교한다
        if not active or active.configuration_id == DEFAULT:  # 활성 값이 비교 기준과 일치하는지 확인한다
            return None  # 구성 원본 결과가 없음을 반환한다
        path = self.configuration_root(active.plan_id)  # configuration_root 호출 결과를 경로 값으로 사용한다
        if path.is_symlink() or not path.is_dir() or path.resolve() != path:  # 심볼릭 링크를 통한 경로 변경을 검사한다
            raise ExecutionError("configuration_unavailable")  # 구성 원본 처리를 중단하고 configuration_unavailable 오류를 알린다
        return path  # 경로를 호출부에 반환한다

    @staticmethod  # 객체 상태를 참조하지 않고 호출할 수 있게 한다
    def configuration_options(path: Path | None) -> dict:  # 구성 원본의 configuration_options 결과를 dict 형식으로 반환한다
        return {"configuration": path} if path is not None else {}  # 구성 원본 처리 결과를 호출부에 반환한다

    def configurations(self):  # 구성 원본에서 configurations 작업을 처리한다
        if self.target.pending:  # 새 스택에는 이전에 적용한 구성이나 암묵적인 기본 폴더가 없다
            choices = [ConfigurationChoice(id=name, label=name) for name in initial_folders()]  # 사용자가 직접 고르게 한다
            return {"active_configuration_id": None, "configurations": choices}  # 목록의 첫 항목을 임의로 적용하지 않는다
        active = self.applied_configuration()  # applied_configuration 호출 결과를 활성 값으로 사용한다
        names = self.configuration_catalog()  # configuration_catalog 호출 결과를 이름 목록 값으로 사용한다
        worktree = self.worktree_source() is not None  # worktree 값을 결정할 조건을 비교한다
        choices = [ConfigurationChoice(id=name, label=name) for name in names]  # choices 값을 결정할 조건을 비교한다
        if worktree:  # worktree 조건에 따라 구성 원본 처리를 나눈다
            label = "연결한 Terraform 작업 폴더" if self.target.bound_vpc_id else "Git 작업 트리"  # 조건에 맞춰 라벨을 선택한다
            choices.insert(0, ConfigurationChoice(id=WORKTREE, label=label))  # 구성 원본에서 insert을 호출한다
        elif not choices and not self.target.configuration_id:  # choices 조건이 성립하지 않는 경우를 처리한다
            choices.append(ConfigurationChoice(id=DEFAULT, label="기본 구성"))  # choices에 항목을 추가한다
        selected = next((name for name in (active.configuration_id if active else None, self.target.configuration_id)  # 선택한 값을 결정할 조건을 비교한다
                         if any(choice.id == name for choice in choices)), None)  # 구성 원본에서 항목 중 하나라도 조건을 만족하는지 확인한다
        selected = selected or (choices[0].id if choices else self.target.configuration_id)  # 선택한 값을 결정할 조건을 비교한다
        return {"active_configuration_id": selected, "configurations": choices}  # 구성 원본 처리 결과를 호출부에 반환한다

    def configuration_catalog(self):  # 구성 원본에서 configuration_catalog 작업을 처리한다
        if self.target.bound_vpc_id:  # self.target.bound_vpc_id 조건에 따라 구성 원본 처리를 나눈다
            return {}  # 구성 원본 처리 결과를 호출부에 반환한다
        catalog = catalogue()  # catalogue 호출 결과를 카탈로그 값으로 사용한다
        if self.target.terraform_only:  # self.target.terraform_only 조건에 따라 구성 원본 처리를 나눈다
            name = self.target.configuration_id  # 구성 원본의 이름을 정한다
            root = catalog.get(name)  # get 호출 결과를 루트 값으로 사용한다
            return {name: root} if root and "terraform" in configuration_modes(root) else {}  # 구성 원본 처리 결과를 호출부에 반환한다
        mode = "existing" if self.target.vpc_id else "new"  # 조건에 맞춰 실행 모드를 선택한다
        choices = {}  # choices 항목을 모을 빈 공간을 준비한다
        for name, root in catalog.items():  # 구성 원본에서 name, root을 하나씩 처리한다
            modes = configuration_modes(root)  # configuration_modes 호출 결과를 modes 값으로 사용한다
            if mode in modes:  # 실행 모드 조건에 따라 구성 원본 처리를 나눈다
                choices[name] = root  # choices에 키별 값을 기록한다
            elif mode == "new" and "terraform" in modes and (  # 실행 모드 값이 비교 기준과 일치하는지 확인한다
                not self.target.web_managed or name == self.target.configuration_id  # 구성 원본 값과 기대값을 비교한다
            ):  # configuration_catalog의 인수 구성을 마친다
                # Preserve pre-existing custom registrations and legacy runner roots.
                choices[name] = root  # choices에 키별 값을 기록한다
        return choices  # choices을 호출부에 반환한다

    def worktree_source(self) -> Path | None:  # 구성 원본의 worktree_source 결과를 Path | None 형식으로 반환한다
        if self.target.bound_vpc_id:  # self.target.bound_vpc_id 조건에 따라 구성 원본 처리를 나눈다
            return self.root if has_root_files(self.root) else None  # 구성 원본 처리 결과를 호출부에 반환한다
        if self.target.configuration_id or self.target.stack_id == PERSISTENT_DIRECTORY:
            return None  # 구성 원본 결과가 없음을 반환한다
        if directory := catalog_source():  # 디렉터리 조건에 따라 구성 원본 처리를 나눈다
            source = directory / self.target.stack_id  # 구성 원본의 원본을 정한다
            if not source.is_symlink() and source.is_dir() and has_root_files(source):  # 심볼릭 링크를 통한 경로 변경을 검사한다
                return source  # 원본을 호출부에 반환한다
        return None  # 구성 원본 결과가 없음을 반환한다

    def resolve_configuration(self, name: str) -> Path | None:  # 구성 원본에서 구성을 확인한다
        if self.target.terraform_only and name != self.target.configuration_id:  # self.target.terraform_only 값이 비교 기준과 일치하는지 확인한다
            raise ExecutionError("configuration_not_found")  # 구성 원본 처리를 중단하고 configuration_not_found 오류를 알린다
        configurations = self.configuration_catalog()  # configuration_catalog 호출 결과를 configurations 값으로 사용한다
        if name == DEFAULT and not (self.target.configuration_id or self.worktree_source() or configurations):  # 이름 값이 비교 기준과 일치하는지 확인한다
            return None  # 구성 원본 결과가 없음을 반환한다
        if name == WORKTREE:  # 이름 값이 비교 기준과 일치하는지 확인한다
            source = self.worktree_source()  # worktree_source 호출 결과를 원본 값으로 사용한다
            if source is None:  # 원본 값이 있는지 확인한다
                raise ExecutionError("configuration_unavailable")  # 구성 원본 처리를 중단하고 configuration_unavailable 오류를 알린다
            return source  # 원본을 호출부에 반환한다
        if path := configurations.get(name):  # 경로 조건에 따라 구성 원본 처리를 나눈다
            return path  # 경로를 호출부에 반환한다
        raise ExecutionError("configuration_not_found")  # 구성 원본 처리를 중단하고 configuration_not_found 오류를 알린다

    def checkout_inputs(self, destination: Path):  # destination을 받아 구성 원본의 checkout_inputs 작업을 처리한다
        files = {  # 구성 원본의 파일 목록을 정한다
            input_path.name for input_path in self.root.iterdir() if input_path.name.endswith((".tfvars", ".tfvars.json"))  # 구성 원본의 각 항목을 조건에 맞춰 변환한다
        }  # checkout_inputs의 처리 범위를 닫는다
        # The team installer writes this registered input file. Keep local PEM inputs with the snapshot.
        inputs = self.root / "terraform.tfvars.json"  # 구성 원본의 입력값을 정한다
        values = json.loads(inputs.read_bytes()) if inputs.is_file() else {}  # JSON을 해석해 값 목록을 얻는다
        if directory := values.get("lab_certificate_directory"):  # lab_certificate_directory 조건에 따라 구성 원본 처리를 나눈다
            roles = ["alb", "vpn"] if values.get("client_vpn") else ["alb"]  # ALB 항목을 읽어 역할 목록 값으로 사용한다
            files.update(str(Path(directory) / f"{role}{suffix}") for role in roles  # 파일 목록을 갱신한다
                         for suffix in (".crt", ".key", "-ca.crt"))  # 구성 원본에서 접미사를 하나씩 처리한다
        for name in sorted(files):  # 구성 원본에서 이름을 하나씩 처리한다
            relative = Path(name)  # Path 호출 결과를 relative 값으로 사용한다
            if relative.is_absolute() or ".." in relative.parts:  # relative.is_absolute 조건에 따라 구성 원본 처리를 나눈다
                raise ExecutionError("configuration_unavailable")  # 구성 원본 처리를 중단하고 configuration_unavailable 오류를 알린다
            source = self.root / relative  # 구성 원본의 원본을 정한다
            if source.resolve(strict=True) != source or not source.is_file():  # source.resolve 값이 비교 기준과 일치하는지 확인한다
                raise ExecutionError("configuration_unavailable")  # 구성 원본 처리를 중단하고 configuration_unavailable 오류를 알린다
            target = destination / relative  # 구성 원본의 대상을 정한다
            if name == TEAM_DEFAULTS_FILE and target.is_file() and not target.is_symlink():  # 심볼릭 링크를 통한 경로 변경을 검사한다
                continue  # 현재 항목을 건너뛰고 다음 항목을 검사한다
            if target.exists() or target.is_symlink():  # 심볼릭 링크를 통한 경로 변경을 검사한다
                raise ExecutionError("configuration_unavailable")  # 구성 원본 처리를 중단하고 configuration_unavailable 오류를 알린다
            target.parent.mkdir(mode=0o700, parents=True, exist_ok=True)  # 구성 원본에서 mkdir을 호출한다
            data = source.read_bytes()  # read_bytes 호출 결과를 데이터 값으로 사용한다
            target.write_bytes(data)  # 구성 원본에서 write_bytes을 호출한다
            target.chmod(0o600)  # 구성 원본에서 chmod를 호출한다
