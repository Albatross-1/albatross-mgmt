"""일반 Terraform의 HTTP 등록과 승인. 실제 실행은 임시 state의 내장 terraform_data만 사용한다."""

import json
import os
import shutil
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase, skipUnless
from unittest.mock import patch
from uuid import uuid4

from fastapi import BackgroundTasks, HTTPException  # 승인 직후 예약 목록과 요청 거절 사유를 검사한다
from fastapi.testclient import TestClient

from app.main import app
from app.stack_state import web_rows
from app.stacks import selected_stack
from app.terraform_api import CONFIGURATION_APPROVAL, schedule_run  # 실행기를 시작하지 않고 승인 접수만 검증한다
from app.terraform_configurations import configuration_modes, snapshot_source, validate_sandbox_root
from app.terraform_execution import ExecutionError, TerraformExecutor, load_runner
from app.terraform_source_policy import UnsupportedSource
from tests import isolate_management_endpoint, start_terraform_sandbox
from tests.test_terraform_configurations import History

ORIGIN = "http://127.0.0.1:18084"
REGION = "ap-northeast-2"
HEADERS = {"Origin": ORIGIN, "X-Albatross-Terraform": "1", "Sec-Fetch-Site": "same-origin"}


class FolderStackTests(TestCase):
    def setUp(self):
        isolate_management_endpoint(self)
        self.root = Path(self.enterContext(TemporaryDirectory())).resolve()
        self.catalog = self.root / "catalog"
        self.folder = self.catalog / "example-folder"
        self.folder.mkdir(parents=True)
        (self.folder / "main.tf").write_text(
            'variable "label" { type = string }\nresource "terraform_data" "sample" { input = var.label }\n'
        )
        (self.folder / "team.auto.tfvars").write_text('label = "from-input"\n')
        (self.folder / "terraform.tfstate").write_text("outside state")
        for name, modes in [("other", None), ("team", ["new"]), ("vpc", ["existing"])]:
            path = self.catalog / name
            path.mkdir()
            (path / "main.tf.json").write_text("{}")
            if modes:
                (path / "albatross-stack.json").write_text(json.dumps({"vpc_modes": modes}))
        self.workspace = self.root / "terraform"
        self.workspace.mkdir()
        (self.root / "runtime").mkdir()
        seed = self.root / "seed.json"
        seed.write_text('{"stacks": [], "default_stack_id": null}')
        self.enterContext(patch.dict(os.environ, {
            "PATH": os.environ["PATH"], "HOME": str(self.root), "MGMT_ENV": "prod",
            "MGMT_AUTH_ORIGIN": ORIGIN, "MGMT_TERRAFORM_ORIGIN": ORIGIN,
            "MGMT_TERRAFORM_CONFIGURATIONS_DIR": str(self.catalog),
            "MGMT_WEB_STACKS_FILE": str(self.workspace / "web-stacks.json"),
            "MGMT_STACKS_FILE": str(seed), "MGMT_TERRAFORM_RUN_DIR": str(self.root / "runtime"),
            "MGMT_DB_DSN": "test", "AWS_EC2_METADATA_DISABLED": "true",
        }, clear=True))
        self.enterContext(patch("app.main.vpc_regions", side_effect=AssertionError("no EC2 region lookup")))
        self.enterContext(patch("app.main.stack_vpc", side_effect=AssertionError("no VPC discovery")))
        self.history = History()
        self.enterContext(patch("app.terraform_api.TerraformRunStore", return_value=self.history))
        self.client = TestClient(app, base_url=ORIGIN, headers=HEADERS)
        self.fields = dict(display_name="Dynamo", region=REGION, vpc_mode="terraform",
                           configuration_id=self.folder.name)

    def register(self):
        response = self.client.post("/api/stacks", json=self.fields)
        self.assertEqual(response.status_code, 201, response.text)
        return response.json()["stack_id"]

    def new_stack(self):  # 새 UI가 보내는 두 필드만으로 등록한다
        response = self.client.post("/api/stacks", json={"display_name": "개발", "region": "us-west-2"})  # 기본 리전과 다르게 지정한다
        self.assertEqual(response.status_code, 201, response.text)  # 별도 폴더나 AWS 연결 없이 등록한다
        item = response.json()  # 자동 생성한 ID와 미구성 상태를 확인한다
        self.assertEqual((item["vpc_mode"], item["configuration_id"], item["region"]), ("pending", None, "us-west-2"))  # 구성은 나중에 정한다
        self.assertTrue(item["terraform_available"])  # 첫 계획을 열 수 있어야 한다
        return item["stack_id"]  # 이후 요청은 같은 ID를 사용한다

    def test_root_creation_is_exclusive_and_confined_to_the_pending_catalog(self):
        self.enterContext(patch("app.terraform_execution.shutil.which", return_value="/bin/false"))
        self.enterContext(patch.object(TerraformExecutor, "command", side_effect=AssertionError("CLI 실행 금지")))
        stack = self.new_stack()
        endpoint = f"/api/stacks/{stack}/terraform/source"
        body = {"configuration_id": "demo-v1"}
        self.assertEqual(self.client.post(endpoint, json=body, headers={"Origin": "https://other.invalid"}).status_code, 403)
        self.assertEqual(self.client.post(f"/api/stacks/{self.register()}/terraform/source", json=body).status_code, 409)
        with load_runner(selected_stack(stack), allow_pending=True).reserve():
            self.assertEqual(self.client.post(endpoint, json=body).status_code, 409)
        for name in ["../outside", "my/test", ".git", "", "a" * 65, "/tmp", "bad\n"]:
            self.assertEqual(self.client.post(endpoint, json={"configuration_id": name}).status_code, 422, name)
        for name in ["persistent", "DEFAULT", "worktree", "PERSISTENT", "secrets", "vault", "foo.tfstate", "end."]:
            self.assertEqual(self.client.post(endpoint, json={"configuration_id": name}).status_code, 400, name)
        self.assertEqual(self.client.post(endpoint, json={**body, "content": "resource"}).status_code, 422)
        (self.catalog / "alias").symlink_to(self.root)
        (self.catalog / "blank").mkdir()
        (self.catalog / "plain").touch()
        for name in ["alias", "blank", "plain", "team", self.folder.name]:
            result = self.client.post(endpoint, json={"configuration_id": name})
            self.assertEqual(result.status_code, 409, result.text)
        self.assertFalse((self.root / "main.tf").exists())
        self.assertFalse((self.catalog / "blank/main.tf").exists())
        self.assertFalse((self.catalog / "demo-v1").exists())
        for failures in [[PermissionError()], [None, PermissionError()]]:
            with patch("app.terraform_source_api.inherit_owner", side_effect=failures):
                self.assertEqual(self.client.post(endpoint, json=body).status_code, 503)
            self.assertFalse((self.catalog / "demo-v1").exists())
        with patch.dict(os.environ, {"MGMT_TERRAFORM_CONFIGURATIONS_DIR": str(self.catalog / "alias")}):
            self.assertEqual(self.client.post(endpoint, json=body).status_code, 503)

    def test_empty_catalog_accepts_first_folder_and_preserves_files_and_state(self):
        self.enterContext(patch("app.terraform_execution.shutil.which", return_value="/bin/false"))
        self.enterContext(patch.object(TerraformExecutor, "command", side_effect=AssertionError("CLI 실행 금지")))
        stack = self.new_stack()
        catalog = self.root / "empty"
        catalog.mkdir()
        self.enterContext(patch.dict(os.environ, {"MGMT_TERRAFORM_CONFIGURATIONS_DIR": str(catalog)}))
        api = f"/api/stacks/{stack}/terraform"
        state = self.workspace / stack / "terraform.tfstate"
        before = state.read_bytes()
        body = {"configuration_id": "test11_dynamoDB"}
        self.assertEqual(self.client.get(api + "/configurations").json()["configurations"], [])
        created = self.client.post(api + "/source", json=body)
        self.assertEqual(created.status_code, 201, created.text)
        self.assertEqual(created.json(), {"id": "test11_dynamoDB", "label": "test11_dynamoDB"})
        self.assertEqual(self.client.get(api + "/configurations").json(), {
            "configurations": [created.json()], "active_configuration_id": None})
        doc = self.client.get(api + "/source", params=body).json()
        self.assertTrue(doc["writable"])
        self.assertEqual(doc["files"], [{"path": "main.tf", "content": "", "editable": True}])
        for path in ["main.tf", "outputs.tf"]:
            entry = dict(**body, path=path, content="# 변경 보존", create=path != "main.tf")
            self.assertEqual(self.client.put(api + "/source", json=entry).status_code, 200)
        self.assertEqual(self.client.post(api + "/source", json=body).status_code, 409)
        self.assertEqual((catalog / "test11_dynamoDB/main.tf").read_text(), "# 변경 보존")
        self.assertIsNone(selected_stack(stack).configuration_id)
        self.assertEqual(state.read_bytes(), before)

    @skipUnless(sys.platform == "linux" and shutil.which("terraform"), "Linux and Terraform required")
    def test_new_source_files_plan_without_binding_or_applying(self):
        start_terraform_sandbox(self, self.root)
        self.enterContext(patch.object(TerraformExecutor, "aws_session", side_effect=AssertionError("AWS 금지")))
        stack = self.new_stack()
        state = self.workspace / stack / "terraform.tfstate"
        before = state.read_bytes()
        api = f"/api/stacks/{stack}/terraform"
        body = {"configuration_id": "web-folder"}
        self.assertEqual(self.client.post(api + "/source", json=body).status_code, 201)
        for path, content in [("main.tf", 'resource "terraform_data" "demo" { input = local.label }'),
                              ("locals.tf", 'locals { label = "test" }')]:
            reply = self.client.put(api + "/source", json=dict(**body, path=path, content=content, create=path != "main.tf"))
            self.assertEqual(reply.status_code, 200, reply.text)
        plans = api + "/configuration-plans"
        response = self.client.post(plans, json=body)
        self.assertEqual(response.status_code, 202, response.text)
        preview = self.client.get(plans + "/" + response.json()["plan_id"]).json()
        self.assertEqual(preview["status"], "ready", preview)
        self.assertEqual([item["address"] for item in preview["changes"]], ["terraform_data.demo"])
        self.assertIsNone(selected_stack(stack).configuration_id)
        self.assertEqual(state.read_bytes(), before)

    @skipUnless(sys.platform == "linux" and shutil.which("terraform"), "Linux and Terraform required")
    def test_source_editor_keeps_empty_folders_and_updates_the_generic_checkout(self):
        stack = self.register()
        url = f"/api/stacks/{stack}/terraform/source"
        state = self.workspace / stack / "terraform.tfstate"
        before = state.read_bytes()
        body = dict(configuration_id=self.folder.name, kind="directory", content="", create=True)
        for path in ("scripts", "scripts/setup"):
            result = self.client.put(url, json={**body, "path": path})
            self.assertEqual(result.status_code, 200, result.text)
            self.assertIn(path, result.json()["directories"])
        self.assertEqual(self.client.get(url).json()["directories"], ["scripts", "scripts/setup"])
        self.assertEqual(self.client.put(url, json={**body, "path": "scripts"}).status_code, 409)
        self.assertEqual(self.client.put(url, json={**body, "path": "gone/sub"}).status_code, 404)
        self.assertEqual(self.client.put(url, json={**body, "path": "scripts", "create": False}).status_code, 400)
        self.assertEqual(self.client.put(url, json={**body, "path": "scripts", "content": "x"}).status_code, 400)
        entry = dict(configuration_id=self.folder.name, path="scripts/setup/init.sh", content="echo first", create=True)
        self.assertEqual(self.client.put(url, json=entry).status_code, 200)
        self.assertEqual(self.client.put(url, json=entry).status_code, 409)
        file = self.folder / entry["path"]
        file.chmod(0o755)
        entry.update(content="echo updated", create=False)
        self.assertEqual(self.client.put(url, json=entry).status_code, 200)
        self.assertTrue(os.access(file, os.X_OK))
        self.assertEqual(file.read_text(), "echo updated")
        self.assertEqual([item["path"] for item in self.client.get(url).json()["files"]], ["main.tf", entry["path"]])
        self.assertEqual(state.read_bytes(), before)
        self.assertEqual(self.client.put(url, json={**entry, "configuration_id": "team"}).status_code, 404)
        self.assertEqual(self.client.put(url, json=entry, headers={"Origin": "http://other.invalid"}).status_code, 403)
        with load_runner(selected_stack(stack)).reserve():
            self.assertEqual(self.client.put(url, json=entry).status_code, 409)

    @skipUnless(sys.platform == "linux" and shutil.which("terraform"), "Linux and Terraform required")
    def test_pending_editor_uses_only_first_plan_choices_and_never_binds_a_stack(self):
        stack = self.new_stack()
        url = f"/api/stacks/{stack}/terraform/source"
        state = (self.workspace / stack / "terraform.tfstate").read_bytes()
        for name in ("team", self.folder.name):
            query = {"configuration_id": name}
            self.assertEqual(self.client.get(url, params=query).status_code, 200)
            response = self.client.put(url, json={**query, "path": "boot", "create": True, "kind": "directory", "content": ""})
            self.assertEqual(response.status_code, 200, response.text)
            entry = {**query, "path": "boot/init.sh.tftpl", "create": True, "content": "echo ok"}
            self.assertEqual(self.client.put(url, json=entry).status_code, 200)
            self.assertEqual((self.catalog / name / entry["path"]).read_text(), "echo ok")
            self.assertNotIn("albatross-stack.json", self.client.get(url, params=query).text)
        self.assertEqual(self.client.get(url, params={"configuration_id": "vpc"}).status_code, 404)
        self.assertEqual(self.client.get(url).status_code, 404)
        self.assertEqual(selected_stack(stack).vpc_mode, "pending")
        self.assertEqual((self.workspace / stack / "terraform.tfstate").read_bytes(), state)

    @skipUnless(sys.platform == "linux" and shutil.which("terraform"), "Linux and Terraform required")
    def test_protected_source_is_excluded_from_reads_creates_and_overwrites(self):
        url = f"/api/stacks/{self.register()}/terraform/source"
        entry = {"configuration_id": self.folder.name, "content": "safe", "create": True}
        for name in [".terraform", "secrets", "credentials", ".pki", "vault", "keys"]:
            (self.folder / name).mkdir()
            (self.folder / name / "hidden.tf").write_text("never expose")
        for name in ["dev.auto.tfvars.json", "terraform.tfstate.json", "prod.tfplan.json", "secrets.yml", "id_rsa.conf",
                     "test.pem.json", "api_key.ini", "kubeconfig.yaml", ".env.json", "project.multipass", "tls.p12", "data.dump", "main.tf.bak"]:
            (self.folder / name).write_text("never expose")
        (self.folder / "settings.json").write_text('{"password":"never expose"}')
        (self.folder / "dump.yaml").write_text("-----BEGIN PRIVATE KEY-----")
        (self.folder / "blob.json").write_bytes(b"binary\x00data")
        (self.folder / "bad.ini").write_bytes(b"\xff")
        (self.folder / "big.conf").write_bytes(b"a" * 262145)
        (self.folder / "outside").symlink_to(self.catalog / "other", target_is_directory=True)
        (self.folder / "link.tf").symlink_to(self.catalog / "other" / "main.tf.json")
        os.link(self.catalog / "team" / "main.tf.json", self.folder / "hard.tf")
        before = self.client.get(url)
        self.assertEqual(before.status_code, 200)
        self.assertEqual(before.json()["directories"], [])
        self.assertEqual([item["path"] for item in before.json()["files"]], ["main.tf"])
        for path in ["secrets/a.tf", "modules/../a.tf", ".git/push.sh", "x.tfvars.json", "logs.tfplan.json",
                     "albatross-stack.json", "a.pem", "vault.yml", "outside/file.tf", "link.tf", "hard.tf"]:
            for create in (False, True):
                result = self.client.put(url, json={**entry, "path": path, "create": create})
                self.assertIn(result.status_code, [400, 404, 409], (path, result.text))
        self.assertFalse((self.catalog / "other/file.tf").exists())
        self.assertEqual(self.client.put(url, json={**entry, "path": "settings.json", "create": False}).status_code, 404)
        self.assertEqual(self.client.put(url, json={**entry, "path": "outside/nested", "kind": "directory", "content": ""}).status_code, 400)
        for text in ['variable "db_password" { default = "never-expose" }', "token: never-expose", "-----BEGIN RSA PRIVATE KEY-----", '{"serial":1,"lineage":"id"}', "x\\y\x00"]:
            result = self.client.put(url, json={**entry, "path": "hidden.json", "content": text})
            self.assertEqual(result.status_code, 400)
            self.assertNotIn("never-expose", result.text)
        self.assertFalse((self.folder / "hidden.json").exists())
        self.assertEqual(self.client.get(url).json(), before.json())

    @skipUnless(sys.platform == "linux" and shutil.which("terraform"), "Linux and Terraform required")  # 운영과 같은 상태 잠금을 사용한다
    def test_pending_registration_and_safety(self):  # 새 등록이 이전 스택의 구성이나 상태를 바꾸지 않는지 확인한다
        old = self.register()  # 기존 방식으로 폴더를 지정한 스택이다
        previous = self.workspace / old / "terraform.tfstate"  # 이전 상태의 원본을 저장한다
        original = previous.read_bytes()  # 직렬화 차이까지 비교한다
        stack = self.new_stack()  # 같은 환경에 미구성 스택을 추가한다
        route = f"/api/stacks/{stack}/terraform/"  # 새 스택 전용 요청 경로다
        for extra in ({"configuration_id": self.folder.name}, {"vpc_id": "vpc-01234567"}):  # 미구성 요청에 연결 정보를 섞지 않는다
            body = {"display_name": "오류", "region": REGION, **extra}  # 명시적으로 연결 방식을 지정한 이전 API와 구분한다
            self.assertEqual(self.client.post("/api/stacks", json=body).status_code, 422)  # 잘못된 요청을 거절한다
        status = self.client.get(route + "execution").json()  # 구성 버튼은 사용할 수 있다
        self.assertTrue(status["enabled"])  # 새 스택에서 계획 조회를 허용한다
        self.assertFalse(status["destroy_allowed"])  # 첫 승인 전에는 삭제할 구성이 없다
        choices = self.client.get(route + "configurations").json()  # 인프라 구성에서 폴더를 조회한다
        self.assertIsNone(choices["active_configuration_id"])  # 첫 폴더가 임의 선택되지 않는다
        self.assertEqual({c["id"] for c in choices["configurations"]}, {"example-folder", "other", "team"})  # 기존 VPC 전용 폴더를 뺀다
        with patch.object(TerraformExecutor, "command", side_effect=AssertionError("실행 금지")):  # CLI에 도달하는 요청은 실패로 본다
            for action, data in (("destroy", {}), ("apply", {"request_id": str(uuid4())})):  # 승인을 우회하는 요청을 확인한다
                result = self.client.post(route + action, json=data)  # 임시 저장소에서 차단 여부만 검사한다
                self.assertEqual(result.status_code, 409, result.text)  # 직접 실행을 차단한다
            for folder in ("vpc", "default", "worktree", "missing"):  # 목록 밖의 폴더와 내부 별칭은 금지한다
                result = self.client.post(route + "configuration-plans", json={"configuration_id": folder})  # 임의 입력을 검증한다
                self.assertEqual(result.status_code, 404, result.text)  # 승인 전에는 올바른 폴더만 고를 수 있다
        self.assertEqual(previous.read_bytes(), original)  # 기존 스택의 상태는 그대로다
        self.assertEqual(selected_stack(old).configuration_id, self.folder.name)  # 기존 폴더도 유지된다
        self.assertNotEqual(selected_stack(old).terraform_lineage, selected_stack(stack).terraform_lineage)  # 상태 계보가 겹치지 않는다
        current = self.workspace / stack / "terraform.tfstate"  # 미구성 스택의 빈 상태다
        current.write_text(json.dumps(json.loads(current.read_bytes()) | {"serial": 1}))  # 외부 상태 변경을 재현한다
        self.assertFalse(self.client.get(route + "execution").json()["enabled"])  # 빈 상태가 아니면 연결을 중단한다

    @skipUnless(sys.platform == "linux" and shutil.which("terraform"), "Linux and Terraform required")  # 실제 Plan은 격리해서 검증한다
    def test_choose_again_before_approval_and_pass_selected_region(self):  # 동일한 ID로 서로 다른 종류의 폴더를 계획한다
        start_terraform_sandbox(self, self.root)  # 외부 AWS 자격 증명 없이 테스트 전용 소켓을 쓴다
        self.enterContext(patch("app.service_lifecycle.service_store", return_value=None))  # 운영 배포 저장소에 접근하지 않는다
        self.enterContext(patch("app.service_lifecycle.demo_active", return_value=False))  # 모의 장애 저장소도 격리한다
        self.enterContext(patch.dict(os.environ, AWS_REGION=REGION, AWS_DEFAULT_REGION=REGION))  # VM 기본값은 서울로 둔다
        stack = self.new_stack()  # 스택 리전은 미국 서부로 지정했다
        path = self.workspace / stack / "terraform.tfstate"  # 첫 등록 상태를 보존한다
        original = path.read_bytes()  # 계획 후 바이트 단위로 대조한다
        plans = f"/api/stacks/{stack}/terraform/configuration-plans"  # 실제 웹의 계획 요청을 사용한다
        (self.catalog / "team" / "main.tf.json").write_text(json.dumps({  # 관리형 폴더의 변수 전달을 검증한다
            "variable": {"project": {}, "aws_region": {}},  # 관리 구성이 요구하는 스택별 변수다
            "resource": {"terraform_data": {"sample": {"input": "${var.aws_region}"}}},  # 외부 공급자 없이 변경 한 건을 만든다
        }))  # 임시 카탈로그 안에만 기록한다
        original_command = TerraformExecutor.sandbox_command  # 실행 환경을 검사한 뒤 원래 명령을 그대로 사용한다
        observed = []  # 실제 계획에 전달된 값만 검증한다

        def capture(executor, context, lock, args, configuration):  # 시스템 호출 직전 전달값을 확인한다
            self.assertIn(args[0], {"init", "plan", "show"})  # 적용이나 삭제는 실행할 수 없다
            command, env, output = original_command(executor, context, lock, args, configuration)  # 표준 실행기를 호출한다
            if args[0] == "plan":  # 계획에 적용한 리전과 변수 전달을 비교한다
                observed.append((env["AWS_REGION"], env["AWS_DEFAULT_REGION"], env.get("TF_VAR_aws_region"),  # 일반 구성에는 AWS 환경변수만 넘긴다
                                 "-var=aws_region=us-west-2" in args))  # 관리 구성에서만 명령줄 변수도 덮어쓴다
            return command, env, output  # 명령을 변경하지 않는다

        self.enterContext(patch.object(TerraformExecutor, "sandbox_command", capture))  # 운영 실행기 대신 테스트 소켓에서만 실행한다
        for name in (self.folder.name, "team"):  # 일반 폴더를 검토한 뒤 관리형 폴더로 다시 계획한다
            response = self.client.post(plans, json={"configuration_id": name})  # 계획 생성만 요청한다
            self.assertEqual(response.status_code, 202, response.text)  # 계획 접수를 확인한다
            preview = self.client.get(plans + "/" + response.json()["plan_id"]).json()  # 완료된 계획을 읽는다
            self.assertEqual((preview["status"], preview["configuration_id"]), ("ready", name), preview)  # 선택한 폴더의 결과만 받는다
            self.assertEqual(preview["changes"][0]["actions"], ["create"])  # 실제 생성 없이 예상 변경을 확인한다
            self.assertEqual(path.read_bytes(), original)  # 계획으로 state가 바뀌면 안 된다
            self.assertIsNone(selected_stack(stack).configuration_id)  # 계획 취소나 재선택이 가능해야 한다
        region = "us-west-2"  # 스택에 저장한 리전이다
        self.assertEqual(observed, [(region, region, None, False), (region, region, region, True)])  # 두 종류의 전달 차이를 확인한다
        self.assertEqual(os.environ["AWS_REGION"], REGION)  # 관리 VM의 기본값은 유지한다

    @skipUnless(sys.platform == "linux", "Requires a Linux state lock")  # 저장소 잠금을 임시 디렉터리에서 검증한다
    def test_first_binding_requires_a_valid_snapshot_and_record(self):  # Terraform을 호출하지 않는 등록부 단위 테스트다
        self.enterContext(patch("app.terraform_execution.shutil.which", return_value="/bin/false"))  # 실행 바이너리와 분리한다
        self.enterContext(patch.object(TerraformExecutor, "command", side_effect=AssertionError("CLI 금지")))  # 외부 프로세스를 차단한다
        self.enterContext(patch("app.service_lifecycle.service_store", return_value=None))  # 운영 저장소에 접근하지 않는다
        self.enterContext(patch("app.service_lifecycle.demo_active", return_value=False))  # 진행 중인 작업이 없는 조건이다
        for name, mode in ((self.folder.name, "terraform"), ("team", "new")):  # 두 종류 모두 확인한다
            stack = self.new_stack()  # 선택 전 상태의 스택을 등록한다
            runner = load_runner(selected_stack(stack), allow_pending=True)  # 첫 계획을 만드는 실행기다
            candidate = runner.for_first_folder(name)  # 등록부를 쓰지 않고 검토 대상만 정한다
            plan_id = uuid4()  # 독립적인 가짜 계획 ID를 발급한다
            stored = candidate.open_configuration_draft(name, plan_id)  # 빈 상태의 지문을 얻는다
            stored.preview.status = "ready"  # 격리 검증을 마친 계획을 가정한다
            stored.preview.expires_at = candidate.plan_expires_at()  # 유효 기간 안에서만 예약을 허용한다
            stored.isolated = True  # 임시 디렉터리만 사용한다
            stored.initial_mode = "new" if mode == "terraform" else "terraform"  # 먼저 폴더 유형이 바뀐 사례를 만든다
            candidate.configuration_plan.write_bytes(b"stub")  # 실제 적용 가능한 바이너리를 만들지 않는다
            candidate.write_configuration_plan(stored)  # 메타데이터를 저장한다
            tasks = BackgroundTasks()  # 예약만 관찰하고 실행하지 않는다

            def enqueue():  # 테스트용 이력과 임시 경로에만 접근한다
                return schedule_run(runner, self.history, plan_id, "apply", tasks, approval=CONFIGURATION_APPROVAL)  # 관리 API의 예약 로직을 검사한다

            with self.assertRaises(HTTPException) as changed:  # 다른 모드로 만든 계획은 거절한다
                enqueue()  # 잘못된 계획의 연결을 시도한다
            self.assertEqual(changed.exception.detail["code"], "configuration_changed")  # 폴더 유형 검사를 확인한다
            stored.initial_mode = mode  # 올바른 계획으로 다시 준비한다
            candidate.write_configuration_plan(stored)  # 수정을 임시 저장소에 한정한다
            with patch.object(self.history, "record", side_effect=ValueError), self.assertRaises(HTTPException):  # 접수 실패를 가정한다
                enqueue()  # 등록부 변경이 남아 있으면 안 된다
            self.assertIsNone(selected_stack(stack).configuration_id)  # 실패 후 폴더 재선택이 가능해야 한다
            self.assertFalse(tasks.tasks)  # 앞선 두 실패는 작업을 예약하지 않는다
            run = enqueue()  # 성공할 때 선택한 폴더를 연결한다
            self.assertEqual(len(tasks.tasks), 1)  # 작업은 한 건만 예약한다
            tasks.tasks[0].args[0].close()  # 작업을 실행하지 않고 넘겨받은 파일 잠금만 해제한다
            registered = selected_stack(stack)  # 저장된 등록부를 새로 읽는다
            self.assertEqual((registered.vpc_mode, registered.configuration_id), (mode, name))  # 선택한 폴더가 연결된다
            self.assertEqual(load_runner(registered).verified_state(), stored.state)  # ID와 상태를 다시 만들지 않는다
            self.assertEqual(enqueue().run_id, run.run_id)  # 동일 요청은 기존 접수를 반환한다
            self.assertEqual(len(tasks.tasks), 1)  # 중복 작업은 생기지 않는다
            with self.assertRaisesRegex(ExecutionError, "state_changed"):  # 다른 탭에 열린 미구성 상태를 거부한다
                runner.reserve()  # 이전 실행기의 잠금 재취득을 차단한다

    def test_nginx_links_are_scoped_to_the_registered_state(self):
        # 웹 등록 경로는 실행기 설치 여부를 검사한다. 조회 테스트에는 별도 CLI 설치가 필요 없다.
        tools = self.root / "bin"
        tools.mkdir()
        (tools / "terraform").touch(mode=0o700)
        self.enterContext(patch.dict(os.environ, {"PATH": str(tools)}))
        command = self.enterContext(patch.object(TerraformExecutor, "command",
                                                 side_effect=AssertionError("상태 조회에서 Terraform 실행")))
        first, second = self.register(), self.register()
        state_path = self.workspace / first / "terraform.tfstate"
        state = json.loads(state_path.read_text())
        state["resources"] = [{"mode": "managed", "type": "aws_instance", "instances": [
            {"attributes": {"id": "i-11111111"}}, {"attributes": {"id": "i-22222222"}},
        ]}]
        state["outputs"] = {"nginx_https_urls": {"value": {
            "i-11111111": "https://one.example.test", "i-22222222": "https://two.example.test",
            "i-33333333": "https://removed.example.test",
        }}}
        state_path.write_text(json.dumps(state))

        def links(stack):
            response = self.client.get(f"/api/stacks/{stack}/expected-topology")
            self.assertEqual(response.status_code, 200, response.text)
            return {k: v["url"] for k, v in response.json()["nginx_access"].items()}

        self.assertEqual(links(first), {"i-11111111": "https://one.example.test",
                                        "i-22222222": "https://two.example.test"})
        self.assertEqual(links(second), {})
        state["resources"] = []
        state_path.write_text(json.dumps(state))
        self.assertEqual(links(first), {})
        command.assert_not_called()

    @skipUnless(sys.platform == "linux", "Requires a Linux runner")
    def test_persistent_is_not_a_stack_or_an_editable_root(self):
        # CLI 설치 여부와 관계없이 폴더 접근을 실행 전에 거부해야 한다.
        self.enterContext(patch("app.terraform_execution.shutil.which", return_value="/bin/false"))
        self.enterContext(patch.object(TerraformExecutor, "command", side_effect=AssertionError("CLI 실행 금지")))
        shared = self.catalog / "persistent"
        shared.mkdir()
        (shared / "main.tf").write_text('resource "terraform_data" "unexpected" {}')
        templates = self.client.get("/api/stacks/templates").json()["configurations"]
        self.assertNotIn("persistent", {item["id"] for item in templates})
        for stack in (self.new_stack(), self.register()):
            api = f"/api/stacks/{stack}/terraform"
            self.assertEqual(self.client.get(api + "/source?configuration_id=persistent").status_code, 404)
            self.assertEqual(self.client.post(api + "/configuration-plans",
                                             json={"configuration_id": "persistent"}).status_code, 404)

    def test_unmarked_roots_only_and_isolated_stack_state(self):
        regions = self.client.get("/api/stacks/vpc-regions?terraform_only=true").json()
        self.assertIn(REGION, regions["regions"])
        templates = self.client.get("/api/stacks/templates").json()["configurations"]
        self.assertEqual({t["id"]: t["vpc_modes"] for t in templates}, {
            "example-folder": ["terraform"], "other": ["terraform"], "team": ["new"], "vpc": ["existing"],
        })
        for invalid in ({"vpc_id": "vpc-01234567"}, {"configuration_id": "team"},
                        {"configuration_id": "vpc"}, {"configuration_id": "../other"}, {"configuration_id": None}):
            self.assertIn(self.client.post("/api/stacks", json=self.fields | invalid).status_code, (409, 422))
        first, second = self.register(), self.register()
        self.assertNotEqual(first, second)
        self.assertNotEqual(selected_stack(first).terraform_lineage, selected_stack(second).terraform_lineage)
        for item in self.client.get("/api/stacks").json()["stacks"]:
            self.assertEqual((item["vpc_mode"], item["vpc_status"]), ("terraform", "not_checked"))
            self.assertIsNone(item["vpc_id"])
        self.assertEqual(web_rows(self.root), [])
        self.assertEqual((self.folder / "terraform.tfstate").read_text(), "outside state")
        self.assertEqual(configuration_modes(self.folder), ["terraform"])

    @skipUnless(sys.platform == "linux" and shutil.which("terraform"), "Linux and Terraform required")
    def test_backend_and_escaped_output_stop_before_init(self):
        stack = self.register()
        plans = "/api/stacks/" + stack + "/terraform/configuration-plans"
        self.enterContext(patch.object(TerraformExecutor, "command", side_effect=AssertionError))
        for content, error in (
            ('terraform { backend "s3" {} }', "external_backend_unsupported"),
            ('resource "local_file" "bad" { filename = "../outside.py" }',
             "folder_source_unsupported"),
        ):
            with self.subTest(error=error):
                (self.folder / "main.tf").write_text(content)
                queued = self.client.post(plans, json={"configuration_id": self.folder.name})
                url = plans + "/" + queued.json()["plan_id"]
                result = self.client.get(url).json()
                self.assertEqual((result["status"], result["error"]), ("failed", error))
                self.assertEqual(self.client.post(url + "/confirm", json={}).status_code, 409)
        self.assertFalse(self.history.runs)

    @skipUnless(sys.platform == "linux" and shutil.which("terraform"), "Linux and Terraform required")
    def test_only_the_resolved_aws_provider_needs_credentials(self):
        runner = load_runner(selected_stack(self.register()))
        lock = self.root / ".terraform.lock.hcl"
        self.assertFalse(runner.requires_aws(self.root))
        lock.write_text('# provider "registry.terraform.io/hashicorp/aws" {}\n'
                        'provider "registry.terraform.io/hashicorp/random" {}\n')
        self.assertFalse(runner.requires_aws(self.root))
        lock.write_text('provider "registry.terraform.io/hashicorp/aws" {\n  version = "6.0.0"\n}\n')
        self.assertTrue(runner.requires_aws(self.root))

    def test_folder_editor_and_plan_skip_environments_but_keep_sources(self):
        # 배포 폴더와 같은 위치에 가상환경, 설치된 라이브러리, 사용자가 쓴 코드가 섞인 경우.
        url = f"/api/stacks/{self.register()}/terraform/source"
        app = self.folder / "backend"
        env = app / "venv"
        env.mkdir(parents=True)
        (env / "pyvenv.cfg").write_text("home = /usr/bin")
        (env / "python").symlink_to(sys.executable)
        (env / "vendor.py").write_text("skip")
        for generated in ["node_modules", "__pycache__"]:
            (app / generated).mkdir()
            (app / generated / "example.js").write_text("skip")
        (app / "handler.py").write_text("print(1)")
        # 가상환경과 이름만 같은 모듈은 보존한다.
        (self.folder / "venv").mkdir()
        (self.folder / "venv" / "main.tf").write_text("locals { ok = true }")
        for filename in ("index.js", "Dockerfile", "assets.css"):
            entry = {"configuration_id": self.folder.name, "content": "test", "create": True,
                     "path": "backend/" + filename}
            self.assertEqual(self.client.put(url, json=entry).status_code, 200, filename)
        result = self.client.get(url).json()
        self.assertEqual(result["status"], "ready")
        self.assertEqual(result["directories"], ["backend", "venv"])
        paths = {item["path"] for item in result["files"]}
        self.assertEqual(paths, {"main.tf", "venv/main.tf", "backend/handler.py", "backend/index.js",
                                 "backend/Dockerfile", "backend/assets.css"})
        copy = self.root / "copy"
        snapshot_source(self.folder, copy)
        for name in paths:
            self.assertEqual((copy / name).read_bytes(), (self.folder / name).read_bytes())
        self.assertFalse((copy / "backend/venv").exists())
        self.assertFalse((copy / "backend/node_modules").exists())
        self.assertFalse((copy / "terraform.tfstate").exists())
        self.assertTrue((env / "python").is_symlink())
        for name in ("backend/venv/injected.py", "backend/node_modules/injected.js"):
            result = self.client.put(url, json={**entry, "path": name})
            self.assertEqual(result.status_code, 400)
            self.assertFalse((self.folder / name).exists())

    def test_generic_features_do_not_expand_the_team_template_policy(self):
        for text in (
            'terraform { required_providers { edge = { source = "cloudflare/cloudflare" } } }',
            'provider "tailscale" { api_key = var.api_key }',
            'resource "cloudflare_record" "app" { provider = edge.example }',
            'data "tailscale_device" "app" { name = "test" }',
            'resource "terraform_data" "x" { provisioner "local-exec" { command = "true" } }',
            'resource "null_resource" "x" { provisioner "local-exec" { when = destroy command = "true" } }',
            'resource "local_file" "x" { filename = "${path.module}/inventory.yml" }',
            'resource "local_file" "x" { filename = "inventory.ini" }',
            'resource "local_file" "x" { filename = "ansible.cfg" }',
            'resource "local_file" "x" { filename = "${path.module}/hello_lambda.py" }',
            'resource "local_file" "x" { filename = "${path.root}/src_node/index.js" }',
            'resource "local_sensitive_file" "x" { filename = "Dockerfile" source = "./template" }',
            'resource "local_file" "x" { filename = "src/${var.name}.custom" }',
            'resource "terraform_data" "x" { provisioner "remote-exec" { inline = ["true"] } }',
            'resource "terraform_data" "x" { provisioner "file" { source = "a" destination = "b" } }',
            'resource "terraform_data" "x" { connection { type = "ssh" host = "example.invalid" } }',
            'module "x" { source = "terraform-aws-modules/vpc/aws" }',
            'module "x" { source = "git::https://example.invalid/modules.git//db" }',
        ):
            with self.subTest(text=text):
                (self.folder / "main.tf").write_text(text)
                validate_sandbox_root(self.folder, terraform_only=True)
                with self.assertRaises(UnsupportedSource):
                    validate_sandbox_root(self.folder)

    @skipUnless(sys.platform == "linux" and shutil.which("terraform"), "Linux and Terraform required")
    def test_web_plan_never_runs_local_exec_or_changes_state(self):
        start_terraform_sandbox(self, self.root)
        stack = self.new_stack()
        state = self.workspace / stack / "terraform.tfstate"
        original = state.read_bytes()
        marker = self.root / "must-not-exist"
        (self.folder / "main.tf").write_text(
            'variable "label" { type = string }\nresource "terraform_data" "item" {\n'
            '  connection {\n    type = "ssh"\n    host = "example.invalid"\n  }\n'
            '  provisioner "file" {\n    content = "payload"\n    destination = "test.js"\n  }\n'
            '  provisioner "remote-exec" {\n    inline = ["true"]\n  }\n'
            '  input = var.label\n  provisioner "local-exec" {\n'
            f'    command = "touch {marker}"\n'
            '  }\n  provisioner "local-exec" {\n    when = destroy\n    command = "false"\n  }\n}\n'
        )
        plans = f"/api/stacks/{stack}/terraform/configuration-plans"
        response = self.client.post(plans, json={"configuration_id": self.folder.name})
        self.assertEqual(response.status_code, 202, response.text)
        preview = self.client.get(plans + "/" + response.json()["plan_id"]).json()
        self.assertEqual(preview["status"], "ready", preview)
        self.assertEqual(preview["changes"][0]["address"], "terraform_data.item")
        self.assertFalse(marker.exists())
        self.assertEqual(state.read_bytes(), original)
        self.assertIsNone(selected_stack(stack).configuration_id)

    @skipUnless(sys.platform == "linux" and shutil.which("terraform"), "Linux and Terraform required")
    def test_resolved_local_file_paths_are_checked_before_approval(self):
        runner = load_runner(selected_stack(self.register()))

        def inspect(filename):
            runner.inspect_plan({"resource_changes": [{"mode": "managed", "type": "local_file",
                                 "change": {"after": {"filename": filename}, "actions": ["create"]}}]},
                                configuration=self.folder)

        inspect("./src_node/index.js")
        for path in ("../other/input.py", "/state/terraform.tfstate", "./terraform.tfstate"):
            with self.subTest(path=path), self.assertRaises(ExecutionError) as error:
                inspect(path)
            self.assertEqual(error.exception.code, "folder_source_unsupported")

    def test_folder_providers_and_script_boundary(self):
        source = self.folder / "main.tf"
        source.write_text('resource "random_id" "suffix" { byte_length = 4 }\n'
                          'resource "local_file" "test" { filename = "${path.module}/lecture-key.pem" }\n'
                          'data "aws_vpc" "test" { default = true }')
        validate_sandbox_root(self.folder, terraform_only=True)
        with self.assertRaises(UnsupportedSource):
            validate_sandbox_root(self.folder)
        for text in ('resource "local_file" "bad" { filename = "/state/terraform.tfstate" }',
                     'resource "local_file" "bad" { filename = "../bad.txt" }',
                     'resource "local_file" "bad" { filename = "terraform.tfstate" }',
                     'module "x" { source = "../other" }',
                     'resource "local_file" "bad" { filename = "app" source = "../private" }'):
            source.write_text(text)
            with self.subTest(text=text), self.assertRaises(UnsupportedSource):
                validate_sandbox_root(self.folder, terraform_only=True)

    @skipUnless(sys.platform == "linux" and shutil.which("terraform"), "Linux and Terraform required")
    def test_generic_http_lifecycle_without_backup_profile(self):
        start_terraform_sandbox(self, self.root)
        self.enterContext(patch.object(TerraformExecutor, "aws_session", side_effect=AssertionError("AWS 금지")))
        self.enterContext(patch("app.terraform.persistent_state.read_profile", side_effect=AssertionError))
        stack = self.new_stack()
        route = f"/api/stacks/{stack}/terraform"
        plans = route + "/configuration-plans"
        state = self.workspace / stack / "terraform.tfstate"
        before = state.read_bytes()
        response = self.client.post(plans, json={"configuration_id": self.folder.name})
        self.assertEqual(response.status_code, 202, response.text)
        url = plans + "/" + response.json()["plan_id"]
        preview = self.client.get(url).json()
        self.assertEqual(preview["status"], "ready", preview)
        self.assertEqual(preview["changes"], [{"address": "terraform_data.sample", "actions": ["create"]}])
        self.assertEqual(state.read_bytes(), before)
        for endpoint, names in ((url + "/confirm", ["sample"]), (route + "/destroy", [])):
            response = self.client.post(endpoint, json={})
            self.assertEqual(response.status_code, 202, response.text)
            run = list(self.history.runs.values())[-1]
            self.assertEqual(run.status, "succeeded", run.events[-1].evidence)
            self.assertEqual([row["name"] for row in json.loads(state.read_bytes())["resources"]], names)
        self.assertFalse((self.root / "runtime" / str(selected_stack(stack).terraform_lineage) / "persistent").exists())
        self.assertEqual((self.folder / "terraform.tfstate").read_text(), "outside state")

    @skipUnless(sys.platform == "linux" and shutil.which("terraform"), "Linux and Terraform required")
    def test_web_plan_then_mocked_confirm_and_destroy(self):
        self.enterContext(patch("app.terraform.persistent_state.read_profile", side_effect=AssertionError))
        start_terraform_sandbox(self, self.root)
        self.enterContext(patch.object(TerraformExecutor, "aws_session", side_effect=AssertionError("AWS not needed")))
        stack = self.register()
        runner = load_runner(selected_stack(stack))
        self.assertEqual(runner.scope_variables(), ())
        runner.inspect_plan({"resource_changes": [{"mode": "managed", "type": "aws_vpc",
                            "change": {"after": {}, "actions": ["create"]}}]})
        runner.inspect_plan({"resource_changes": [{"mode": "managed", "type": "custom_zone",
                            "provider_name": "registry.terraform.io/example/custom",
                            "change": {"after": {"region": "global"}, "actions": ["create"]}}]})
        with self.assertRaisesRegex(ExecutionError, "folder_region_mismatch"):
            runner.inspect_plan({"resource_changes": [{"mode": "managed", "type": "aws_vpc",
                                "change": {"after": {"region": "us-west-2"}, "actions": ["create"]}}]})
        route = "/api/stacks/" + stack + "/terraform/"
        status = self.client.get(route + "execution").json()
        self.assertTrue(status["enabled"], status)
        self.assertFalse(status["preserves_database_backup"])
        choices = self.client.get(route + "configurations").json()["configurations"]
        self.assertEqual([item["id"] for item in choices], [self.folder.name])
        self.assertEqual(self.client.get(route + "source").json()["configuration_id"], self.folder.name)
        self.assertEqual(self.client.get(route + "source?configuration_id=other").status_code, 404)
        plans = route + "configuration-plans"
        for name in ("other", "team", "worktree", "default"):
            self.assertEqual(self.client.post(plans, json={"configuration_id": name}).status_code, 404)
        self.assertEqual(self.client.post(route + "apply", json={"request_id": str(uuid4())}).status_code, 409)
        state_path = self.workspace / stack / "terraform.tfstate"
        before = state_path.read_bytes()
        original = TerraformExecutor.command
        operations = []

        def command(executor, lock, operation, *args, **kwargs):
            operations.append(operation)
            if operation not in {"apply", "destroy"}:
                self.assertIn(operation, {"init", "plan", "show"})
                self.assertFalse(any(arg.startswith("-var=") for arg in args))
                return original(executor, lock, operation, *args, **kwargs)
            # This is the only code allowed to write the disposable state.
            self.assertFalse(any(arg.startswith("-var=") for arg in args))
            self.assertEqual((kwargs["configuration"] / "team.auto.tfvars").read_text(), 'label = "from-input"\n')
            state = json.loads(state_path.read_bytes())
            state["serial"] += 1
            state["resources"] = [] if operation == "destroy" else [
                {"mode": "managed", "type": "terraform_data", "name": "sample", "instances": [{}]},
            ]
            state_path.write_text(json.dumps(state))
            return b""

        self.enterContext(patch.object(TerraformExecutor, "command", command))
        self.enterContext(patch.object(TerraformExecutor, "find_retained_backup", side_effect=AssertionError))
        self.enterContext(patch("app.terraform_telegram.planned_generation", side_effect=AssertionError))
        self.enterContext(patch("app.terraform_destroy_backup.prepare_destroy", side_effect=AssertionError))
        self.enterContext(patch("app.service_lifecycle.service_store", side_effect=AssertionError))
        (self.folder / "outputs.tf").write_text('output "sample" {\n  value = var.label\n  sensitive = true\n}\n')
        response = self.client.post(plans, json={"configuration_id": self.folder.name})
        self.assertEqual(response.status_code, 202, response.text)
        url = plans + "/" + response.json()["plan_id"]
        preview = self.client.get(url).json()
        self.assertEqual(preview["status"], "ready", preview)
        self.assertEqual(preview["output_change_count"], 1)
        self.assertNotIn("from-input", str(preview))
        self.assertEqual(preview["changes"], [{"address": "terraform_data.sample", "actions": ["create"]}])
        self.assertEqual(operations, ["init", "plan", "show"])
        self.assertEqual(state_path.read_bytes(), before)
        self.assertFalse(self.history.runs)
        other_url = url.replace(stack, self.register())
        self.assertEqual(self.client.post(other_url + "/confirm", json={}).status_code, 404)
        self.assertFalse(self.history.runs)
        self.folder.rename(self.catalog / "moved")
        for endpoint in (url + "/confirm", url + "/confirm", route + "destroy"):
            run = self.client.post(endpoint, json={})
            self.assertEqual(run.status_code, 202, run.text)
            self.assertEqual(list(self.history.runs.values())[-1].status, "succeeded")
        self.assertEqual(operations[3:], ["apply", "destroy"])
        self.assertEqual(len(self.history.runs), 2)
        empty = self.client.post(route + "destroy", json={})
        self.assertEqual(empty.status_code, 202)
        self.assertEqual(list(self.history.runs.values())[-1].status, "succeeded")
        self.assertEqual(operations[3:], ["apply", "destroy"])
