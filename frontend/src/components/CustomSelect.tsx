import { useCallback, useEffect, useRef, useState, type CSSProperties } from "react";
import { createPortal } from "react-dom";
import { Check, ChevronDown } from "lucide-react";

export interface SelectOption {
  value: string;
  label: string;
}

interface FloatingDropdownArgs {
  isOpen: boolean;
  onClose: () => void;
  minWidth?: number;
  maxMenuHeight?: number;
}

/**
 * Shared viewport-safe Portal dropdown positioning and outside/scroll dismiss hook.
 */
export function useFloatingDropdown({
  isOpen,
  onClose,
  minWidth = 160,
  maxMenuHeight = 300,
}: FloatingDropdownArgs) {
  const triggerRef = useRef<HTMLButtonElement | null>(null);
  const menuRef = useRef<HTMLDivElement | null>(null);
  const [menuStyle, setMenuStyle] = useState<CSSProperties>({});

  const updatePosition = useCallback(() => {
    const el = triggerRef.current;
    if (!el) return;
    const rect = el.getBoundingClientRect();
    const vw = window.innerWidth;
    const vh = window.innerHeight;
    const desiredWidth = Math.min(Math.max(rect.width, minWidth), vw - 16);
    const left = Math.min(Math.max(8, rect.left), Math.max(8, vw - desiredWidth - 8));
    const spaceBelow = vh - rect.bottom - 8;
    const spaceAbove = rect.top - 8;
    const openUp = spaceBelow < 240 && spaceAbove > spaceBelow;
    const maxHeight = Math.max(140, Math.min(maxMenuHeight, openUp ? spaceAbove : spaceBelow));

    const nextStyle: CSSProperties = {
      position: "fixed",
      left,
      minWidth: desiredWidth,
      maxWidth: vw - 16,
      maxHeight,
      zIndex: 70,
      ...(openUp ? { bottom: vh - rect.top + 6 } : { top: rect.bottom + 6 }),
    };
    setMenuStyle(nextStyle);
  }, [maxMenuHeight, minWidth]);

  useEffect(() => {
    if (!isOpen) return;
    updatePosition();

    function handleMouseDown(e: MouseEvent) {
      const target = e.target;
      if (!(target instanceof Node)) return;
      if (triggerRef.current?.contains(target)) return;
      if (menuRef.current?.contains(target)) return;
      onClose();
    }

    function handleKeyDown(e: KeyboardEvent) {
      if (e.key === "Escape") {
        e.stopPropagation();
        onClose();
      }
    }

    function handleScroll(e: Event) {
      const target = e.target;
      if (target instanceof Node && menuRef.current?.contains(target)) {
        return;
      }
      onClose();
    }

    function handleResize() {
      onClose();
    }

    document.addEventListener("mousedown", handleMouseDown);
    document.addEventListener("keydown", handleKeyDown);
    window.addEventListener("scroll", handleScroll, true);
    window.addEventListener("resize", handleResize);
    return () => {
      document.removeEventListener("mousedown", handleMouseDown);
      document.removeEventListener("keydown", handleKeyDown);
      window.removeEventListener("scroll", handleScroll, true);
      window.removeEventListener("resize", handleResize);
    };
  }, [isOpen, onClose, updatePosition]);

  return { triggerRef, menuRef, menuStyle };
}

interface CustomSelectProps {
  value: string;
  options: SelectOption[];
  onChange: (value: string) => void;
  disabled?: boolean;
  size?: "sm" | "md";
  className?: string;
  placeholder?: string;
}

export function CustomSelect({
  value,
  options,
  onChange,
  disabled = false,
  size = "sm",
  className = "",
  placeholder = "请选择",
}: CustomSelectProps) {
  const [open, setOpen] = useState(false);
  const close = useCallback(() => setOpen(false), []);
  const { triggerRef, menuRef, menuStyle } = useFloatingDropdown({
    isOpen: open,
    onClose: close,
    minWidth: 152,
    maxMenuHeight: 280,
  });

  const activeOption = options.find((opt) => opt.value === value);
  const sizeClass =
    size === "md" ? "px-3 py-1.5 text-sm font-medium" : "px-2.5 py-1 text-xs font-medium";

  return (
    <>
      <button
        ref={triggerRef}
        type="button"
        disabled={disabled}
        aria-haspopup="listbox"
        aria-expanded={open}
        onClick={() => setOpen((v) => !v)}
        className={`inline-flex items-center justify-between gap-2 rounded-lg border border-slate-200 bg-white text-slate-800 shadow-2xs transition hover:border-slate-300 hover:bg-slate-50/80 focus:border-emerald-500 focus:outline-none focus:ring-2 focus:ring-emerald-500/15 disabled:cursor-not-allowed disabled:opacity-50 ${sizeClass} ${className}`}
      >
        <span className="truncate">{activeOption ? activeOption.label : placeholder}</span>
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
            className="flex flex-col overflow-hidden rounded-xl border border-slate-200 bg-white py-1 shadow-xl shadow-slate-900/10 ring-1 ring-slate-900/5"
          >
            <div className="flex-1 overflow-y-auto py-0.5">
              {options.map((opt) => {
                const selected = opt.value === value;
                return (
                  <button
                    key={opt.value}
                    type="button"
                    role="option"
                    aria-selected={selected}
                    onClick={() => {
                      onChange(opt.value);
                      setOpen(false);
                    }}
                    className={`flex w-full items-center justify-between gap-2 px-3 py-1.5 text-left text-xs transition ${
                      selected
                        ? "bg-emerald-50 font-semibold text-emerald-700"
                        : "text-slate-700 hover:bg-slate-50"
                    }`}
                  >
                    <span className="truncate">{opt.label}</span>
                    {selected && <Check className="h-3.5 w-3.5 shrink-0 text-emerald-600" />}
                  </button>
                );
              })}
            </div>
          </div>,
          document.body
        )}
    </>
  );
}
