import { useEffect, useState } from "react";
import { specifications, type Specification } from "@/lib/java-api";

export default function Specifications({ caseId }: { caseId?: string }) {
  const [items, setItems] = useState<Specification[]>([]);
  const [index, setIndex] = useState(0);
  const [error, setError] = useState("");

  useEffect(() => {
    if (!caseId) return;
    let active = true;
    specifications(caseId).then(
      data => { if (active) setItems(data); },
      failure => { if (active) setError(failure.message); },
    );
    return () => { active = false; };
  }, [caseId]);

  if (!caseId) return <p>Для просмотра спецификации запустите новый анализ.</p>;
  if (error) return <p role="alert">{error}</p>;
  if (!items.length) return <p role="status">Загружаем спецификацию…</p>;
  return <section className="flex min-w-0 flex-col gap-3 text-sm">
    <h2 className="text-lg font-semibold">Спецификация TLA+</h2>
    <p>Из модели для каждого свойства строится отдельный модуль. TLC проверяет его с настройками из Model.cfg.</p>
    <label>Свойство
      <select className="ml-3 max-w-full rounded-lg bg-panel p-2" value={index} onChange={event => setIndex(Number(event.target.value))}>
        {items.map((item, i) => <option key={item.property} value={i}>{item.property}</option>)}
      </select>
    </label>
    <pre className="console-scrollbar max-h-96 overflow-auto rounded-xl bg-panel p-4">{items[index].tla}</pre>
    <h3>Model.cfg</h3>
    <pre className="console-scrollbar max-h-40 overflow-auto rounded-xl bg-panel p-4">{items[index].cfg}</pre>
  </section>;
}
