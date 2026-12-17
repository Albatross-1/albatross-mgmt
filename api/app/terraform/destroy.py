"""백업 보존 여부를 확인한 뒤 삭제 범위를 제한한다."""  # 인프라 삭제 모듈의 책임을 문서화한다

import json  # 인프라 삭제에 필요한 json 모듈을 불러온다
import tempfile  # 인프라 삭제에 필요한 tempfile 모듈을 불러온다
from pathlib import Path  # pathlib에서 Path을 가져온다
from typing import IO  # typing에서 IO를 가져온다
from ..deployment_console import DashboardConsole  # deployment_console에서 DashboardConsole를 가져온다
from ..terraform_backup_retention import RETAINED_BUCKET_VARIABLE, BackupRetention, backup_retention  # terraform_backup_retention에서 RETAINED_BUCKET_VARIABLE 등 3개 이름을 가져온다
from ..terraform_configurations import WORKTREE  # terraform_configurations에서 WORKTREE를 가져온다
from ..terraform_runs import TerraformRunDetail, TerraformRunStore  # terraform_runs에서 TerraformRunDetail, TerraformRunStore를 가져온다
from ..terraform_source_policy import EXTERNAL_VPC_RESOURCES  # terraform_source_policy에서 EXTERNAL_VPC_RESOURCES을 가져온다
from ..terraform_variables import DESIRED_COUNT, StateFingerprint  # terraform_variables에서 DESIRED_COUNT, StateFingerprint을 가져온다
from .persistent_plan import state_bucket
from .contracts import ExecutionError  # contracts에서 ExecutionError을 가져온다


class DestroyService:  # 인프라 삭제 관련 데이터와 동작을 DestroyService 클래스에 모은다
    def detach_backup_state(self, lock: IO[bytes], retention: BackupRetention, expected: StateFingerprint):  # 잠금, retention을 받아 인프라 삭제의 detach_backup_state 작업을 처리한다
        if self.verified_state() != expected:  # self.verified_state 값이 비교 기준과 일치하는지 확인한다
            raise ExecutionError("state_changed")  # 인프라 삭제 처리를 중단하고 state_changed 오류를 알린다
        path = self.root / "terraform.tfstate"  # 인프라 삭제의 경로를 정한다
        # The empty work directory has no provider/backend configuration. Only the registered local state is touched.
        environment = {key: self.environment[key] for key in (  # 실행 환경 값을 결정할 조건을 비교한다
            "PATH", "HOME", "TF_IN_AUTOMATION", "TF_INPUT", "TF_CLI_CONFIG_FILE", "TF_WORKSPACE",  # 경로를 detach_backup_state 처리에 사용한다
        )}  # detach_backup_state의 처리 범위를 닫는다
        environment["CHECKPOINT_DISABLE"] = "1"  # 실행 환경에 키별 값을 기록한다
        with tempfile.TemporaryDirectory(dir=self.runtime) as directory:  # 인프라 삭제 처리 후 자원을 정리할 수 있게 범위를 정한다
            command = (self.executable, "state", "rm", f"-state={path}", "-lock-timeout=0s",  # 인프라 삭제의 명령을 정한다
                       *sorted(retention.backup_addresses))  # sorted를 detach_backup_state 처리에 사용한다
            self.run_command(lock, "state", command, environment, Path(directory),  # 인프라 삭제에서 run_command를 호출한다
                             isolated=False, failure="backup_retention_failed", timeout=30, console=None)  # 인프라 삭제의 isolated를 정한다
        self.verified_state()  # 인프라 삭제에서 verified_state를 호출한다
        current = backup_retention(json.loads(path.read_bytes()), self.target.project, self.target.region)  # JSON을 해석해 현재를 얻는다
        if current.backup_addresses or current.other_addresses != retention.other_addresses:  # current.backup_addresses 값이 비교 기준과 일치하는지 확인한다
            raise ExecutionError("backup_retention_failed")  # 인프라 삭제 처리를 중단하고 backup_retention_failed 오류를 알린다

    def destroy(self, lock: IO[bytes], store: TerraformRunStore, run: TerraformRunDetail,  # 잠금, 저장소를 받아 인프라 삭제의 destroy 작업을 처리한다
                console: DashboardConsole | None, *, data_directory: Path) -> TerraformRunDetail:  # console 필드의 자료형을 지정한다
        from ..service_lifecycle import guard_terraform, terraform_state  # service_lifecycle에서 guard_terraform, terraform_state를 가져온다
        from ..terraform_destroy_backup import STARTED, prepare_destroy  # terraform_destroy_backup에서 STARTED, prepare_destroy를 가져온다
        from ..terraform_ecs_cleanup import queue_task_definitions  # terraform_ecs_cleanup에서 queue_task_definitions을 가져온다

        guard_terraform(self, destroy=True)  # 인프라 삭제에서 guard_terraform을 호출한다
        expected = terraform_state(self)  # terraform_state 호출 결과를 예상 값으로 사용한다
        path = self.root / "terraform.tfstate"  # 인프라 삭제의 경로를 정한다
        state = json.loads(path.read_bytes())  # JSON을 해석해 상태를 얻는다
        resources = state["resources"]  # 지정한 위치에서 리소스 목록을 읽는다
        if self.target.vpc_id and any(resource["mode"] == "managed" and resource["type"] in EXTERNAL_VPC_RESOURCES  # 인프라 삭제의 VPC 식별자 조건을 검사한다
                                     for resource in resources):  # 인프라 삭제에서 리소스를 하나씩 처리한다
            raise ExecutionError("external_vpc_protected")  # 인프라 삭제 처리를 중단하고 external_vpc_protected 오류를 알린다
        if self.target.terraform_only:  # self.target.terraform_only 조건에 따라 인프라 삭제 처리를 나눈다
            # No VPC ownership, backup detachment or external cleanup for a plain root.
            # Destroy with the applied snapshot, even if the source folder was removed.
            active = self.applied_configuration()  # applied_configuration 호출 결과를 활성 값으로 사용한다
            if not resources and not state.get("outputs"):  # 출력값 조건이 성립하지 않는 경우를 처리한다
                self.invalidate_configuration_plan()  # 인프라 삭제에서 invalidate_configuration_plan을 호출한다
                if console:  # console 조건에 따라 인프라 삭제 처리를 나눈다
                    console.append("log", stream="stdout", text="삭제 대상 없음")  # console에 항목을 추가한다
                return run  # 실행을 호출부에 반환한다
            if not active or active.configuration_id != self.target.configuration_id:  # 활성 값이 비교 기준과 일치하는지 확인한다
                raise ExecutionError("configuration_unavailable")  # 인프라 삭제 처리를 중단하고 configuration_unavailable 오류를 알린다
            configuration = self.active_configuration_root(active)  # active_configuration_root 호출 결과를 구성 값으로 사용한다
            if configuration is None:  # 구성 값이 있는지 확인한다
                raise ExecutionError("configuration_unavailable")  # 인프라 삭제 처리를 중단하고 configuration_unavailable 오류를 알린다
            self.prepare_isolated_root(lock, configuration, console=console)  # 인프라 삭제에서 prepare_isolated_root을 호출한다
            if terraform_state(self) != expected:  # Terraform 상태 값이 비교 기준과 일치하는지 확인한다
                raise ExecutionError("state_changed")  # 인프라 삭제 처리를 중단하고 state_changed 오류를 알린다
            self.invalidate_configuration_plan()  # 인프라 삭제에서 invalidate_configuration_plan을 호출한다
            self.destroy_resources(lock, console, path, configuration, (), self.configuration_options(configuration))  # 인프라 삭제에서 destroy_resources을 호출한다
            return run  # 실행을 호출부에 반환한다
        preserved = state_bucket(self) if self.target.web_managed else None
        retention = backup_retention(state, self.target.project, self.target.region)  # backup_retention 호출 결과를 retention 값으로 사용한다
        if retention.backup_addresses & retention.other_addresses:  # retention.backup_addresses 조건에 따라 인프라 삭제 처리를 나눈다
            # A deposed instance can share an address with a different object.
            raise ExecutionError("backup_retention_failed")  # 인프라 삭제 처리를 중단하고 backup_retention_failed 오류를 알린다
        has_deletions = bool(retention.other_addresses)  # 인프라 삭제의 has_deletions을 정한다
        active = None  # 활성 값이 아직 없음을 나타낸다
        configuration = None  # 구성 값이 아직 없음을 나타낸다
        command_options = {}  # 명령 옵션 항목을 모을 빈 공간을 준비한다
        backup_checked = False  # 백업 확인을 거짓으로 설정한다
        if has_deletions:  # has_deletions 조건에 따라 인프라 삭제 처리를 나눈다
            active = self.applied_configuration()  # applied_configuration 호출 결과를 활성 값으로 사용한다
            configuration = self.active_configuration_root(active)  # active_configuration_root 호출 결과를 구성 값으로 사용한다
            if configuration is None:  # 구성 값이 있는지 확인한다
                self.validate_registered_root()  # 인프라 삭제에서 validate_registered_root을 호출한다
                self.remove_legacy_account_guard(self.root)  # 인프라 삭제에서 remove_legacy_account_guard를 호출한다
                if self.plugin_cache.is_symlink():  # 심볼릭 링크를 통한 경로 변경을 검사한다
                    raise ExecutionError("configuration_init_failed")  # 인프라 삭제 처리를 중단하고 configuration_init_failed 오류를 알린다
                self.plugin_cache.mkdir(mode=0o700, exist_ok=True)  # 인프라 삭제에서 mkdir을 호출한다
                # A registered root can point at a provider cache visible only to host Terraform.
                command_options = {"data_directory": data_directory}  # 인프라 삭제의 명령 옵션을 정한다
                self.command(lock, "init", "-backend=false", "-input=false", "-lockfile=readonly", "-no-color",  # 인프라 삭제에서 command를 호출한다
                             failure="configuration_init_failed", console=console, **command_options)  # 인프라 삭제의 실패를 정한다
            else:  # 인프라 삭제에서 앞 조건에 해당하지 않는 경우를 처리한다
                self.prepare_isolated_root(lock, configuration, console=console)  # 인프라 삭제에서 prepare_isolated_root을 호출한다
                command_options = self.configuration_options(configuration)  # configuration_options 호출 결과를 명령 옵션 값으로 사용한다
            # 여기서 멈추면 state와 저장된 계획, AWS 리소스가 모두 그대로 남는다.
            run, backup_checked = prepare_destroy(self, store, run, state, retention,  # 실행, 백업 확인을 결과에서 나누어 받는다
                                                  active.retained_backup_bucket if active else None, console)  # 활성을 destroy 처리에 사용한다
            if backup_checked:  # 백업 확인 조건에 따라 인프라 삭제 처리를 나눈다
                guard_terraform(self, destroy=True)  # 인프라 삭제에서 guard_terraform을 호출한다
                if terraform_state(self) != expected:  # Terraform 상태 값이 비교 기준과 일치하는지 확인한다
                    raise ExecutionError("state_changed")  # 인프라 삭제 처리를 중단하고 state_changed 오류를 알린다
        self.invalidate_variable_plan()  # 인프라 삭제에서 invalidate_variable_plan을 호출한다
        self.invalidate_configuration_plan()  # 인프라 삭제에서 invalidate_configuration_plan을 호출한다
        if retention.backup_addresses:  # retention.backup_addresses 조건에 따라 인프라 삭제 처리를 나눈다
            self.detach_backup_state(lock, retention, expected)  # 인프라 삭제에서 detach_backup_state를 호출한다
        retained_buckets = set(retention.buckets)  # 인프라 삭제의 retained_buckets을 정한다
        if active and active.retained_backup_bucket:  # 활성 조건에 따라 인프라 삭제 처리를 나눈다
            retained = state.get("outputs", {}).get("retained_database_backup_bucket", {}).get("value")  # 출력값 항목을 읽어 retained 값으로 사용한다
            if retained == active.retained_backup_bucket:  # retained 값이 비교 기준과 일치하는지 확인한다
                retained_buckets.add(active.retained_backup_bucket)  # retained_buckets에 항목을 추가한다
        if preserved:
            retained_buckets.add(preserved)
        if retained_buckets:  # retained_buckets 조건에 따라 인프라 삭제 처리를 나눈다
            for bucket in sorted(retained_buckets):  # 인프라 삭제에서 버킷을 하나씩 처리한다
                run = self.update(store, run, "retain_backup", "running", "backup_bucket_retained", bucket,  # update 호출 결과를 실행 값으로 사용한다
                                  event_status="succeeded")  # 인프라 삭제의 이벤트 상태를 정한다
            if console:  # console 조건에 따라 인프라 삭제 처리를 나눈다
                console.append("log", stream="stdout", text="DB 백업 S3 보존")  # console에 항목을 추가한다
        if not has_deletions:  # has_deletions 조건이 성립하지 않는 경우를 처리한다
            if console:  # console 조건에 따라 인프라 삭제 처리를 나눈다
                console.append("log", stream="stdout", text="삭제 대상 없음")  # console에 항목을 추가한다
            return run  # 실행을 호출부에 반환한다
        cleanup_count = queue_task_definitions(self, run.run_id, resources)  # queue_task_definitions 호출 결과를 cleanup_count 값으로 사용한다
        variables = ()  # 인프라 삭제의 변수 목록을 정한다
        applied = self.applied_variables()  # applied_variables 호출 결과를 applied 값으로 사용한다
        if applied.plan_id and (configuration is None or active.configuration_id == WORKTREE):  # applied.plan_id 값이 있는지 확인한다
            variables = (f"-var={DESIRED_COUNT}={applied.values.ingress_desired_count}",)  # 인프라 삭제의 변수 목록을 정한다
        variables += self.scope_variables()  # 변수 목록을 destroy 처리에 사용한다
        if active and active.retained_backup_bucket:  # 활성 조건에 따라 인프라 삭제 처리를 나눈다
            variables += (f"-var={RETAINED_BUCKET_VARIABLE}={active.retained_backup_bucket}",)  # 변수 목록을 destroy 처리에 사용한다
        if backup_checked:  # 백업 확인 조건에 따라 인프라 삭제 처리를 나눈다
            run = self.update(store, run, "destroy", "running", STARTED)  # update 호출 결과를 실행 값으로 사용한다
        self.destroy_resources(lock, console, path, configuration, variables, command_options)  # 인프라 삭제에서 destroy_resources을 호출한다
        if console and cleanup_count:  # console 조건에 따라 인프라 삭제 처리를 나눈다
            console.append("log", stream="stdout",  # console에 항목을 추가한다
                           text=f"ECS cleanup: {cleanup_count} task definition revision(s) queued for separate cleanup.")  # 문자열을 현재 값에 맞춰 구성한다
        return run  # 실행을 호출부에 반환한다

    def destroy_resources(self, lock: IO[bytes], console: DashboardConsole | None, path: Path,  # 인프라 삭제에서 리소스 목록을 삭제한다
                          configuration: Path | None, variables: tuple[str, ...], command_options: dict):  # 구성 필드의 자료형을 지정한다
        self.command(lock, "destroy", "-auto-approve", "-input=false", "-lock-timeout=0s", "-no-color",  # 인프라 삭제에서 command를 호출한다
                     *self.state_option(configuration), *variables, failure="destroy_failed", timeout=None,  # self을 destroy_resources 처리에 사용한다
                     console=console, **command_options)  # 인프라 삭제의 console를 정한다
        self.verified_state()  # 인프라 삭제에서 verified_state를 호출한다
        remaining = json.loads(path.read_bytes())["resources"]  # JSON을 해석해 remaining을 얻는다
        if any(resource["mode"] == "managed" and resource["instances"] for resource in remaining):  # 인프라 삭제에서 항목 중 하나라도 조건을 만족하는지 확인한다
            raise ExecutionError("destroy_incomplete")  # 인프라 삭제 처리를 중단하고 destroy_incomplete 오류를 알린다
