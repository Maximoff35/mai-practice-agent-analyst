"use client";

import { useState, type FormEvent } from "react";
import RequirementsInput from "@/components/RequirementsInput";
import ConfirmDialog from "@/components/ConfirmDialog";
import CorrectionDraft from "@/components/CorrectionDraft";
import { ModelCardSkeleton } from "@/components/ModelCard";
import AnalysisTabs from "@/components/AnalysisTabs";
import InterpretationCard from "@/components/InterpretationCard";
import { analyzeCaseRequirements, deleteCase } from "@/lib/java-api";
import type { AnalysisResult, CaseAnalysis } from "@/lib/types";

const EXAMPLE_TEXT =
  "Заявка имеет статус Created, Approved, Cancelled или Executed и признаки approved и cancelled. " +
  "Изначально статус Created, оба признака false. " +
  "Approve разрешён только в Created и задаёт Approved и approved=true. " +
  "Cancel разрешён в Created или Approved и задаёт Cancelled и cancelled=true, не меняя approved. " +
  "Execute разрешён при approved=true независимо от статуса и задаёт Executed. " +
  "Запрещено состояние status=Executed при cancelled=true. Проверь именно эти правила без исправлений.";

type FormState = "idle" | "loading" | "error" | "success";

export default function Home() {
  const [requirements, setRequirements] = useState("");
  const [formState, setFormState] = useState<FormState>("idle");
  const [errorMessage, setErrorMessage] = useState<string | null>(null);
  const [result, setResult] = useState<AnalysisResult | null>(null);
  const [savedCase, setSavedCase] = useState<CaseAnalysis | null>(null);
  const [cleanupError, setCleanupError] = useState<string | null>(null);
  const [confirmingExample, setConfirmingExample] = useState(false);
  const [confirmingReanalysis, setConfirmingReanalysis] = useState(false);
  const [editing, setEditing] = useState(true);
  const [checkingDraft, setCheckingDraft] = useState(false);

  async function checkDraft(text: string) {
    setCheckingDraft(true);
    try {
      const next = await analyzeCaseRequirements(text);
      invalidateJava();
      setRequirements(text);
      setResult(next.analysis);
      setSavedCase(next.saved);
    } finally {
      setCheckingDraft(false);
    }
  }

  function handleExampleClick() {
    if (requirements.trim()) {
      setConfirmingExample(true);
      return;
    }
    setRequirements(EXAMPLE_TEXT);
  }

  function confirmExample() {
    setRequirements(EXAMPLE_TEXT);
    setConfirmingExample(false);
  }

  async function runAnalysis(text: string) {
    setFormState("loading");
    setErrorMessage(null);
    setResult(null);
    invalidateJava();

    try {
      const analysis = await analyzeCaseRequirements(text);
      setResult(analysis.analysis);
      setSavedCase(analysis.saved);
      setFormState("success");
      setEditing(false);
    } catch (error) {
      setResult(null);
      setFormState("error");
      setErrorMessage(
        error instanceof Error
          ? error.message
          : "Не удалось выполнить анализ. Попробуйте ещё раз.",
      );
    }
  }

  function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();

    const trimmed = requirements.trim();
    if (!trimmed) {
      setFormState("error");
      setErrorMessage("Опишите поведение системы — поле не должно быть пустым.");
      return;
    }

    if (result) {
      setConfirmingReanalysis(true);
      return;
    }

    void runAnalysis(trimmed);
  }

  function confirmReanalysis() {
    setConfirmingReanalysis(false);
    void runAnalysis(requirements.trim());
  }

  function refineRequirements() {
    invalidateJava();
    setRequirements(result?.requirements ?? requirements);
    setEditing(true);
    setFormState("idle");
    setErrorMessage(null);
  }

  function invalidateJava() {
    setSavedCase(null);
    if (savedCase) void deleteCase(savedCase.case_id).catch(() => setCleanupError("Сервер не подтвердил удаление старого кейса. В интерфейсе его принятие сброшено; старые серверные данные хранятся не более часа."));
  }

  return (
    <main className="mx-auto flex w-full max-w-[62rem] flex-1 flex-col gap-6 px-4 py-8 sm:gap-8 sm:px-6 sm:py-12">
      <header className="flex flex-col gap-2">
        <h1 className="flex flex-wrap items-center gap-2 text-xl font-semibold sm:text-2xl">
          <span className="flex items-baseline leading-none text-accent">
            <span className="text-[1.75rem] font-extrabold">S</span>
            <span className="text-[0.875rem] font-bold">AI</span>
          </span>
          <span>Проверка поведения системы</span>
        </h1>
        <p className="text-sm leading-relaxed text-foreground/60">
          Опишите поведение системы обычным текстом. Агент переведёт описание в
          формальную модель состояний и переходов, а model checker проверит её
          свойства и найдёт последовательности, приводящие к ошибке.
        </p>
      </header>
      {cleanupError && <p role="alert" className="text-sm text-amber-400">{cleanupError}</p>}

      {editing ? (
        <section className="flex flex-col gap-4 p-6">
          {result && (
            <p className="rounded-lg border border-accent/20 bg-accent/5 px-3 py-2 text-xs leading-relaxed text-foreground/65">
              Ниже показан результат предыдущего анализа. Изменённый текст
              будет проверен заново после подтверждения и заменит старый
              результат.
            </p>
          )}
          <form onSubmit={handleSubmit} className="flex flex-col gap-4">
            <RequirementsInput
              value={requirements}
              onChange={setRequirements}
              disabled={formState === "loading"}
              action={
                <button
                  type="button"
                  onClick={handleExampleClick}
                  disabled={formState === "loading"}
                  className="rounded-xl border border-foreground/20 px-4 py-2.5 text-sm text-foreground/60 transition-colors duration-300 hover:border-accent/50 hover:text-accent disabled:cursor-not-allowed disabled:opacity-40"
                >
                  Подставить пример
                </button>
              }
            />

            <div className="flex flex-wrap items-center gap-3">
              <button
                type="submit"
                disabled={formState === "loading" || !requirements.trim()}
                className="inline-flex items-center justify-center gap-2 rounded-xl border border-accent/60 bg-accent/10 px-6 py-2.5 text-sm font-medium text-accent transition-colors duration-300 hover:bg-accent/20 disabled:cursor-not-allowed disabled:border-accent/25 disabled:bg-transparent disabled:text-accent/30"
              >
                {formState === "loading" ? (
                  <>
                    <svg
                      viewBox="0 0 16 16"
                      fill="none"
                      aria-hidden="true"
                      className="h-4 w-4 animate-spin"
                    >
                      <circle
                        cx="8"
                        cy="8"
                        r="6"
                        stroke="currentColor"
                        strokeWidth="2"
                        className="opacity-25"
                      />
                      <path
                        d="M14 8a6 6 0 0 0-6-6"
                        stroke="currentColor"
                        strokeWidth="2"
                        strokeLinecap="round"
                      />
                    </svg>
                    Анализируем…
                  </>
                ) : (
                  "Проанализировать"
                )}
              </button>
            </div>
          </form>

          {formState === "error" && errorMessage && (
            <p className="text-sm text-red-400/90" role="alert">
              {errorMessage}
            </p>
          )}
        </section>
      ) : (
        <section className="flex flex-col gap-4 p-6">
          <div className="flex flex-wrap items-center gap-3">
            <button
              type="button"
              disabled={checkingDraft}
              onClick={() => {
                invalidateJava();
                setEditing(true);
                setFormState("idle");
                setErrorMessage(null);
              }}
              className="inline-flex w-fit items-center gap-2 rounded-xl border border-accent/60 bg-accent/10 px-6 py-2.5 text-sm font-medium text-accent transition-colors duration-300 hover:bg-accent/20"
            >
              <span aria-hidden="true" className="text-base leading-none">
                +
              </span>
              Новая модель
            </button>

            <button
              type="button"
              disabled={checkingDraft}
              onClick={refineRequirements}
              className="inline-flex w-fit items-center gap-2 rounded-xl border border-accent/60 bg-accent/15 px-6 py-2.5 text-sm font-medium text-accent transition-colors duration-300 hover:bg-accent/25"
            >
              Уточнить требования и проверить снова
            </button>
          </div>

          <div className="flex flex-col gap-2">
            <span className="text-sm font-medium text-foreground/80">
              Текст текущего анализа
            </span>
            <p className="console-scrollbar max-h-56 overflow-y-auto whitespace-pre-wrap rounded-xl border border-foreground/15 bg-transparent px-4 py-3 pr-6 text-sm leading-relaxed text-foreground/75">
              {result?.requirements ?? requirements}
            </p>
          </div>
          {savedCase && savedCase.mode !== "recorded" && result?.verification_result.status === "PROPERTY_VIOLATED" &&
            <CorrectionDraft key={savedCase.case_id} saved={savedCase} checking={checkingDraft} onCheck={checkDraft} />}
        </section>
      )}

      {formState === "loading" ? (
        <ModelCardSkeleton />
      ) : (
        result && <>
          {editing && <section className="flex flex-col gap-2 px-6">
            <h2 className="text-sm font-medium">Текст предыдущего анализа</h2>
            <p className="max-h-56 overflow-y-auto break-words whitespace-pre-wrap text-sm text-foreground/75">
              {result.requirements}
            </p>
          </section>}
          <InterpretationCard model={result.behavioral_model} />
          <AnalysisTabs key={savedCase?.case_id ?? "legacy"} result={result} savedCase={editing ? null : savedCase} />
        </>
      )}

      {confirmingExample && (
        <ConfirmDialog
          title="Заменить текст?"
          message="В поле описания уже есть текст. Он будет полностью заменён примером описания поведения системы."
          confirmLabel="Заменить"
          cancelLabel="Отмена"
          onConfirm={confirmExample}
          onCancel={() => setConfirmingExample(false)}
        />
      )}

      {confirmingReanalysis && (
        <ConfirmDialog
          title="Запустить новый анализ?"
          message="Построенная модель и результат проверки будут заменены новым анализом текущего описания."
          confirmLabel="Проанализировать"
          cancelLabel="Отмена"
          onConfirm={confirmReanalysis}
          onCancel={() => setConfirmingReanalysis(false)}
        />
      )}
    </main>
  );
}
