import { notifyPopup, popupId, prepareTerraform, request, returnPath } from "./connection.js";

const status = document.querySelector("#status");
const start = document.querySelector("#start");
const prepare = document.querySelector("#prepare");
const back = document.querySelector("#back");
const query = new URLSearchParams(location.search);
const destination = returnPath(query.get("return"));
const storedPopup = popupId();
const popup = query.get("popup") === storedPopup ? storedPopup : null;
back.href = destination;
let startedAutomatically = false;

if (popup) {
  back.textContent = "로그인 취소";
  back.addEventListener("click", (event) => {
    event.preventDefault();
    notifyPopup(popup, "cancelled");
    window.close();
  });
}

async function startLogin() {
  start.disabled = true;
  status.textContent = "AWS 로그인 화면을 열고 있습니다.";
  try {
    const { url } = await request("/start", {});
    sessionStorage.setItem("albatross.aws.return", destination);
    location.assign(url);
  } catch (error) {
    status.textContent = error.message;
    start.disabled = false;
    notifyPopup(popup, "failed", error.message);
  }
}

function showConnection(data) {
  status.textContent = data.connected
    ? `AWS 계정 ${data.account}에 연결되어 있습니다.`
    : "AWS에서 로그인하면 연결이 완료되고 관리 화면으로 돌아갑니다.";
  start.hidden = false;
  start.disabled = false;
  start.textContent = data.connected ? "AWS 다시 로그인" : "AWS 로그인 시작";
  if (data.connected) {
    if (popup) {
      notifyPopup(popup, "connected");
      window.close();
      return;
    }
    request("/prepare").then((result) => { prepare.hidden = !result.enabled; }).catch(() => {});
  }
  const navigation = performance.getEntriesByType("navigation")[0];
  if (!data.connected && !startedAutomatically && (popup || (destination !== "/" && navigation?.type === "navigate"
      && document.referrer && new URL(document.referrer).origin === location.origin))) {
    startedAutomatically = true;
    startLogin();
  }
}

function refresh() {
  request().then(showConnection).catch((error) => {
    status.textContent = error.message;
    notifyPopup(popup, "failed", error.message);
  });
}

start.addEventListener("click", startLogin);
prepare.addEventListener("click", async () => {
  prepare.disabled = true;
  try {
    status.textContent = await prepareTerraform(status) || "Terraform 실행 대상이 준비됐습니다.";
  } catch (error) {
    status.textContent = error.message;
  } finally {
    prepare.disabled = false;
  }
});
window.addEventListener("pageshow", (event) => { if (event.persisted) refresh(); });
refresh();
