import { notifyPopup, popupId, prepareTerraform, request, returnPath } from "./connection.js";

const query = new URLSearchParams(location.search);
history.replaceState(null, "", location.pathname);

const state = query.get("state");
const code = query.get("code");
const error = query.get("error");
const destination = returnPath(sessionStorage.getItem("albatross.aws.return"));
sessionStorage.removeItem("albatross.aws.return");
const popup = popupId();

const status = document.querySelector("#status");
const retry = document.querySelector("#retry");
const back = document.querySelector("#back");
try {
  if (!state || Boolean(code) === Boolean(error)) {
    throw new Error("AWS 로그인 응답이 올바르지 않습니다. 다시 시작하세요.");
  }
  await request("/finish", { state, code, error });
  notifyPopup(popup, "connected");
  back.href = destination;
  back.hidden = false;
  if (popup) {
    back.textContent = "창 닫기";
    back.addEventListener("click", (event) => {
      event.preventDefault();
      window.close();
    });
  }
  const selectedStack = new URL(destination, location.origin).searchParams.get("stack_id");
  const message = await prepareTerraform(status, selectedStack);
  if (message) {
    status.textContent = `AWS에 연결했습니다. ${message}`;
  } else if (popup) {
    window.close();
  } else {
    location.replace(destination);
  }
} catch (failure) {
  status.textContent = back.hidden
    ? failure.message
    : "AWS에 연결했습니다. Terraform 준비 상태는 AWS 연결 화면에서 다시 확인할 수 있습니다.";
  if (back.hidden) notifyPopup(popup, error === "access_denied" ? "cancelled" : "failed", failure.message);
  const parameters = new URLSearchParams({ return: destination });
  if (popup) parameters.set("popup", popup);
  retry.href = "/setup/aws/?" + parameters;
  retry.hidden = false;
}
