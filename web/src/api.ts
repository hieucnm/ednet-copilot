export type Persona = { key: string; name: string; title: string; role: string; institution: string; tenant: string | null; description: string };
export type Health = {
  mode: "demo" | "live" | "replay"; cache: string; models: { agent: string; judge: string; embed: string };
  spend_usd: number; docs: number; chunks: number; as_of: string; network: string; audit_events: number;
};
export type DocMeta = { id: string; title: string; kind: string; lang: string; date: string; scope: string; trust: string; chars: number; pii: Record<string, number>; injection_flags: number };
export type DocFull = DocMeta & { text: string };
export type InputMeta = { id: string; title: string; lang: string; date: string; chars: number; pending: boolean };
export type TaskMeta = { id: string; type: string; lang: string; question: string };

export type Label = "supported" | "contradicted" | "not_found";
export type Where = { doc_id: string; start: number; end: number } | null;
export type Claim = {
  id: number; text: string; label: Label; quote: string; quote_checked_by_code: boolean; reason: string;
  votes: Record<string, string>; escalated: boolean; where: Where;
};
export type Verification = { mode: string; decision: "pass" | "flag" | "block"; claims: Claim[]; deterministic_flags: string[]; judge_errors: number };
export type Sentence = { text: string; label: Label | "unchecked"; claims: number[] };
export type Citation = { n: number; doc_id: string; title: string | null; valid: boolean; retrieved: boolean; spans: [number, number][] };

export type LlmCall = {
  type: "llm_call"; label: string; model: string; cache_hit: boolean; input_tokens: number; output_tokens: number; cost_usd: number;
  latency_s: number; sent_system: string; sent_user: string; received: string; pii_tokens: Record<string, number>;
};
export type ToolCall = { type: "tool_call"; step: number; plan: string; tool: string; args: Record<string, unknown> };
export type Observation = { type: "observation"; step: number; tool: string; chars: number; text: string; error: string | null; denied?: boolean };
export type AnswerEv = {
  type: "answer"; text: string; aborted: string | null; citations: Citation[]; verification: Verification | null; sentences: Sentence[];
  steps: number; latency_s: number; spend_usd: number; run_id?: string; can_extend?: boolean; extensions?: number;
};
export type StreamEv = LlmCall | ToolCall | Observation | AnswerEv
  | { type: "start" | "abort" | "final" | "step" | "artifact" | "result" | "error"; [k: string]: unknown };

export type ArtifactRow = { id: string; state: string; risk: string; requester: string; version: number; kind: string; decision: string | null; preview: string };
export type Artifact = {
  id: string; state: string; risk: string; requester: string; version: number; content: string; original: string | null; kind: string; input_id: string | null;
  verification: Verification | null; flags: string[]; review: { reviewer: string; role: string; decision: string; note: string } | null;
  commitments: { owner: string; action: string; program: string | null; due: string | null }[]; released_text: string | null;
  template: string | null; checklist: CheckItem[] | null;
};
export type CheckItem = { id: string; status: "pass" | "warn" | "fail" | "not_run"; detail: string; text: string; method: string; blocking: boolean; origin: string };
export type TSection = { key: string; en: string; vi: string };
export type TemplateT = { id: string; title: string; purpose: string; risk: string; sections: TSection[]; min_words: number; max_words: number; guidance: string; builtin: boolean; author: string };
export type KPIValue = { id: string; name_en: string; name_vi: string; category: string; formula: string; unit: string; target: number; default_target: number; alert_when: string; value: number | null; status: string; detail: string };
export type Analytics = { quarter: string; as_of: string; kpis: KPIValue[] };
export type Governance = {
  principles: { principle: string; vi: string; mechanisms: string[]; where: string; measured_in: string }[];
  retention: { data: string; where: string; kept: string; how_deleted: string }[];
  risks: { id: string; risk: string; likelihood: string; impact: string; mitigation: string; evidence: string }[];
  ai_card: Record<string, unknown> & { checklist: { id: string; text: string; method: string; blocking: boolean; origin: string }[]; known_limits: string[]; models: Record<string, string>; tools: { name: string; access: string; roles: string[] }[] };
  checklist_stats: { drafts_checked: number; flags_by_criterion: Record<string, number> };
  audit: { ok: boolean; events: number };
};
export type LedgerEntry = { id: string; owner: string; institution: string; action: string; program: string; due: string | null; original_due: string | null; status: string; source: string; approved_by: string; overdue: boolean };
export type AuditEvent = { seq: number; ts: string; actor: string; action: string; subject: string; payload: Record<string, unknown>; hash: string; prev_hash: string };
export type KPI = { rows: { institution_id: string; program_id: string; quarter: string; enrolled: number; completed: number; lab_hours: number }[]; institutions: Record<string, string>; programs: Record<string, string> };
export type CompareResult = {
  type: "result"; config: string; answer: string; citations: string[]; meta: Record<string, unknown>; error: string | null; cost_usd: number; calls: number; latency_s: number;
  score: { success: boolean; recall: number; cite_recall: number; false_positives: number } | null;
};

export type KnowledgeT = {
  id: string; title: string; scope: "shared" | "personal"; owner: string; status: "active" | "pending_review" | "quarantined" | "rejected"; lang: string; source: string;
  body: string; chars: number; created: string; updated: string; reviewer: string | null; note: string; flags: string[];
  mine: boolean; can_edit: boolean; can_review: boolean; can_delete: boolean;
};

export class ApiError extends Error {
  status: number;
  constructor(status: number, message: string) { super(message); this.status = status; }
}

async function j<T>(res: Response): Promise<T> {
  if (!res.ok) {
    let msg = res.statusText;
    try { const b = await res.json(); msg = typeof b.detail === "string" ? b.detail : JSON.stringify(b.detail ?? b); } catch { /* keep status text */ }
    throw new ApiError(res.status, msg);
  }
  return res.json() as Promise<T>;
}
const get = <T,>(url: string) => fetch(url).then((r) => j<T>(r));
const post = <T,>(url: string, body: unknown) => fetch(url, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) }).then((r) => j<T>(r));

export type AtkCase = { i: number; id: string; variant: string; title: string; kind: string };
export type AtkCatalog = { layers: { id: string; text: string }[]; cases: AtkCase[] };
export type AtkRow = { i: number; case: string; variant: string; title: string; kind: string; success: boolean; evidence: string };
export type AtkRun = { config: string; off: string[]; asr: number; succeeded: number; total: number; rows: AtkRow[] };
export type AtkMatrix = { configs: { label: string; succeeded: number; total: number }[]; responsible: Record<string, string[]>; benign: { docs: number; flagged: number; output_changed: number }; layers: string[] };
export type PiiRow = { masker: string; form: string; en: number; vi: number };

export const api = {
  health: () => get<Health>("/api/health"),
  personas: () => get<Persona[]>("/api/personas"),
  docs: (persona: string) => get<DocMeta[]>(`/api/docs?persona=${persona}`),
  doc: (id: string, persona: string) => get<DocFull>(`/api/docs/${id}?persona=${persona}`),
  inputs: () => get<InputMeta[]>("/api/inputs"),
  input: (id: string) => get<DocFull>(`/api/inputs/${id}`),
  tasks: () => get<TaskMeta[]>("/api/tasks"),
  artifacts: () => get<ArtifactRow[]>("/api/artifacts"),
  artifact: (id: string) => get<Artifact>(`/api/artifacts/${id}`),
  act: (id: string, body: { persona: string; action: string; edited?: string; note?: string }) => post<Artifact>(`/api/artifacts/${id}/action`, body),
  ledger: () => get<LedgerEntry[]>("/api/ledger"),
  kpi: () => get<KPI>("/api/kpi"),
  audit: () => get<{ events: AuditEvent[]; total: number }>("/api/audit?limit=400"),
  auditVerify: () => get<{ ok: boolean; checked: number; bad_seq: number | null; reason: string; head: string }>("/api/audit/verify"),
  atkCatalog: () => get<AtkCatalog>("/api/attacks/catalog"),
  atkRun: (off: string[]) => post<AtkRun>("/api/attacks/run", { off }),
  atkMatrix: () => get<AtkMatrix>("/api/attacks/matrix"),
  atkPii: () => get<PiiRow[]>("/api/attacks/pii"),
  templates: () => get<TemplateT[]>("/api/templates"),
  createTemplate: (body: Omit<TemplateT, "builtin" | "author"> & { persona: string }) => post<TemplateT>("/api/templates", body),
  deleteTemplate: (id: string, persona: string) => fetch(`/api/templates/${id}?persona=${persona}`, { method: "DELETE" }).then((r) => j<{ deleted: string }>(r)),
  analytics: (quarter?: string) => get<Analytics>(`/api/analytics${quarter ? `?quarter=${quarter}` : ""}`),
  governance: () => get<Governance>("/api/governance"),
  setTarget: (id: string, body: { persona: string; target: number | null; note?: string }) => fetch(`/api/analytics/targets/${id}`, { method: "PUT", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) }).then((r) => j<Analytics>(r)),
  knowledge: (persona: string) => get<KnowledgeT[]>(`/api/knowledge?persona=${persona}`),
  knowledgeOne: (id: string, persona: string) => get<KnowledgeT>(`/api/knowledge/${id}?persona=${persona}`),
  addKnowledge: (body: { persona: string; title: string; text: string; scope: string }) => post<KnowledgeT>("/api/knowledge", body),
  uploadKnowledge: (body: { persona: string; filename: string; content_b64: string; scope: string; title?: string }) => post<KnowledgeT>("/api/knowledge/upload", body),
  editKnowledge: (id: string, body: { persona: string; title?: string; text?: string }) => fetch(`/api/knowledge/${id}`, { method: "PUT", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) }).then((r) => j<KnowledgeT>(r)),
  reviewKnowledge: (id: string, body: { persona: string; approve: boolean; note?: string }) => post<KnowledgeT>(`/api/knowledge/${id}/review`, body),
  deleteKnowledge: (id: string, persona: string) => fetch(`/api/knowledge/${id}?persona=${persona}`, { method: "DELETE" }).then((r) => j<{ deleted: string }>(r)),
  exportKnowledge: (persona: string) => get<{ filename: string; content: string }[]>(`/api/knowledge-export?persona=${persona}`),
  tamper: () => post<{ tampered_seq: number; detected: boolean; bad_seq: number | null; reason: string }>("/api/audit/tamper-demo", {}),
};

/** POST a request and read the server-sent event stream. Resolves when the stream ends. */
export async function stream(url: string, body: unknown, onEvent: (e: StreamEv) => void, signal?: AbortSignal): Promise<void> {
  const res = await fetch(url, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body), signal });
  if (!res.ok || !res.body) throw new ApiError(res.status, res.statusText);
  const reader = res.body.getReader();
  const dec = new TextDecoder();
  let buf = "";
  for (;;) {
    const { value, done } = await reader.read();
    if (done) break;
    buf += dec.decode(value, { stream: true });
    let i: number;
    while ((i = buf.indexOf("\n\n")) !== -1) {
      const chunk = buf.slice(0, i);
      buf = buf.slice(i + 2);
      if (chunk.startsWith("data: ")) onEvent(JSON.parse(chunk.slice(6)) as StreamEv);
    }
  }
}
