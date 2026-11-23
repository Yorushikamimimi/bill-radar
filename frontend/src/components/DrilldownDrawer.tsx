import { useCallback, useEffect, useState } from "react";
import {
  ArrowUpDown,
  Ban,
  BookmarkCheck,
  ChevronDown,
  ChevronUp,
  Home,
  X,
} from "lucide-react";
import { api, formatCny, formatMoney } from "../api";
import type { TransactionItem } from "../types";
import { CategorySelect } from "./CategorySelect";

export interface DrilldownFilter {
  title: string;
  subtitle?: string;
  category?: string;
  merchant?: string;
  role?: string;
  minCents?: number;
}

interface DrilldownDrawerProps {
  filter: DrilldownFilter | null;
  month: string;
  categoriesList: string[];
  customCategories: string[];
  onCreateCategory: (name: string) => Promise<string>;
  onClose: () => void;
  onRefreshLedger: () => Promise<void>;
}

const CHANNEL_LABELS: Record<string, string> = {
  wechat: "微信",
  alipay: "支付宝",
  bank_csv: "银行/海外卡",
};

export function DrilldownDrawer({
  filter,
  month,
  categoriesList,
  customCategories,
  onCreateCategory,
  onClose,
  onRefreshLedger,
}: DrilldownDrawerProps) {
  const [sort, setSort] = useState<"amount_desc" | "time_desc">("amount_desc");
  const [rows, setRows] = useState<TransactionItem[]>([]);
  const [loading, setLoading] = useState(false);
  const [busyTxId, setBusyTxId] = useState<number | null>(null);
  const [rememberMap, setRememberMap] = useState<Record<number, boolean>>({});
  const [expandedDetailIds, setExpandedDetailIds] = useState<Record<number, boolean>>({});

  const loadRows = useCallback(async () => {
    if (!filter) return;
    setLoading(true);
    try {
      const data = await api.getTransactions({
        month,
        channel: "all",
        role: filter.role ?? "active_expense",
        category: filter.category ?? "all",
        merchant: filter.merchant ?? "",
        min_cents: filter.minCents ?? 0,
        sort,
        q: "",
      });
      setRows(data);
    } finally {
      setLoading(false);
    }
  }, [filter, month, sort]);

  useEffect(() => {
    void loadRows();
  }, [loadRows]);

  if (!filter) return null;

  const totalNetCents = rows.reduce((acc, r) => acc + (r.effective_cny_cents || 0), 0);

  function getDefaultRemember(tx: TransactionItem): boolean {
    if (tx.id in rememberMap) {
      return rememberMap[tx.id];
    }
    if (tx.is_aggregator && !tx.sub_merchant_key) {
      return false;
    }
    return tx.category === "其他消费";
  }

  async function handleClassify(
    tx: TransactionItem,
    nextCategory: string,
    opts?: { remember?: boolean; scope?: "auto" | "merchant" | "sub_merchant" }
  ) {
    const remember = opts?.remember ?? getDefaultRemember(tx);
    const scope: "auto" | "merchant" | "sub_merchant" =
      opts?.scope ??
      (tx.is_aggregator ? (tx.sub_merchant_key ? "sub_merchant" : "merchant") : "auto");

    setBusyTxId(tx.id);
    try {
      await api.classifyTransaction(tx.id, nextCategory, remember, scope);
      await onRefreshLedger();
      await loadRows();
    } finally {
      setBusyTxId(null);
    }
  }

  async function handleFlag(tx: TransactionItem, nextFlag: "normal" | "non_expense" | "fixed_large") {
    setBusyTxId(tx.id);
    try {
      await api.flagTransaction(tx.id, nextFlag);
      await onRefreshLedger();
      await loadRows();
    } finally {
      setBusyTxId(null);
    }
  }

  function toggleDetails(txId: number) {
    setExpandedDetailIds((prev) => ({ ...prev, [txId]: !prev[txId] }));
  }

  return (
    <div className="fixed inset-0 z-50 flex justify-end bg-slate-900/40 backdrop-blur-xs">
      <div className="flex-1" onClick={onClose} />
      <aside className="flex h-full w-full max-w-2xl flex-col bg-white shadow-2xl">
        {/* Drawer Header */}
        <div className="flex items-start justify-between border-b border-slate-200 px-6 py-4">
          <div>
            <h3 className="text-base font-bold text-slate-900">{filter.title}</h3>
            <p className="mt-0.5 text-xs text-slate-500">
              {filter.subtitle || (month === "all" ? "全部已导入月份" : month)} · 共{" "}
              <span className="font-semibold text-slate-800">{rows.length}</span> 笔 · 合计净计入{" "}
              <span className="font-semibold text-slate-900 tabular-nums">
                {formatCny(totalNetCents)}
              </span>
            </p>
          </div>
          <div className="flex items-center gap-2">
            <button
              type="button"
              onClick={() => setSort((s) => (s === "amount_desc" ? "time_desc" : "amount_desc"))}
              className="inline-flex items-center gap-1.5 rounded-lg border border-slate-300 bg-white px-2.5 py-1.5 text-xs font-medium text-slate-700 hover:bg-slate-50"
            >
              <ArrowUpDown className="h-3.5 w-3.5" />
              {sort === "amount_desc" ? "按金额从大到小" : "按时间最新"}
            </button>
            <button
              type="button"
              onClick={onClose}
              className="rounded-lg p-1.5 text-slate-400 hover:bg-slate-100 hover:text-slate-700"
            >
              <X className="h-5 w-5" />
            </button>
          </div>
        </div>

        {/* Drawer Body */}
        <div className="flex-1 space-y-2.5 overflow-y-auto bg-slate-50 p-5">
          {loading && rows.length === 0 ? (
            <div className="rounded-2xl border border-slate-200 bg-white p-10 text-center text-xs text-slate-400">
              正在加载明细...
            </div>
          ) : rows.length === 0 ? (
            <div className="rounded-2xl border border-slate-200 bg-white p-10 text-center text-xs text-slate-500">
              当前筛选条件下暂无有效消费明细（已修改分类或排除的流水已自动刷新）。
            </div>
          ) : (
            rows.map((tx) => {
              const rawProduct = String(tx.raw_payload?.product || "");
              const isRememberChecked = getDefaultRemember(tx);
              const isBusy = busyTxId === tx.id;
              const detailsOpen = Boolean(expandedDetailIds[tx.id]);
              const canQuickRememberRule =
                tx.category_source === "rule" &&
                (Boolean(tx.sub_merchant_key) || (!tx.is_aggregator && Boolean(tx.norm_merchant)));

              return (
                <div
                  key={tx.id}
                  className="rounded-2xl border border-slate-200 bg-white p-3.5 shadow-2xs transition hover:border-slate-300"
                >
                  {/* Primary Header: Cleaned Title + Minimized Platform/Time + Amount */}
                  <div className="flex items-start justify-between gap-3">
                    <div className="min-w-0 flex-1">
                      <div className="text-sm leading-snug font-semibold break-words text-slate-900">
                        {tx.display_title}
                      </div>

                      <div className="mt-1 flex flex-wrap items-center gap-1.5 text-[11px] text-slate-400">
                        <span className="tabular-nums text-slate-500">{tx.tx_time.slice(0, 16)}</span>
                        {tx.platform_tag && (
                          <span className="rounded bg-slate-100 px-1.5 py-0.5 text-[10px] text-slate-500">
                            {tx.platform_tag}
                          </span>
                        )}
                        <span className="rounded bg-slate-100 px-1.5 py-0.5 text-[10px] text-slate-500">
                          {CHANNEL_LABELS[tx.channel] || tx.channel}
                        </span>
                        {tx.display_subtitle && (
                          <span className="max-w-52 truncate text-slate-500">
                            {tx.display_subtitle}
                          </span>
                        )}
                        {tx.category_source === "merchant_rule" && (
                          <span className="rounded bg-emerald-50 px-1.5 py-0.5 text-[10px] font-medium text-emerald-700">
                            已记忆
                          </span>
                        )}
                        {tx.category_source === "tx_override" && (
                          <span className="rounded bg-blue-50 px-1.5 py-0.5 text-[10px] font-medium text-blue-700">
                            手动
                          </span>
                        )}
                        {tx.user_flag === "fixed_large" && (
                          <span className="rounded bg-indigo-50 px-1.5 py-0.5 text-[10px] font-medium text-indigo-700">
                            固定大额
                          </span>
                        )}
                        {tx.user_flag === "non_expense" && (
                          <span className="rounded bg-rose-50 px-1.5 py-0.5 text-[10px] font-medium text-rose-700">
                            非消费
                          </span>
                        )}
                      </div>
                    </div>

                    <div className="shrink-0 text-right">
                      <div className="text-base font-bold text-slate-900 tabular-nums">
                        {formatCny(tx.effective_cny_cents)}
                      </div>
                      {tx.orig_currency !== "CNY" && (
                        <div className="text-[11px] text-indigo-600 tabular-nums">
                          {formatMoney(tx.orig_amount_cents, tx.orig_currency)}
                        </div>
                      )}
                      {tx.effective_cny_base_cents !== tx.effective_cny_cents && (
                        <div className="text-[11px] text-slate-400 line-through tabular-nums">
                          {formatCny(tx.effective_cny_base_cents)}
                        </div>
                      )}
                    </div>
                  </div>

                  {/* Single Clean Action Bar */}
                  <div className="mt-2.5 flex flex-wrap items-center justify-between gap-2 border-t border-slate-100 pt-2.5">
                    <div className="flex flex-wrap items-center gap-2.5">
                      <CategorySelect
                        size="sm"
                        disabled={isBusy}
                        value={tx.category}
                        categories={categoriesList}
                        customCategories={customCategories}
                        onCreateCategory={onCreateCategory}
                        onChange={(nextCat) => void handleClassify(tx, nextCat)}
                        className="min-w-32"
                      />

                      {tx.is_aggregator && tx.sub_merchant_label ? (
                        <label
                          className="flex cursor-pointer items-center gap-1.5 text-[11px] text-slate-600"
                          title={`仅记住「${tx.sub_merchant_label}」，不会锁死整个${tx.platform_tag || tx.norm_merchant}平台`}
                        >
                          <input
                            type="checkbox"
                            checked={isRememberChecked}
                            onChange={(e) =>
                              setRememberMap((prev) => ({ ...prev, [tx.id]: e.target.checked }))
                            }
                            className="h-3.5 w-3.5 rounded border-slate-300 text-emerald-600"
                          />
                          <span>记住「{tx.sub_merchant_label}」</span>
                        </label>
                      ) : tx.is_aggregator ? (
                        <label
                          className="flex cursor-pointer items-center gap-1.5 text-[11px] text-slate-500"
                          title="聚合平台包含多品类消费，默认仅修改本笔"
                        >
                          <input
                            type="checkbox"
                            checked={isRememberChecked}
                            onChange={(e) =>
                              setRememberMap((prev) => ({ ...prev, [tx.id]: e.target.checked }))
                            }
                            className="h-3.5 w-3.5 rounded border-slate-300 text-emerald-600"
                          />
                          <span>{isRememberChecked ? "记住整平台" : "仅改本笔"}</span>
                        </label>
                      ) : (
                        <label className="flex cursor-pointer items-center gap-1.5 text-[11px] text-slate-600">
                          <input
                            type="checkbox"
                            checked={isRememberChecked}
                            onChange={(e) =>
                              setRememberMap((prev) => ({ ...prev, [tx.id]: e.target.checked }))
                            }
                            className="h-3.5 w-3.5 rounded border-slate-300 text-emerald-600"
                          />
                          <span>记住该商户</span>
                        </label>
                      )}
                    </div>

                    <button
                      type="button"
                      onClick={() => toggleDetails(tx.id)}
                      className="inline-flex items-center gap-1 rounded-lg border border-slate-200 bg-white px-2.5 py-1 text-[11px] font-medium text-slate-600 transition hover:bg-slate-50"
                    >
                      <span>详情</span>
                      {detailsOpen ? (
                        <ChevronUp className="h-3.5 w-3.5" />
                      ) : (
                        <ChevronDown className="h-3.5 w-3.5" />
                      )}
                    </button>
                  </div>

                  {/* Collapsible Details, Raw Metadata & Secondary Actions */}
                  {detailsOpen && (
                    <div className="mt-2.5 space-y-2.5 rounded-xl bg-slate-50 p-3 text-[11px] text-slate-600">
                      <div className="space-y-1">
                        {rawProduct && rawProduct !== "/" && (
                          <div className="break-all">
                            <span className="text-slate-400">原始商品：</span>
                            <span className="text-slate-700">{rawProduct}</span>
                          </div>
                        )}
                        <div className="flex flex-wrap gap-x-4 gap-y-1">
                          <span>
                            <span className="text-slate-400">交易对方：</span>
                            <span className="text-slate-700">{tx.raw_merchant}</span>
                          </span>
                          <span>
                            <span className="text-slate-400">支付方式：</span>
                            <span className="text-slate-700">
                              {tx.payment_method || tx.account_label || "-"}
                            </span>
                          </span>
                          <span>
                            <span className="text-slate-400">状态：</span>
                            <span className="text-slate-700">{tx.raw_status || "-"}</span>
                          </span>
                        </div>
                        {tx.raw_remark && tx.raw_remark !== "/" && (
                          <div>
                            <span className="text-slate-400">备注：</span>
                            <span className="text-slate-700">{tx.raw_remark}</span>
                          </div>
                        )}
                        {tx.external_tx_id && (
                          <div className="break-all">
                            <span className="text-slate-400">流水单号：</span>
                            <span className="font-mono text-slate-600">{tx.external_tx_id}</span>
                          </div>
                        )}
                      </div>

                      <div className="flex flex-wrap items-center gap-1.5 border-t border-slate-200/80 pt-2">
                        <button
                          type="button"
                          disabled={isBusy}
                          onClick={() =>
                            void handleFlag(
                              tx,
                              tx.user_flag === "non_expense" ? "normal" : "non_expense"
                            )
                          }
                          className={`inline-flex items-center gap-1 rounded-lg border px-2 py-1 text-[11px] font-medium transition ${
                            tx.user_flag === "non_expense"
                              ? "border-rose-300 bg-rose-50 text-rose-700"
                              : "border-slate-200 bg-white text-slate-600 hover:bg-rose-50 hover:text-rose-700"
                          }`}
                        >
                          <Ban className="h-3 w-3" />
                          {tx.user_flag === "non_expense" ? "取消非消费" : "标为非消费"}
                        </button>

                        <button
                          type="button"
                          disabled={isBusy}
                          onClick={() =>
                            void handleFlag(
                              tx,
                              tx.user_flag === "fixed_large" ? "normal" : "fixed_large"
                            )
                          }
                          className={`inline-flex items-center gap-1 rounded-lg border px-2 py-1 text-[11px] font-medium transition ${
                            tx.user_flag === "fixed_large"
                              ? "border-indigo-300 bg-indigo-50 text-indigo-700"
                              : "border-slate-200 bg-white text-slate-600 hover:bg-indigo-50 hover:text-indigo-700"
                          }`}
                        >
                          <Home className="h-3 w-3" />
                          {tx.user_flag === "fixed_large" ? "取消固定大额" : "固定大额/房租"}
                        </button>

                        {canQuickRememberRule && (
                          <button
                            type="button"
                            disabled={isBusy}
                            onClick={() =>
                              void handleClassify(tx, tx.category, {
                                remember: true,
                                scope: tx.sub_merchant_key ? "sub_merchant" : "auto",
                              })
                            }
                            className="inline-flex items-center gap-1 rounded-lg border border-emerald-200 bg-emerald-50 px-2 py-1 text-[11px] font-medium text-emerald-700 hover:bg-emerald-100 disabled:opacity-50"
                          >
                            <BookmarkCheck className="h-3 w-3" />
                            记住当前分类「{tx.category}」
                          </button>
                        )}
                      </div>

                      <div className="space-y-1 border-t border-slate-200/80 pt-2">
                        <div className="text-[10px] font-semibold uppercase tracking-wide text-slate-400">
                          规则判定轨迹
                        </div>
                        {tx.rule_trace.length === 0 ? (
                          <div>按系统词库分类为「{tx.category}」，全额计入真实净花销。</div>
                        ) : (
                          tx.rule_trace.map((step, idx) => (
                            <div key={idx}>
                              <span className="font-semibold text-slate-800">
                                [{step.rule_id}] {step.summary}：
                              </span>
                              {step.detail}
                            </div>
                          ))
                        )}
                      </div>
                    </div>
                  )}
                </div>
              );
            })
          )}
        </div>
      </aside>
    </div>
  );
}
