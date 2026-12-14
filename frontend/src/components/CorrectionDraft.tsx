import { useState } from "react";
import { MAX_LENGTH } from "@/components/RequirementsInput";
import { suggestChange, type Proposal } from "@/lib/java-api";
import type { CaseAnalysis } from "@/lib/types";

type Props = {
  saved: CaseAnalysis;
  checking: boolean;
  onCheck: (text: string) => Promise<void>;
};

const button = "rounded-xl border border-accent/60 px-4 py-2 text-sm text-accent hover:bg-accent/10 disabled:opacity-50";

export default function CorrectionDraft({ saved, checking, onCheck }: Props) {
  const [proposal, setProposal] = useState<Proposal | null>(null);
  const [replacement, setReplacement] = useState("");
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");

  async function ask() {
    setLoading(true);
    setError("");
    try {
      const change = await suggestChange(saved);
      setProposal(change);
      setReplacement(change.after);
    } catch (failure) {
      setError(failure instanceof Error ? failure.message : "Не удалось получить правку.");
    } finally {
      setLoading(false);
    }
  }

  const original = saved.analysis.requirements;
  const draft = proposal ? original.replace(proposal.before, () => replacement) : original;
  const tooLong = draft.length > MAX_LENGTH;

  async function check() {
    setError("");
    try {
      await onCheck(draft);
    } catch (failure) {
      setError(failure instanceof Error ? failure.message : "Повторная проверка не удалась.");
    }
  }

  return <section aria-label="Правка требований" className="flex flex-col gap-3 rounded-xl border border-accent/30 bg-panel p-4 text-sm">
    <h2 className="font-semibold">Нарушено свойство модели</h2>
    <p className="text-foreground/75">Human-in-the-loop · Агент предложит правку. Вы решаете, менять ли требования.</p>
    {!proposal ? <button className={button + " self-start"} type="button" disabled={loading} onClick={ask}>
      {loading ? "Ищем причину…" : "Предложить исправление"}
    </button> : <>
      <p className="whitespace-pre-wrap break-words">{proposal.reason}</p>
      <div>Сейчас в требованиях
        <blockquote className="mt-1 whitespace-pre-wrap break-words border-l-2 border-amber-400 pl-3">{proposal.before}</blockquote>
      </div>
      <label>Предлагаемая замена
        <textarea className="mt-1 w-full rounded-lg border border-accent/40 bg-transparent p-3" rows={3}
          value={replacement} disabled={checking} onChange={event => setReplacement(event.target.value)} />
      </label>
      <details>
        <summary className="cursor-pointer">Полный текст после замены</summary>
        <p className="mt-2 whitespace-pre-wrap break-words">{draft}</p>
      </details>
      {tooLong && <p role="alert">Сократите текст на {draft.length - MAX_LENGTH} симв. Лимит требований — {MAX_LENGTH}.</p>}
      <p>Проверьте формулировку. До запуска повторного анализа модель и результат ниже относятся к исходному тексту.</p>
      <div className="flex flex-wrap gap-3">
        <button type="button" className={button} disabled={checking || tooLong || !replacement.trim() || draft === original} onClick={check}>
          {checking ? "Проверяем новую версию…" : "Применить и проверить снова"}
        </button>
        <button type="button" className={button} disabled={checking} onClick={() => { setProposal(null); setError(""); }}>Отклонить</button>
      </div>
    </>}
    {error && <p role="alert" className="text-red-400">{error}</p>}
  </section>;
}
