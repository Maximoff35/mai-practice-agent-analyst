import { fireEvent, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, expect, it, vi } from "vitest";
import Home from "@/app/page";
import { makeResult } from "./fixtures";

const original = { case_id: "one", model_fingerprint: "first", analysis: makeResult(), accepted: false };
const proposal = { before: "отмена", after: "новое правило", reason: "Проверьте отмену" };
const ok = (body: unknown) => ({ ok: true, json: async () => body }) as Response;

beforeEach(() => {
  vi.stubGlobal("fetch", vi.fn().mockResolvedValueOnce(ok(original)));
});

async function start() {
  render(<Home />);
  await userEvent.type(screen.getByLabelText("Описание поведения системы"), original.analysis.requirements);
  await userEvent.click(screen.getByRole("button", { name: "Проанализировать" }));
  await screen.findByRole("tablist");
}

async function preview() {
  vi.mocked(fetch).mockResolvedValueOnce(ok(proposal));
  await start();
  await userEvent.click(screen.getByText("Предложить исправление"));
  expect(await screen.findByLabelText("Предлагаемая замена")).toHaveValue(proposal.after);
  expect(fetch).toHaveBeenLastCalledWith("/api/v2/cases/one/suggest", expect.anything());
}

it("отклонение не выполняет анализ и не удаляет исходную версию", async () => {
  await preview();
  await userEvent.click(screen.getByText("Отклонить"));
  expect(fetch).toHaveBeenCalledTimes(2);
  expect(screen.getByText(original.analysis.requirements)).toBeInTheDocument();
  expect(screen.queryByLabelText("Предлагаемая замена")).not.toBeInTheDocument();
});

it("заменяет только цитату, сохраняет буквальный текст и проверяет лишь после подтверждения", async () => {
  await preview();
  const field = screen.getByLabelText("Предлагаемая замена");
  fireEvent.change(field, { target: { value: "я".repeat(4000) } });
  expect(screen.getByText("Применить и проверить снова")).toBeDisabled();
  expect(screen.getByRole("alert")).toHaveTextContent("4000");
  await userEvent.clear(field);
  expect(screen.getByText("Применить и проверить снова")).toBeDisabled();
  await userEvent.type(field, "правка $&");
  expect(fetch).toHaveBeenCalledTimes(2);
  const requirements = "Заявка и правка $&";
  vi.mocked(fetch).mockResolvedValueOnce(ok({ ...original, case_id: "two", analysis: makeResult({ requirements }) }))
    .mockResolvedValueOnce({ ok: true, status: 204 } as Response);
  await userEvent.click(screen.getByText("Применить и проверить снова"));
  expect(await screen.findByText(requirements)).toBeInTheDocument();
  expect(fetch).toHaveBeenNthCalledWith(3, "/api/v2/cases", expect.objectContaining({ body: JSON.stringify({ requirements }) }));
  expect(fetch).toHaveBeenNthCalledWith(4, "/api/v2/cases/one", expect.objectContaining({ method: "DELETE" }));
});

it("при сбое повторного анализа сохраняет черновик и первый результат", async () => {
  await preview();
  vi.mocked(fetch).mockRejectedValueOnce(new Error());
  await userEvent.click(screen.getByText("Применить и проверить снова"));
  expect(await screen.findByRole("alert")).toBeInTheDocument();
  expect(screen.getByLabelText("Предлагаемая замена")).toHaveValue(proposal.after);
  expect(screen.getByText(original.analysis.requirements)).toBeInTheDocument();
  expect(fetch).toHaveBeenCalledTimes(3);
});

it("показывает модуль и настройки отдельно для каждого свойства", async () => {
  await start();
  vi.mocked(fetch).mockResolvedValueOnce(ok([
    { property: "first", tla: "ModuleOne", cfg: "Inv1" },
    { property: "second", tla: "ModuleTwo", cfg: "Inv2" },
  ]));
  await userEvent.click(screen.getByRole("tab", { name: "TLA+" }));
  expect(await screen.findByText("ModuleOne")).toBeInTheDocument();
  await userEvent.selectOptions(screen.getByRole("combobox"), "1");
  expect(screen.getByText("ModuleTwo")).toBeInTheDocument();
  expect(screen.getByText("Inv2")).toBeInTheDocument();
  expect(fetch).toHaveBeenLastCalledWith("/api/v2/cases/one/specifications", expect.anything());
});
