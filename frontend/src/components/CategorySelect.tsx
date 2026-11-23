import { useCallback, useMemo, useState } from "react";
import { createPortal } from "react-dom";
import { Check, ChevronDown, Plus, X } from "lucide-react";
import { useFloatingDropdown } from "./CustomSelect";

interface CategorySelectProps {
  value: string;
  categories: string[];
  customCategories?: string[];
  onChange: (category: string) => void;
  onCreateCategory?: (name: string) => Promise<string>;
  disabled?: boolean;
  size?: "sm" | "md";
  className?: string;
}

function extractApiErrorMessage(err: unknown): string {
  const raw = err instanceof Error ? err.message : "创建失败";
  try {
    const parsed = JSON.parse(raw) as { detail?: string };
    if (parsed.detail) return parsed.detail;
  } catch {
    // plain text error
  }
  return raw || "创建失败";
}

export function CategorySelect({
  value,
  categories,
  customCategories = [],
  onChange,
  onCreateCategory,
  disabled = false,
  size = "sm",
  className = "",
}: CategorySelectProps) {
  const [open, setOpen] = useState(false);
  const [creating, setCreating] = useState(false);
  const [newName, setNewName] = useState("");
  const [submitting, setSubmitting] = useState(false);
  const [errorMsg, setErrorMsg] = useState("");

  const close = useCallback(() => {
    setOpen(false);
    setCreating(false);
    setNewName("");
    setErrorMsg("");
  }, []);

  const { triggerRef, menuRef, menuStyle } = useFloatingDropdown({
    isOpen: open,
    onClose: close,
    minWidth: 224,
    maxMenuHeight: 330,
  });

  const customSet = useMemo(() => new Set(customCategories), [customCategories]);

  const sizeClass =
    size === "md" ? "px-3 py-1.5 text-sm font-medium" : "px-2.5 py-1 text-xs font-medium";

  async function handleCreateSubmit() {
    if (!onCreateCategory) return;
    const trimmed = newName.trim();
    if (!trimmed) {
      setErrorMsg("请输入分类名称");
      return;
    }
    setSubmitting(true);
    setErrorMsg("");
    try {
      const created = await onCreateCategory(trimmed);
      onChange(created);
      close();
    } catch (err) {
      setErrorMsg(extractApiErrorMessage(err));
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <>
      <button
        ref={triggerRef}
        type="button"
        disabled={disabled}
        aria-haspopup="listbox"
        aria-expanded={open}
        onClick={() => (open ? close() : setOpen(true))}
        className={`inline-flex items-center justify-between gap-2 rounded-lg border border-slate-200 bg-white text-slate-800 shadow-2xs transition hover:border-slate-300 hover:bg-slate-50/80 focus:border-emerald-500 focus:outline-none focus:ring-2 focus:ring-emerald-500/15 disabled:cursor-not-allowed disabled:opacity-50 ${sizeClass} ${className}`}
      >
        <span className="flex min-w-0 items-center gap-1.5">
          <span className="truncate">{value || "选择分类"}</span>
          {customSet.has(value) && (
            <span className="shrink-0 rounded bg-indigo-50 px-1 py-0.5 text-[9px] font-medium text-indigo-600">
              自定义
            </span>
          )}
        </span>
        <ChevronDown
          className={`h-3.5 w-3.5 shrink-0 text-slate-400 transition-transform ${
            open ? "rotate-180 text-slate-600" : ""
          }`}
        />
      </button>

      {open &&
        createPortal(
          <div
            ref={menuRef}
            role="listbox"
            style={menuStyle}
            onClick={(e) => e.stopPropagation()}
            onMouseDown={(e) => e.stopPropagation()}
            className="flex flex-col overflow-hidden rounded-xl border border-slate-200 bg-white shadow-xl shadow-slate-900/10 ring-1 ring-slate-900/5"
          >
            <div className="flex-1 overflow-y-auto py-1">
              {categories.map((cat) => {
                const selected = cat === value;
                const isCustom = customSet.has(cat);
                return (
                  <button
                    key={cat}
                    type="button"
                    role="option"
                    aria-selected={selected}
                    onClick={() => {
                      onChange(cat);
                      close();
                    }}
                    className={`flex w-full items-center justify-between gap-2 px-3 py-1.5 text-left text-xs transition ${
                      selected
                        ? "bg-emerald-50 font-semibold text-emerald-700"
                        : "text-slate-700 hover:bg-slate-50"
                    }`}
                  >
                    <span className="flex min-w-0 items-center gap-1.5">
                      <span className="truncate">{cat}</span>
                      {isCustom && (
                        <span className="shrink-0 rounded bg-indigo-50 px-1.5 py-0.5 text-[10px] font-medium text-indigo-600">
                          自定义
                        </span>
                      )}
                    </span>
                    {selected && <Check className="h-3.5 w-3.5 shrink-0 text-emerald-600" />}
                  </button>
                );
              })}
            </div>

            {onCreateCategory && (
              <div className="border-t border-slate-100 bg-slate-50/70 p-1.5">
                {!creating ? (
                  <button
                    type="button"
                    onClick={() => {
                      setCreating(true);
                      setErrorMsg("");
                    }}
                    className="flex w-full items-center gap-1.5 rounded-lg px-2.5 py-1.5 text-left text-xs font-medium text-emerald-700 transition hover:bg-emerald-50"
                  >
                    <Plus className="h-3.5 w-3.5 shrink-0" />
                    <span>新建自定义分类</span>
                  </button>
                ) : (
                  <div className="space-y-1.5 p-1">
                    <div className="flex items-center gap-1">
                      <input
                        type="text"
                        autoFocus
                        maxLength={24}
                        value={newName}
                        placeholder="输入分类名，如：学费"
                        onChange={(e) => {
                          setNewName(e.target.value);
                          if (errorMsg) setErrorMsg("");
                        }}
                        onKeyDown={(e) => {
                          if (e.key === "Enter") {
                            e.preventDefault();
                            void handleCreateSubmit();
                          } else if (e.key === "Escape") {
                            e.preventDefault();
                            e.stopPropagation();
                            setCreating(false);
                            setNewName("");
                            setErrorMsg("");
                          }
                        }}
                        className="min-w-0 flex-1 rounded-md border border-slate-300 bg-white px-2 py-1 text-xs text-slate-900 focus:border-emerald-500 focus:outline-none"
                      />
                      <button
                        type="button"
                        disabled={submitting}
                        onClick={() => {
                          setCreating(false);
                          setNewName("");
                          setErrorMsg("");
                        }}
                        className="rounded p-1 text-slate-400 hover:bg-slate-200/70 hover:text-slate-600"
                        title="取消"
                      >
                        <X className="h-3.5 w-3.5" />
                      </button>
                    </div>
                    {errorMsg && <div className="text-[11px] text-rose-600">{errorMsg}</div>}
                    <button
                      type="button"
                      disabled={submitting || !newName.trim()}
                      onClick={() => void handleCreateSubmit()}
                      className="w-full rounded-md bg-slate-900 px-2.5 py-1 text-xs font-medium text-white transition hover:bg-slate-700 disabled:opacity-50"
                    >
                      {submitting ? "正在创建..." : "创建并选用"}
                    </button>
                  </div>
                )}
              </div>
            )}
          </div>,
          document.body
        )}
    </>
  );
}
