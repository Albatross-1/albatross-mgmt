const status = document.querySelector("#status");
const start = document.querySelector("#start");
const form = document.querySelector("#finish");
const code = document.querySelector("#code");
const link = document.querySelector("#aws-link");
const copyLink = document.querySelector("#copy-link");
const back = document.querySelector("#back");
let attempt;

const requestedReturn = new URLSearchParams(location.search).get("return");
if (requestedReturn && /^\/(?:\?[^#]*)?#(?:home|costs|overview)$/.test(requestedReturn)) {
  back.href = requestedReturn;
}
copyLink.hidden = !navigator.clipboard;

async function request(path = "", payload) {
  const options = payload === undefined ? {} : {
    method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(payload),
  };
  const response = await fetch("/api/team-setup/aws" + path, { ...options, cache: "no-store" });
  if (response.status === 401) throw new Error("관리 화면에 먼저 로그인한 뒤 이 페이지를 다시 열어 주세요.");
  const data = await response.json();
  if (!response.ok) throw new Error(typeof data.detail === "string" ? data.detail : "AWS 연결에 실패했습니다.");
  return data;
}

function showConnection(data) {
  status.textContent = data.connected
    ? `AWS 계정 ${data.account}에 연결했습니다. 관리 화면으로 돌아가 조회 결과를 확인하세요.`
    : "AWS에 연결하면 관리 화면에서 AWS 리소스와 사용량을 확인할 수 있습니다.";
  start.hidden = false;
  start.textContent = data.connected ? "AWS 다시 로그인" : "AWS 로그인 시작";
}

request().then(showConnection).catch((error) => { status.textContent = error.message; });

start.addEventListener("click", async () => {
  start.disabled = true;
  form.hidden = true;
  code.value = "";
  status.textContent = "AWS 로그인 주소를 준비하고 있습니다.";
  try {
    const data = await request("/start", {});
    attempt = data.attempt;
    link.href = data.url;
    form.hidden = false;
    start.textContent = "AWS 로그인 다시 시작";
    status.textContent = "AWS 화면에서 로그인한 뒤 표시된 인증 코드를 입력하세요.";
    link.focus();
  } catch (error) {
    status.textContent = error.message;
  } finally {
    start.disabled = false;
  }
});

copyLink.addEventListener("click", async () => {
  try {
    await navigator.clipboard.writeText(link.href);
    status.textContent = "로그인 링크를 복사했습니다. 브라우저에 붙여넣어 열고, 인증 코드를 이 화면에 입력하세요.";
  } catch {
    status.textContent = "링크를 복사하지 못했습니다. AWS 로그인 화면 열기 링크를 오른쪽 클릭해서 복사하세요.";
  }
});

form.addEventListener("submit", async (event) => {
  event.preventDefault();
  const submit = form.querySelector("button");
  submit.disabled = true;
  start.disabled = true;
  status.textContent = "AWS 연결을 확인하고 있습니다.";
  try {
    const pending = request("/finish", { attempt, code: code.value });
    code.value = "";
    showConnection(await pending);
    form.hidden = true;
  } catch (error) {
    status.textContent = error.message;
    form.hidden = true;
    start.focus();
  } finally {
    submit.disabled = false;
    start.disabled = false;
  }
});
