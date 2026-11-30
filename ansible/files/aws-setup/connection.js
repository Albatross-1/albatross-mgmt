export async function request(path = "", payload) {
  const options = payload === undefined ? {} : {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  };
  const response = await fetch("/api/team-setup/aws" + path, {
    ...options, cache: "no-store", referrerPolicy: "same-origin",
  });
  if (response.status === 401) throw new Error("관리 화면에 다시 로그인한 뒤 AWS를 연결하세요.");
  const data = await response.json();
  if (!response.ok) throw new Error(typeof data.detail === "string" ? data.detail : "AWS 연결에 실패했습니다.");
  return data;
}

export function returnPath(value) {
  return value && /^\/(?:\?[^#]*)?#(?:home|costs|overview)$/.test(value) ? value : "/";
}

export async function prepareTerraform(status, selectedStack) {
  let result = await request("/prepare", {});
  if (!result.enabled) return "";
  status.textContent = "이 AWS 계정의 Terraform 실행 대상을 준비하고 있습니다.";
  while (result.running) {
    await new Promise((resolve) => window.setTimeout(resolve, 2500));
    result = await request("/prepare");
  }
  const labels = { amazon: "Amazon Linux", ubuntu: "Ubuntu", setup: "Terraform" };
  return Object.entries(result.stacks).filter(([stack, state]) =>
    state !== "ready" && (!selectedStack || stack === selectedStack || stack === "setup")
  ).map(([stack, state]) => {
    const label = labels[stack] || stack;
    if (state === "existing_resources") return `${label}에는 기존 VPC가 있습니다. 기존 state를 등록해야 합니다.`;
    if (state === "different_scope") return `${label}에 등록된 테라폼 계정·리전·프로젝트를 확인하세요.`;
    if (state === "aws_lookup_failed") return `${label}의 AWS 계정에서 AMI와 가용 영역 조회 권한을 확인하세요.`;
    return `${label} 실행 대상을 준비하지 못했습니다. 연결 화면에서 다시 시도하세요.`;
  }).join(" ");
}
