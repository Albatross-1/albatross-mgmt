import importlib.util
import json
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from uuid import uuid4

from app.stack_state import read_state

SCRIPT = Path(__file__).resolve().parents[2] / "deploy/scripts/prepare-failover-demo.py"
spec = importlib.util.spec_from_file_location("prepare_failover_demo", SCRIPT)
prepare = importlib.util.module_from_spec(spec)
with patch.object(sys, "path", [str(SCRIPT.parent), *sys.path]), patch.dict(sys.modules, {spec.name: prepare}):
    spec.loader.exec_module(prepare)

ACCOUNT = "111122223333"
REGION = "ap-northeast-2"
VPC = "vpc-00000000000000001"
PROJECT = "demo"
NODE = "i-00000000000000001"
OTHER = "i-00000000000000002"
VOLUME = "vol-00000000000000001"
KEY = f"arn:aws:kms:{REGION}:{ACCOUNT}:key/test"
NODE_ARN = f"arn:aws:ec2:{REGION}:{ACCOUNT}:instance/{NODE}"


class FixtureAws:
    def __init__(self):
        self.account = ACCOUNT
        self.documents = {}
        self.templates = {}
        self.role = None
        self.policy = None
        self.writes = []

    def optional(self, service, action, *options, missing):
        return self.call(service, action, *options)

    def call(self, service, action, *options, payload=None):
        operation = (service, action)
        if operation == ("sts", "get-caller-identity"):
            return {"Account": self.account, "Arn": f"arn:aws:iam::{self.account}:user/test"}
        if operation == ("ec2", "describe-vpcs"):
            return {"Vpcs": [{"VpcId": VPC, "OwnerId": ACCOUNT, "State": "available",
                             "Tags": [{"Key": "Project", "Value": PROJECT}]}]}
        if operation == ("ec2", "describe-instances"):
            states = next(value for value in options if value.startswith("Name=instance-state-name,"))
            if "stopping" not in states or "pending" not in states:
                raise AssertionError("An EC2 in transition must keep its existing recovery permission")
            nodes = [{"InstanceId": id_, "VpcId": VPC, "RootDeviceType": "ebs",
                      "Tags": [{"Key": "Role", "Value": "api"}],
                      "BlockDeviceMappings": [{"Ebs": {"VolumeId": VOLUME}}]} for id_ in (NODE, OTHER)]
            return {"Reservations": [{"OwnerId": ACCOUNT, "Instances": nodes}]}
        if operation == ("ec2", "describe-volumes"):
            return {"Volumes": [{"VolumeId": VOLUME, "Encrypted": True, "KmsKeyId": KEY}]}
        if operation == ("ssm", "get-document"):
            return self.documents.get(options[1])
        if operation == ("iam", "get-role"):
            return {"Role": self.role} if self.role else None
        if operation == ("iam", "list-role-policies"):
            return {"PolicyNames": [prepare.POLICY_NAME] if self.policy else []}
        if operation == ("iam", "list-attached-role-policies"):
            return {"AttachedPolicies": []}
        if operation == ("iam", "get-role-policy"):
            return {"PolicyDocument": self.policy}
        if operation == ("fis", "list-experiment-templates"):
            return {"experimentTemplates": [{"id": key, "tags": value["tags"]}
                                            for key, value in self.templates.items()]}
        if operation == ("fis", "get-experiment-template"):
            return {"experimentTemplate": self.templates[options[1]]}
        self.writes.append(operation)
        if operation == ("ssm", "create-document"):
            self.documents[payload["Name"]] = {"Content": payload["Content"], "DocumentType": "Command",
                                               "DocumentVersion": "1", "Status": "Active"}
        elif operation == ("iam", "create-role"):
            self.role = {
                "Arn": f"arn:aws:iam::{ACCOUNT}:role{payload['Path']}{payload['RoleName']}",
                "Tags": payload["Tags"], "AssumeRolePolicyDocument": json.loads(payload["AssumeRolePolicyDocument"]),
            }
        elif operation == ("iam", "put-role-policy"):
            self.policy = json.loads(options[-1])
        elif operation == ("fis", "create-experiment-template"):
            self.templates[f"EXT{len(self.templates):04d}"] = payload
        else:
            raise AssertionError(f"Unexpected AWS activity: {operation}")


class PrepareFailoverTests(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(TemporaryDirectory()))
        self.ops = root / "ops"
        workspace = self.ops / "terraform" / "demo"
        workspace.mkdir(parents=True)
        lineage = str(uuid4())
        row = {"stack_id": "demo", "configuration_id": "any-team-config", "vpc_mode": "new",
               "terraform_lineage": lineage, "region": REGION, "project": PROJECT}
        (workspace.parent / "web-stacks.json").write_text(json.dumps({"stacks": [row]}))
        self.state_file = workspace / "terraform.tfstate"
        self.state_file.write_text(json.dumps({
            "version": 4, "serial": 1, "lineage": lineage,
            "outputs": {"vpc_id": {"value": VPC},
                        "management_env": {"value": {"AWS_REGION": REGION, "MGMT_AWS_PROJECT": PROJECT}}},
            "resources": [
                {"type": "aws_vpc", "mode": "managed", "instances": [{"attributes": {
                    "id": VPC, "owner_id": ACCOUNT, "arn": f"arn:aws:ec2:{REGION}:{ACCOUNT}:vpc/{VPC}",
                    "tags": {"Project": PROJECT}, "cidr_block": "10.0.0.0/16",
                }}]},
                {"type": "aws_instance", "mode": "managed", "instances": [{"attributes": {"id": NODE}}]},
            ],
        }))
        self.aws = FixtureAws()
        self.enterContext(patch.object(prepare, "Aws", return_value=self.aws))
        self.enterContext(patch.object(prepare, "ops_path", return_value=self.ops))
        self.enterContext(patch("builtins.print"))

    def test_only_missing_resources_are_created_for_the_terraform_managed_node(self):
        api_document = prepare.DOCUMENTS["api"]
        original = (prepare.ASSET / prepare.DOCUMENT_FILES[api_document]).read_text()
        self.aws.documents[api_document] = {"Content": original, "DocumentType": "Command",
                                            "DocumentVersion": "1", "Status": "Active"}
        prepare.bootstrap("demo", None, False)
        self.assertEqual(self.aws.writes, [])
        prepare.bootstrap("demo", None, True)
        self.assertEqual(self.aws.writes.count(("ssm", "create-document")), 3)
        self.assertEqual(len(self.aws.templates), 1)
        template = self.aws.templates["EXT0000"]
        self.assertTrue(prepare.approved_fis_template(template, NODE_ARN))
        self.assertEqual(self.aws.policy["Statement"][0]["Resource"], [NODE_ARN])
        self.assertEqual(self.aws.policy["Statement"][0]["Action"], ["ec2:StopInstances"])
        self.assertNotIn("ec2:StartInstances", json.dumps(self.aws.policy))
        self.assertNotIn("kms:CreateGrant", json.dumps(self.aws.policy))
        self.assertNotIn("startInstancesAfterDuration", json.dumps(template))
        self.assertEqual(read_state(self.state_file.parent)["serial"], 1)
        self.aws.writes.clear()
        prepare.bootstrap("demo", None, True)
        self.assertEqual(self.aws.writes, [])

    def test_account_and_existing_document_mismatch_block_changes(self):
        self.aws.account = "999988887777"
        with self.assertRaisesRegex(prepare.DemoUnavailable, "계정"):
            prepare.bootstrap("demo", None, True)
        self.assertEqual(self.aws.writes, [])
        self.aws.account = ACCOUNT
        self.aws.documents[prepare.DOCUMENTS["web"]] = {
            "Content": "{}", "DocumentType": "Command", "DocumentVersion": "1", "Status": "Active",
        }
        with self.assertRaisesRegex(prepare.DemoUnavailable, "기존 SSM 문서"):
            prepare.bootstrap("demo", None, True)
        self.assertEqual(self.aws.writes, [])

    def test_stale_terraform_template_never_causes_an_unusable_duplicate(self):
        state = json.loads(self.state_file.read_text())
        state["resources"].append({
            "type": "aws_fis_experiment_template", "name": "demo", "mode": "managed",
            "instances": [{"attributes": {"id": "EXT123", "tags": {"AlbatrossFailoverNode": NODE}}}],
        })
        self.state_file.write_text(json.dumps(state))
        with self.assertRaisesRegex(prepare.DemoUnavailable, "Terraform"):
            prepare.bootstrap("demo", None, True)
        self.assertEqual(self.aws.writes, [])
        prepare.bootstrap("demo", None, False, documents_only=True)
        self.assertEqual(self.aws.writes, [])
        prepare.bootstrap("demo", None, True, documents_only=True)
        self.assertEqual(self.aws.writes, [("ssm", "create-document")] * 4)
        self.aws.writes.clear()
        prepare.bootstrap("demo", None, True, documents_only=True)
        self.assertEqual(self.aws.writes, [])

    def test_unowned_iam_role_is_never_changed(self):
        self.aws.role = {"Arn": "wrong-role", "AssumeRolePolicyDocument": {}}
        with self.assertRaisesRegex(prepare.DemoUnavailable, "기존 FIS 역할"):
            prepare.bootstrap("demo", None, True)
        self.assertEqual(self.aws.writes, [])
