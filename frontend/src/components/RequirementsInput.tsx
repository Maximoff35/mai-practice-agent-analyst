"use client";

import type { ReactNode } from "react";

type RequirementsInputProps = {
  value: string;
  onChange: (value: string) => void;
  action?: ReactNode;
  disabled?: boolean;
};

export const MAX_LENGTH = 4000;

export default function RequirementsInput({
  value,
  onChange,
  action,
  disabled = false,
}: RequirementsInputProps) {
  return (
    <div className="flex flex-col gap-2">
      <div className="flex items-center justify-between gap-4">
        <label
          htmlFor="requirements"
          className="text-sm font-medium text-foreground/80"
        >
          Описание поведения системы
        </label>
        {action}
      </div>

      <textarea
        id="requirements"
        value={value}
        disabled={disabled}
        maxLength={MAX_LENGTH}
        onChange={(event) => onChange(event.target.value)}
        placeholder="Например: заявку согласовывают, затем отменяют, но система всё равно позволяет её исполнить. Опишите участников, состояния, события и правила переходов обычным текстом."
        className="console-scrollbar min-h-[230px] w-full resize-none rounded-xl border border-foreground/15 bg-foreground/[0.04] px-4 py-3 pr-6 text-sm leading-relaxed text-foreground/80 shadow-sm outline-none transition-colors duration-300 placeholder:text-foreground/30 focus:border-accent/70 focus:bg-input focus:ring-2 focus:ring-accent/15"
      />

      <div className="flex justify-between text-xs text-foreground/50">
        <span>Текст будет передан агенту для построения модели.</span>
        <span>
          {value.length} / {MAX_LENGTH}
        </span>
      </div>
    </div>
  );
}
