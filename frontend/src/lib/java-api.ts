import type { AnalysisResult, CaseAnalysis, JavaReport } from "./types";

async function request(path: string, method: string, body?: unknown) {
  let response: Response;
  try {
    response = await fetch(path, { method, headers: { "Content-Type": "application/json" },
      body: body === undefined ? undefined : JSON.stringify(body),
      signal: AbortSignal.timeout(path.endsWith("/generate") ? 1_020_000 : 480_000) });
  } catch {
    throw new Error("Не удалось дождаться ответа сервера. Повторите запрос.");
  }
  const data = await response.json().catch(() => null);
  if (!response.ok) {
    const message = typeof data?.detail === "string" ? data.detail : "Сервер отклонил запрос. Повторите анализ.";
    throw new Error(message);
  }
  return data;
}

export async function analyzeCaseRequirements(requirements: string): Promise<{ analysis: AnalysisResult; saved: CaseAnalysis | null }> {
  const data = await request("/api/v2/cases", "POST", { requirements });
  const analysis = data?.analysis ?? data; // Старые сохранённые ответы можно просматривать без Java-допуска.
  if (!analysis?.behavioral_model || !analysis?.verification_result || typeof analysis?.explanation !== "string") {
    throw new Error("Сервер вернул ответ неизвестного формата. Анализ не выполнен.");
  }
  return { analysis, saved: data.case_id && data.model_fingerprint ? data as CaseAnalysis : null };
}

export type Proposal = { before: string; after: string; reason: string };
export type Specification = { property: string; tla: string; cfg: string };

export async function suggestChange(saved: CaseAnalysis): Promise<Proposal> {
  const data = await request(`/api/v2/cases/${encodeURIComponent(saved.case_id)}/suggest`, "POST");
  const text = saved.analysis.requirements;
  if (![data?.before, data?.after, data?.reason].every(value => typeof value === "string" && value.trim()) ||
      !text.includes(data.before) || text.indexOf(data.before) !== text.lastIndexOf(data.before)) {
    throw new Error("Не удалось сопоставить правку с текстом. Уточните требования вручную.");
  }
  return data;
}

export async function specifications(caseId: string): Promise<Specification[]> {
  const data = await request(`/api/v2/cases/${encodeURIComponent(caseId)}/specifications`, "GET");
  if (!Array.isArray(data) || !data.length || !data.every(item =>
    [item?.property, item?.tla, item?.cfg].every(value => typeof value === "string"))) {
    throw new Error("Не удалось прочитать спецификацию.");
  }
  return data;
}

export async function acceptCase(saved: CaseAnalysis): Promise<CaseAnalysis> {
  return request(`/api/v2/cases/${encodeURIComponent(saved.case_id)}/accept`, "POST", {
    case_id: saved.case_id, model_fingerprint: saved.model_fingerprint, accepted: true,
  });
}

export async function javaProgress(caseId: string): Promise<JavaReport> {
  return request(`/api/v2/cases/${encodeURIComponent(caseId)}`, "GET");
}

export async function generateJava(caseId: string): Promise<JavaReport> {
  const data = await request(`/api/v2/cases/${encodeURIComponent(caseId)}/generate`, "POST");
  if (!data?.status || !data?.model_fingerprint || data.case_id !== caseId) {
    throw new Error("Сервер вернул неподтверждённый результат Java.");
  }
  return data;
}

export async function deleteCase(caseId: string) {
  const response = await fetch(`/api/v2/cases/${encodeURIComponent(caseId)}`, { method: "DELETE" });
  if (!response.ok && response.status !== 404) throw new Error("Удаление не подтверждено сервером");
}
