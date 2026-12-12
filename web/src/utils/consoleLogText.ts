type LogText = { tool: string; run_id: string; text: string }

const oldAnsibleStep = /^([\w-]+ · [\w-]+ · [\w-]+) · ([\da-f]{8}(?:-[\da-f]{4}){3}-[\da-f]{12}) · (?:[\da-f]{40}|[\da-f]{64})$/i

export function consoleLogText({ tool, run_id, text }: LogText) {
  const step = tool === 'ansible' ? oldAnsibleStep.exec(text) : null
  return step && step[2] === run_id ? step[1] : text
}
