import os
from unittest import TestCase
from unittest.mock import patch

from fastapi import HTTPException, Request

from app import ansible_api, terraform_api
from app.auth import require_same_origin
from app.core.origin import management_origin, operation_origin

ORIGIN = "http://127.0.0.1:8080"


def request(tool, **overrides):
    headers = {"host": "127.0.0.1:8080", "origin": ORIGIN, "sec-fetch-site": "same-origin",
               "content-type": "application/json; charset=utf-8", f"x-albatross-{tool}": "1"}
    headers.update(overrides)
    return Request({"type": "http", "scheme": "http", "path": "/api/",
                    "headers": [(key.encode(), value.encode()) for key, value in headers.items()]})


class ManagementOriginTests(TestCase):
    def setUp(self):
        self.enterContext(patch.dict(os.environ, {"MGMT_HTTP_ORIGIN": ORIGIN}, clear=True))

    def test_single_origin_serves_login_and_both_execution_routes(self):
        for tool, guard in (("terraform", terraform_api.same_origin), ("ansible", ansible_api.same_origin)):
            with self.subTest(tool=tool):
                req = request(tool)
                self.assertEqual(management_origin(req), ORIGIN)
                require_same_origin(req)
                guard(req)
                self.assertEqual(operation_origin(), ORIGIN)

    def test_independent_guards_reject_bad_headers_without_relying_on_global_auth(self):
        for tool, guard in (("terraform", terraform_api.same_origin), ("ansible", ansible_api.same_origin)):
            for changes in ({"host": "127.0.0.1:9999"}, {"origin": ORIGIN + "/"},
                            {"sec-fetch-site": "cross-site"}, {"content-type": "text/plain"},
                            {f"x-albatross-{tool}": "0"}):
                with self.subTest(tool=tool, changes=changes), self.assertRaises(HTTPException) as failure:
                    guard(request(tool, **changes))
                self.assertEqual(failure.exception.status_code, 403)

    def test_authenticated_request_still_needs_the_matching_tool_header(self):
        req = request("terraform")
        require_same_origin(req)
        with self.assertRaises(HTTPException) as error:
            ansible_api.same_origin(req)
        self.assertEqual(error.exception.status_code, 403)

    def test_old_profiles_keep_their_origin_and_mismatches_cannot_run(self):
        with patch.dict(os.environ, {"MGMT_TERRAFORM_ORIGIN": ORIGIN}, clear=True):
            self.assertEqual(operation_origin(), ORIGIN)
        with patch.dict(os.environ, MGMT_AUTH_ORIGIN="http://localhost:9000"):
            self.assertEqual(operation_origin(), "http://localhost:9000")
        with patch.dict(os.environ, MGMT_TERRAFORM_ORIGIN="http://localhost:9001"):
            for tool, guard in (("terraform", terraform_api.same_origin), ("ansible", ansible_api.same_origin)):
                with self.subTest(tool=tool), self.assertRaises(HTTPException) as error:
                    guard(request(tool))
                self.assertEqual(error.exception.detail["code"], "origin_conflict")

    def test_execution_requires_a_loopback_origin_with_a_port(self):
        for value in ("", "https://example.com:443", "http://localhost", ORIGIN + "/path", "http://127.0.0.1:bad"):
            with self.subTest(value=value), patch.dict(os.environ, MGMT_HTTP_ORIGIN=value):
                with self.assertRaises(HTTPException) as error:
                    terraform_api.same_origin(request("terraform"))
                self.assertEqual(error.exception.detail["code"], "origin_invalid")
