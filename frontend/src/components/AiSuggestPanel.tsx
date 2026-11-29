import { useEffect, useRef, useState } from "react";
import { Bot, Check, Cpu, Loader2, X } from "lucide-react";
import { api, formatCny } from "../api";
import type { AiStatus, AiSuggestionItem } from "../types";
import { CategorySelect } from "./CategorySelect";

interface AiSuggestPanelProps {
  categories: string[];
  customCategories: string[];
  onCreateCategory: (name: string) => Promise<string>;
  onRefresh: () => Promise<void>;
}

function readError(err: unknown): string {
  const raw = err instanceof Error ? err.message : String(err);
  try {
    const detail = (JSON.parse(raw) as { detail?: unknown }).detail;
    if (typeof detail === "string") return detail;
  } catch {
    /* not JSON */
  }
  return raw;
}

/**
 * Local-model fallback: asks the on-device Ollama model only when the user clicks,
 * then lists suggestions that become merchant rules only after "采纳".
 */
export function AiSuggestPanel({ categories, customCategories, onCreateCategory, onRefresh }: AiSuggestPanelProps) {
  const [status, setStatus] = useState<AiStatus | null>(null);
  const [items, setItems] = useState<AiSuggestionItem[]>([]);
  const [picked, setPicked] = useState<Record<number, string>>({});
  const [running, setRunning] = useState(false);
  const [elapsed, setElapsed] = useState(0);
  const [busyId, setBusyId] = useState<number | null>(null);
  const [message, setMessage] = useState<{ kind: "info" | "error"; text: string } | null>(null);
  const timer = useRef<number | null>(null);

  useEffect(() => {
    void api.getAiStatus().then(setStatus).catch(() => setStatus(null));
    void api.getAiSuggestions().then(setItems).catch(() => setItems([]));
    return () => {
      if (timer.current) window.clearInterval(timer.current);
    };
  }, []);

  async function handleGenerate() {
    setRunning(true);
    setMessage(null);
    setElapsed(0);
    const started = Date.now();
    timer.current = window.setInterval(() => setElapsed(Math.round((Date.now() - started) / 1000)), 500);
    try {
      const res = await api.generateAiSuggestions();
      setItems(res.pending);
      const parts = [`问了 ${res.asked} 个商户`, `给出建议 ${res.suggested} 个`];
      if (res.unsure) parts.push(`${res.unsure} 个模型也拿不准，留给你手动认领`);
      if (res.asked === 0) parts.splice(0, parts.length, "没有新的未分类商户需要问，之前问过的不会重复问");
      setMessage({
        kind: "info",
        text: `${parts.join("，")}。模型 ${res.model} 已从内存卸载${res.started_ollama ? "，临时启动的 Ollama 也已关闭" : ""}。`,
      });
    } catch (err) {
      setMessage({ kind: "error", text: readError(err) });
    } finally {
      if (timer.current) window.clearInterval(timer.current);
      timer.current = null;
      setRunning(false);
      void api.getAiStatus().then(setStatus).catch(() => undefined);
    }
  }

  async function handleAccept(item: AiSuggestionItem) {
    setBusyId(item.id);
    try {
      const chosen = picked[item.id] || item.suggested_category;
      await api.acceptAiSuggestion(item.id, chosen === item.suggested_category ? undefined : chosen);
      setItems((prev) => prev.filter((x) => x.id !== item.id));
      await onRefresh();
    } catch (err) {
      setMessage({ kind: "error", text: readError(err) });
    } finally {
      setBusyId(null);
    }
  }

  async function handleReject(item: AiSuggestionItem) {
    setBusyId(item.id);
    try {
      await api.rejectAiSuggestion(item.id);
      setItems((prev) => prev.filter((x) => x.id !== item.id));
    } catch (err) {
      setMessage({ kind: "error", text: readError(err) });
    } finally {
      setBusyId(null);
    }
  }

  const statusText = !status
    ? "正在检查本机 Ollama…"
    : !status.installed && !status.running
      ? "本机没装 Ollama，这个功能用不了"
      : status.running
        ? `Ollama 运行中${status.model ? ` · 将使用 ${status.model}` : ""}`
        : "Ollama 未运行，点按钮时会临时启动，用完自动关闭";

  return (
    <div className="mt-4 rounded-xl border border-violet-200 bg-violet-50/40 p-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="flex items-center gap-2.5">
          <div className="flex h-8 w-8 items-center justify-center rounded-xl bg-violet-100 text-violet-700">
            <Bot className="h-4 w-4" />
          </div>
          <div>
            <div className="text-sm font-semibold text-slate-900">让本机模型先猜一遍</div>
            <div className="flex items-center gap-1 text-[11px] text-slate-500">
              <Cpu className="h-3 w-3" />
              {statusText} · 只在本机运行，建议要你点「采纳」才生效
            </div>
          </div>
        </div>
        <button
          type="button"
          disabled={running || (status !== null && !status.installed && !status.running)}
          onClick={() => void handleGenerate()}
          className="inline-flex items-center gap-1.5 rounded-lg bg-violet-600 px-3 py-1.5 text-xs font-medium text-white transition hover:bg-violet-700 disabled:opacity-50"
        >
          {running ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <Bot className="h-3.5 w-3.5" />}
          {running ? `正在逐个判断… ${elapsed}s` : "用本地模型给建议"}
        </button>
      </div>

      {running && (
        <div className="mt-3 h-1 overflow-hidden rounded-full bg-violet-100">
          <div className="h-full w-1/3 animate-[aiSlide_1.2s_ease-in-out_infinite] rounded-full bg-violet-400" />
        </div>
      )}

      {message && (
        <div
          className={`mt-3 rounded-lg px-3 py-2 text-xs ${
            message.kind === "error" ? "bg-rose-50 text-rose-700" : "bg-white text-slate-600"
          }`}
        >
          {message.text}
        </div>
      )}

      {items.length > 0 && (
        <div className="mt-3 divide-y divide-violet-100 rounded-lg border border-violet-100 bg-white">
          {items.map((item) => {
            const chosen = picked[item.id] || item.suggested_category;
            const busy = busyId === item.id;
            return (
              <div
                key={item.id}
                className="flex flex-wrap items-center justify-between gap-3 px-4 py-2.5 text-xs transition-opacity"
                style={{ opacity: busy ? 0.5 : 1 }}
              >
                <div className="min-w-44 flex-1">
                  <div className="font-semibold text-slate-900">{item.sample_merchant}</div>
                  <div className="text-[11px] text-slate-500">
                    共 {item.tx_count} 笔 · 累计{" "}
                    <span className="font-semibold text-slate-800 tabular-nums">{formatCny(item.total_cents)}</span>
                    {item.sample_product ? ` · ${item.sample_product}` : ""}
                  </div>
                </div>
                <div className="flex items-center gap-2">
                  <span className="text-[11px] text-violet-600">模型建议</span>
                  <CategorySelect
                    size="sm"
                    disabled={busy}
                    value={chosen}
                    categories={categories}
                    customCategories={customCategories}
                    onChange={(next) => setPicked((prev) => ({ ...prev, [item.id]: next }))}
                    onCreateCategory={onCreateCategory}
                    className="min-w-36"
                  />
                  <button
                    type="button"
                    disabled={busy}
                    onClick={() => void handleAccept(item)}
                    className="inline-flex items-center gap-1 rounded-lg bg-emerald-600 px-3 py-1 font-medium text-white hover:bg-emerald-700 disabled:opacity-50"
                  >
                    <Check className="h-3.5 w-3.5" />
                    采纳
                  </button>
                  <button
                    type="button"
                    disabled={busy}
                    onClick={() => void handleReject(item)}
                    className="inline-flex items-center gap-1 rounded-full border border-slate-300 px-2.5 py-1 text-slate-600 hover:bg-slate-50 disabled:opacity-50"
                  >
                    <X className="h-3.5 w-3.5" />
                    忽略
                  </button>
                </div>
              </div>
            );
          })}
        </div>
      )}
    </div>
  );
}
