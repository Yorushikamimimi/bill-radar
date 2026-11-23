import { useCallback, useEffect, useState } from "react";
import {
  Ban,
  BookmarkCheck,
  ChevronRight,
  Home,
  RotateCcw,
  Search,
  ShieldCheck,
  Tag,
  Trash2,
  Undo2,
  X,
} from "lucide-react";
import { api, formatCny, formatMoney } from "../api";
import type { TransactionItem } from "../types";
import { CategorySelect } from "./CategorySelect";
import { CustomSelect } from "./CustomSelect";

interface TransactionsTabProps {
  month: string;
  categoriesList: string[];
  customCategories: string[];
  onCreateCategory: (name: string) => Promise<string>;
  onRefresh: () => Promise<void>;
}

const ROLE_META: Record<string, { label: string; badgeClass: string }> = {
  net_expense: { label: "计入净支出", badgeClass: "bg-slate-100 text-slate-800" },
  net_income: { label: "收入", badgeClass: "bg-emerald-50 text-emerald-700" },
  prepaid_transit: { label: "交通预充值", badgeClass: "bg-sky-50 text-sky-700" },
  fixed_large: { label: "固定大额(房租等)", badgeClass: "bg-indigo-50 text-indigo-700" },
  excluded_dup: { label: "剔除·跨渠道重复", badgeClass: "bg-emerald-100 text-emerald-800" },
  excluded_invalid: { label: "剔除·失效/0元", badgeClass: "bg-slate-100 text-slate-500" },
  excluded_internal: { label: "剔除·还款/内部", badgeClass: "bg-slate-100 text-slate-600" },
  excluded_refunded: { label: "已全额退款冲减", badgeClass: "bg-purple-50 text-purple-700" },
  excluded_user: { label: "剔除·人工非消费", badgeClass: "bg-rose-50 text-rose-700" },
};

const CHANNEL_LABELS: Record<string, string> = {
  wechat: "微信",
  alipay: "支付宝",
  bank_csv: "银行/海外卡",
};

const CATEGORY_SOURCE_BADGE: Record<string, { label: string; cls: string }> = {
  merchant_rule: { label: "记忆", cls: "bg-emerald-50 text-emerald-700" },
  keyword_rule: { label: "自定", cls: "bg-indigo-50 text-indigo-700" },
  tx_override: { label: "手动", cls: "bg-blue-50 text-blue-700" },
};

export function TransactionsTab({
  month,
  categoriesList,
  customCategories,
  onCreateCategory,
  onRefresh,
}: TransactionsTabProps) {
  const [channel, setChannel] = useState("all");
  const [role, setRole] = useState("all");
  const [category, setCategory] = useState("all");
  const [sort, setSort] = useState<"time_desc" | "amount_desc">("time_desc");
  const [q, setQ] = useState("");
  const [rows, setRows] = useState<TransactionItem[]>([]);
  const [selected, setSelected] = useState<TransactionItem | null>(null);
  const [loading, setLoading] = useState(false);
  const [busy, setBusy] = useState(false);
  const [rememberMerchant, setRememberMerchant] = useState(true);
  const [rememberAggPlatformMap, setRememberAggPlatformMap] = useState<Record<number, boolean>>({});

  // Keyword rule mini-form inside slide-over drawer
  const [kwFormOpen, setKwFormOpen] = useState(false);
  const [kwInput, setKwInput] = useState("");
  const [kwCategory, setKwCategory] = useState("");

  const loadRows = useCallback(async () => {
    setLoading(true);
    try {
      const data = await api.getTransactions({
        month,
        channel,
        role,
        category,
        sort,
        q,
      });
      setRows(data);
      setSelected((prev) => (prev ? data.find((d) => d.id === prev.id) || null : null));
    } finally {
      setLoading(false);
    }
  }, [month, channel, role, category, sort, q]);

  useEffect(() => {
    void loadRows();
  }, [loadRows]);

  useEffect(() => {
    if (!selected) return;
    setKwInput((selected.sub_merchant_label || selected.raw_merchant || "").slice(0, 32));
    setKwCategory(selected.category || categoriesList[0] || "餐饮与外卖");
    setKwFormOpen(false);
  }, [selected?.id]);

  useEffect(() => {
    if (!selected) return;
    function handleWindowKeyDown(e: KeyboardEvent) {
      if (e.key === "Escape") {
        setSelected(null);
      }
    }
    window.addEventListener("keydown", handleWindowKeyDown);
    return () => window.removeEventListener("keydown", handleWindowKeyDown);
  }, [selected]);

  function getEffectiveRemember(tx: TransactionItem): {
    remember: boolean;
    scope: "auto" | "merchant" | "sub_merchant";
  } {
    if (tx.is_aggregator) {
      if (tx.sub_merchant_key) {
        return { remember: rememberMerchant, scope: "sub_merchant" };
      }
      return {
        remember: Boolean(rememberAggPlatformMap[tx.id]),
        scope: "merchant",
      };
    }
    return { remember: rememberMerchant, scope: "auto" };
  }

  async function handleClassify(
    tx: TransactionItem,
    nextCat: string,
    forceRemember?: boolean,
    forceScope?: "auto" | "merchant" | "sub_merchant"
  ) {
    const cfg = getEffectiveRemember(tx);
    const remember = forceRemember ?? cfg.remember;
    const scope = forceScope ?? cfg.scope;
    setBusy(true);
    try {
      await api.classifyTransaction(tx.id, nextCat, remember, scope);
      await onRefresh();
      await loadRows();
    } finally {
      setBusy(false);
    }
  }

  async function handleClearOverride(tx: TransactionItem) {
    setBusy(true);
    try {
      await api.clearTransactionCategoryOverride(tx.id);
      await onRefresh();
      await loadRows();
    } finally {
      setBusy(false);
    }
  }

  async function handleDeleteMatchedMerchantRule(ruleId: number) {
    setBusy(true);
    try {
      await api.deleteMerchantRule(ruleId);
      await onRefresh();
      await loadRows();
    } finally {
      setBusy(false);
    }
  }

  async function handleSaveKeywordRule() {
    const trimmed = kwInput.trim();
    if (!trimmed || !kwCategory) return;
    setBusy(true);
    try {
      await api.upsertKeywordRule(trimmed, kwCategory);
      setKwFormOpen(false);
      await onRefresh();
      await loadRows();
    } finally {
      setBusy(false);
    }
  }

  async function handleFlag(
    tx: TransactionItem,
    nextFlag: "normal" | "non_expense" | "fixed_large" | "force_expense"
  ) {
    setBusy(true);
    try {
      await api.flagTransaction(tx.id, nextFlag);
      await onRefresh();
      await loadRows();
    } finally {
      setBusy(false);
    }
  }

  const selectedCanRestoreExcluded =
    selected !== null &&
    selected.direction === "expense" &&
    ((selected.accounting_role.startsWith("excluded_") && selected.user_flag !== "non_expense") ||
      selected.user_flag === "force_expense");

  return (
    <div className="space-y-4">
      {/* Filter Toolbar */}
      <div className="flex flex-wrap items-center gap-3 rounded-2xl border border-slate-200 bg-white p-4 shadow-xs">
        <div className="relative min-w-52 flex-1">
          <Search className="pointer-events-none absolute left-3 top-2.5 h-4 w-4 text-slate-400" />
          <input
            type="text"
            placeholder="搜索商户、商品说明或备注..."
            value={q}
            onChange={(e) => setQ(e.target.value)}
            className="w-full rounded-lg border border-slate-300 py-1.5 pl-9 pr-3 text-sm focus:border-emerald-500 focus:outline-none"
          />
        </div>

        <CustomSelect
          size="md"
          value={category}
          onChange={setCategory}
          options={[
            { value: "all", label: "全部消费分类" },
            ...categoriesList.map((cat) => ({ value: cat, label: cat })),
          ]}
          className="min-w-36"
        />

        <CustomSelect
          size="md"
          value={channel}
          onChange={setChannel}
          options={[
            { value: "all", label: "全部渠道" },
            { value: "wechat", label: "微信" },
            { value: "alipay", label: "支付宝" },
            { value: "bank_csv", label: "银行/海外卡" },
          ]}
          className="min-w-32"
        />

        <CustomSelect
          size="md"
          value={role}
          onChange={setRole}
          options={[
            { value: "all", label: "全部账务状态" },
            { value: "active_expense", label: "仅看有效净支出（含预充/固定大额）" },
            { value: "excluded", label: "仅看被剔除/冲减流水" },
            { value: "pending", label: "仅看待复核流水" },
          ]}
          className="min-w-40"
        />

        <CustomSelect
          size="md"
          value={sort}
          onChange={(val) => setSort(val as "time_desc" | "amount_desc")}
          options={[
            { value: "time_desc", label: "按时间最新" },
            { value: "amount_desc", label: "按金额从大到小" },
          ]}
          className="min-w-32"
        />
      </div>

      {/* Full-Width Transactions Table (Click Row to Open Fixed Slide-Over Drawer) */}
      <div className="overflow-x-auto rounded-2xl border border-slate-200 bg-white shadow-xs">
        <table className="w-full text-left text-xs">
          <thead className="border-b border-slate-200 bg-slate-50 text-slate-500">
            <tr>
              <th className="px-4 py-3 font-medium">时间</th>
              <th className="px-4 py-3 font-medium">渠道</th>
              <th className="px-4 py-3 font-medium">商户 / 商品</th>
              <th className="px-4 py-3 font-medium">分类（可直接改类）</th>
              <th className="px-4 py-3 font-medium">状态</th>
              <th className="px-4 py-3 text-right font-medium">原金额</th>
              <th className="px-4 py-3 text-right font-medium">净计入人民币</th>
              <th className="w-10 px-3 py-3 text-right font-medium" />
            </tr>
          </thead>
          <tbody className="divide-y divide-slate-100">
            {loading && rows.length === 0 ? (
              <tr>
                <td colSpan={8} className="px-4 py-8 text-center text-slate-400">
                  正在加载流水...
                </td>
              </tr>
            ) : rows.length === 0 ? (
              <tr>
                <td colSpan={8} className="px-4 py-8 text-center text-slate-400">
                  无匹配流水记录
                </td>
              </tr>
            ) : (
              rows.map((tx) => {
                const meta = ROLE_META[tx.accounting_role] || {
                  label: tx.accounting_role,
                  badgeClass: "bg-slate-100 text-slate-700",
                };
                const srcBadge = CATEGORY_SOURCE_BADGE[tx.category_source];
                const isSelected = selected?.id === tx.id;
                return (
                  <tr
                    key={tx.id}
                    onClick={() => setSelected(tx)}
                    className={`cursor-pointer transition hover:bg-slate-50 ${
                      isSelected ? "bg-emerald-50/70" : ""
                    }`}
                  >
                    <td className="whitespace-nowrap px-4 py-3 text-slate-600 tabular-nums">
                      {tx.tx_time.slice(0, 16)}
                    </td>
                    <td className="whitespace-nowrap px-4 py-3 text-slate-600">
                      {CHANNEL_LABELS[tx.channel] || tx.channel}
                    </td>
                    <td className="px-4 py-3 font-medium text-slate-900">
                      <div className="flex flex-wrap items-center gap-1.5">
                        <span>{tx.display_title}</span>
                        {tx.platform_tag && (
                          <span className="rounded bg-slate-100 px-1.5 py-0.5 text-[10px] font-normal text-slate-500">
                            {tx.platform_tag}
                          </span>
                        )}
                      </div>
                      {tx.orig_currency !== "CNY" && (
                        <span className="mt-0.5 inline-block rounded bg-indigo-50 px-1.5 py-0.5 text-[10px] text-indigo-700">
                          {tx.effective_fx_source === "native" ? "账单实付汇率" : "参考汇率"}{" "}
                          {tx.effective_fx_rate}
                        </span>
                      )}
                    </td>
                    <td className="whitespace-nowrap px-4 py-2.5 text-slate-600">
                      {tx.direction === "expense" ? (
                        <div
                          onClick={(e) => e.stopPropagation()}
                          className="inline-flex items-center gap-1.5"
                        >
                          <CategorySelect
                            size="sm"
                            disabled={busy}
                            value={tx.category}
                            categories={categoriesList}
                            customCategories={customCategories}
                            onCreateCategory={onCreateCategory}
                            onChange={(nextCat) => void handleClassify(tx, nextCat, false, "auto")}
                            className="min-w-28"
                          />
                          {srcBadge && (
                            <span
                              className={`rounded px-1.5 py-0.5 text-[10px] font-medium ${srcBadge.cls}`}
                            >
                              {srcBadge.label}
                            </span>
                          )}
                        </div>
                      ) : (
                        <span>{tx.category}</span>
                      )}
                    </td>
                    <td className="whitespace-nowrap px-4 py-3">
                      <span className={`rounded-full px-2 py-0.5 font-medium ${meta.badgeClass}`}>
                        {meta.label}
                      </span>
                      {tx.is_pending_review === 1 && (
                        <span className="ml-1 rounded-full bg-amber-100 px-1.5 py-0.5 text-[10px] font-medium text-amber-800">
                          待复核
                        </span>
                      )}
                    </td>
                    <td className="whitespace-nowrap px-4 py-3 text-right text-slate-500 tabular-nums">
                      {formatMoney(tx.orig_amount_cents, tx.orig_currency)}
                    </td>
                    <td className="whitespace-nowrap px-4 py-3 text-right font-semibold text-slate-900 tabular-nums">
                      {formatCny(tx.effective_cny_cents)}
                    </td>
                    <td className="px-3 py-3 text-right text-slate-400">
                      <ChevronRight className="inline h-4 w-4" />
                    </td>
                  </tr>
                );
              })
            )}
          </tbody>
        </table>
      </div>

      {/* Viewport-Fixed Slide-Over Inspector & Rule Correction Drawer */}
      {selected && (
        <div className="fixed inset-0 z-50 flex justify-end bg-slate-900/35 backdrop-blur-xs">
          <div className="flex-1" onClick={() => setSelected(null)} />
          <aside className="flex h-full w-full max-w-lg flex-col bg-white shadow-2xl">
            <div className="flex items-center justify-between border-b border-slate-200 px-5 py-4">
              <div className="flex items-center gap-2 text-sm font-bold text-slate-900">
                <ShieldCheck className="h-4 w-4 text-emerald-600" />
                <span>证据链与手动改类</span>
              </div>
              <button
                type="button"
                onClick={() => setSelected(null)}
                className="rounded-lg p-1.5 text-slate-400 hover:bg-slate-100 hover:text-slate-700"
              >
                <X className="h-5 w-5" />
              </button>
            </div>

            <div className="flex-1 space-y-4 overflow-y-auto bg-slate-50 p-5 text-xs">
              {/* Transaction Metadata Summary */}
              <div className="rounded-2xl border border-slate-200 bg-white p-4 shadow-2xs">
                <div className="flex items-start justify-between gap-3">
                  <div className="min-w-0 flex-1">
                    <div className="flex flex-wrap items-center gap-1.5 text-sm font-bold text-slate-900">
                      <span className="break-words">{selected.display_title}</span>
                      {selected.platform_tag && (
                        <span className="rounded bg-slate-100 px-1.5 py-0.5 text-[10px] font-normal text-slate-500">
                          {selected.platform_tag}
                        </span>
                      )}
                    </div>
                    <div className="mt-1 text-[11px] text-slate-500 tabular-nums">
                      {selected.tx_time.slice(0, 19)} ·{" "}
                      {CHANNEL_LABELS[selected.channel] || selected.channel}
                    </div>
                  </div>
                  <div className="shrink-0 text-right">
                    <div className="text-base font-bold text-slate-900 tabular-nums">
                      {formatCny(selected.effective_cny_cents)}
                    </div>
                    {selected.orig_currency !== "CNY" && (
                      <div className="text-[11px] text-indigo-600 tabular-nums">
                        {formatMoney(selected.orig_amount_cents, selected.orig_currency)}
                      </div>
                    )}
                  </div>
                </div>

                <div className="mt-3 space-y-1 border-t border-slate-100 pt-2.5 text-[11px] text-slate-600">
                  <div>
                    <span className="text-slate-400">交易对方：</span>
                    {selected.raw_merchant} · 标准化：
                    <span className="font-mono">{selected.norm_merchant}</span>
                  </div>
                  {Boolean(selected.raw_payload?.product) &&
                    String(selected.raw_payload.product) !== "/" && (
                      <div className="break-all">
                        <span className="text-slate-400">原始商品：</span>
                        {String(selected.raw_payload.product)}
                      </div>
                    )}
                  <div>
                    <span className="text-slate-400">付款方式：</span>
                    {selected.payment_method || "-"} · <span className="text-slate-400">状态：</span>
                    {selected.raw_status || "-"}
                  </div>
                  {selected.raw_remark && selected.raw_remark !== "/" && (
                    <div>
                      <span className="text-slate-400">备注：</span>
                      {selected.raw_remark}
                    </div>
                  )}
                  {selected.external_tx_id && (
                    <div className="break-all">
                      <span className="text-slate-400">流水单号：</span>
                      <span className="font-mono text-slate-600">{selected.external_tx_id}</span>
                    </div>
                  )}
                </div>
              </div>

              {/* Category & Rule Correction Editor */}
              {selected.direction === "expense" && (
                <div className="space-y-3 rounded-2xl border border-slate-200 bg-white p-4 shadow-2xs">
                  <div className="font-semibold text-slate-800">快速改类与规则修正</div>

                  <div className="flex flex-wrap items-center gap-2.5">
                    <CategorySelect
                      size="sm"
                      disabled={busy}
                      value={selected.category}
                      categories={categoriesList}
                      customCategories={customCategories}
                      onCreateCategory={onCreateCategory}
                      onChange={(nextCat) => void handleClassify(selected, nextCat)}
                      className="min-w-36 flex-1"
                    />
                    {selected.is_aggregator && !selected.sub_merchant_key ? (
                      <label
                        className="flex cursor-pointer items-center gap-1.5 text-[11px] text-slate-500"
                        title="聚合平台包含多品类消费，默认仅改本笔"
                      >
                        <input
                          type="checkbox"
                          checked={Boolean(rememberAggPlatformMap[selected.id])}
                          onChange={(e) =>
                            setRememberAggPlatformMap((prev) => ({
                              ...prev,
                              [selected.id]: e.target.checked,
                            }))
                          }
                          className="h-3.5 w-3.5 rounded border-slate-300 text-emerald-600"
                        />
                        <span>
                          {rememberAggPlatformMap[selected.id] ? "记住整平台" : "仅改本笔"}
                        </span>
                      </label>
                    ) : (
                      <label className="flex cursor-pointer items-center gap-1.5 text-[11px] text-slate-600">
                        <input
                          type="checkbox"
                          checked={rememberMerchant}
                          onChange={(e) => setRememberMerchant(e.target.checked)}
                          className="h-3.5 w-3.5 rounded border-slate-300 text-emerald-600"
                        />
                        <span>
                          {selected.sub_merchant_label
                            ? `记住「${selected.sub_merchant_label}」`
                            : "记住商户"}
                        </span>
                      </label>
                    )}
                  </div>

                  {/* Quick Actions: Remember / Clear Override / Delete Matched Rule */}
                  <div className="flex flex-wrap items-center gap-2">
                    {selected.category_source !== "merchant_rule" &&
                      (Boolean(selected.sub_merchant_key) ||
                        (!selected.is_aggregator && Boolean(selected.norm_merchant))) && (
                        <button
                          type="button"
                          disabled={busy}
                          onClick={() =>
                            void handleClassify(
                              selected,
                              selected.category,
                              true,
                              selected.sub_merchant_key ? "sub_merchant" : "auto"
                            )
                          }
                          className="inline-flex items-center gap-1 rounded-lg bg-emerald-50 px-2.5 py-1 text-[11px] font-medium text-emerald-700 hover:bg-emerald-100 disabled:opacity-50"
                        >
                          <BookmarkCheck className="h-3.5 w-3.5" />
                          记住「{selected.sub_merchant_label || selected.norm_merchant}」→{" "}
                          {selected.category}
                        </button>
                      )}

                    {selected.category_source === "tx_override" && (
                      <button
                        type="button"
                        disabled={busy}
                        onClick={() => void handleClearOverride(selected)}
                        className="inline-flex items-center gap-1 rounded-lg border border-blue-200 bg-blue-50 px-2.5 py-1 text-[11px] font-medium text-blue-700 hover:bg-blue-100 disabled:opacity-50"
                      >
                        <Undo2 className="h-3.5 w-3.5" />
                        恢复自动分类
                      </button>
                    )}

                    {selected.category_source === "merchant_rule" &&
                      selected.matched_merchant_rule_id != null && (
                        <button
                          type="button"
                          disabled={busy}
                          onClick={() =>
                            void handleDeleteMatchedMerchantRule(selected.matched_merchant_rule_id!)
                          }
                          className="inline-flex items-center gap-1 rounded-lg border border-rose-200 bg-rose-50 px-2.5 py-1 text-[11px] font-medium text-rose-700 hover:bg-rose-100 disabled:opacity-50"
                        >
                          <Trash2 className="h-3.5 w-3.5" />
                          删除此记忆规则
                        </button>
                      )}

                    <button
                      type="button"
                      onClick={() => setKwFormOpen((v) => !v)}
                      className="inline-flex items-center gap-1 rounded-lg border border-slate-200 bg-slate-50 px-2.5 py-1 text-[11px] font-medium text-slate-700 hover:bg-slate-100"
                    >
                      <Tag className="h-3.5 w-3.5 text-indigo-600" />
                      按关键词新建规则
                    </button>
                  </div>

                  {/* Inline Keyword Rule Creator */}
                  {kwFormOpen && (
                    <div className="space-y-2 rounded-xl border border-indigo-200 bg-indigo-50/40 p-3">
                      <div className="text-[11px] font-medium text-indigo-900">
                        当商户名或商品名包含以下关键词时，优先按此分类（高于系统词库）
                      </div>
                      <div className="flex flex-wrap items-center gap-2">
                        <input
                          type="text"
                          maxLength={32}
                          value={kwInput}
                          onChange={(e) => setKwInput(e.target.value)}
                          placeholder="输入关键词，如：超市"
                          className="min-w-32 flex-1 rounded-lg border border-slate-300 bg-white px-2.5 py-1 text-xs text-slate-900 focus:border-indigo-500 focus:outline-none"
                        />
                        <CategorySelect
                          size="sm"
                          disabled={busy}
                          value={kwCategory}
                          categories={categoriesList}
                          customCategories={customCategories}
                          onCreateCategory={onCreateCategory}
                          onChange={setKwCategory}
                          className="min-w-32"
                        />
                        <button
                          type="button"
                          disabled={busy || !kwInput.trim()}
                          onClick={() => void handleSaveKeywordRule()}
                          className="rounded-lg bg-indigo-600 px-3 py-1 text-xs font-medium text-white hover:bg-indigo-700 disabled:opacity-50"
                        >
                          保存关键词规则
                        </button>
                      </div>
                    </div>
                  )}

                  {/* Accounting Role / Exclusion Override Controls */}
                  <div className="border-t border-slate-100 pt-2.5">
                    <div className="mb-1.5 text-[11px] font-semibold text-slate-700">
                      账务状态修正（如系统误剔除 / 非消费 / 固定大额）
                    </div>
                    <div className="flex flex-wrap gap-2">
                      <button
                        type="button"
                        disabled={busy}
                        onClick={() =>
                          void handleFlag(
                            selected,
                            selected.user_flag === "non_expense" ? "normal" : "non_expense"
                          )
                        }
                        className={`inline-flex items-center gap-1 rounded-lg border px-2.5 py-1 text-[11px] font-medium ${
                          selected.user_flag === "non_expense"
                            ? "border-rose-300 bg-rose-50 text-rose-700"
                            : "border-slate-200 bg-white text-slate-600 hover:bg-rose-50 hover:text-rose-700"
                        }`}
                      >
                        <Ban className="h-3.5 w-3.5" />
                        {selected.user_flag === "non_expense" ? "取消非消费标记" : "标为非消费"}
                      </button>

                      <button
                        type="button"
                        disabled={busy}
                        onClick={() =>
                          void handleFlag(
                            selected,
                            selected.user_flag === "fixed_large" ? "normal" : "fixed_large"
                          )
                        }
                        className={`inline-flex items-center gap-1 rounded-lg border px-2.5 py-1 text-[11px] font-medium ${
                          selected.user_flag === "fixed_large"
                            ? "border-indigo-300 bg-indigo-50 text-indigo-700"
                            : "border-slate-200 bg-white text-slate-600 hover:bg-indigo-50 hover:text-indigo-700"
                        }`}
                      >
                        <Home className="h-3.5 w-3.5" />
                        {selected.user_flag === "fixed_large" ? "取消固定大额" : "标为固定大额/房租"}
                      </button>

                      {selectedCanRestoreExcluded && (
                        <button
                          type="button"
                          disabled={busy}
                          onClick={() =>
                            void handleFlag(
                              selected,
                              selected.user_flag === "force_expense" ? "normal" : "force_expense"
                            )
                          }
                          className={`inline-flex items-center gap-1 rounded-lg border px-2.5 py-1 text-[11px] font-medium ${
                            selected.user_flag === "force_expense"
                              ? "border-emerald-300 bg-emerald-50 text-emerald-700"
                              : "border-amber-300 bg-amber-50 text-amber-800 hover:bg-amber-100"
                          }`}
                        >
                          <RotateCcw className="h-3.5 w-3.5" />
                          {selected.user_flag === "force_expense"
                            ? "取消强制计入"
                            : "误剔除？恢复计入净支出"}
                        </button>
                      )}
                    </div>
                  </div>
                </div>
              )}

              {/* Rule Trace Audit */}
              <div className="rounded-2xl border border-slate-200 bg-white p-4 shadow-2xs">
                <div className="mb-2 font-semibold text-slate-700">命中规则轨迹</div>
                {selected.rule_trace.length === 0 ? (
                  <div className="rounded-xl bg-slate-50 p-3 text-slate-500">
                    正常单笔消费，未触发剔除或冲减规则，按全额计入真实净花销。
                  </div>
                ) : (
                  <div className="space-y-2">
                    {selected.rule_trace.map((step, i) => (
                      <div key={i} className="rounded-xl border border-slate-100 bg-slate-50 p-3">
                        <div className="font-semibold text-slate-800">
                          [{step.rule_id}] {step.summary}
                        </div>
                        <p className="mt-1 leading-relaxed text-slate-600">{step.detail}</p>
                      </div>
                    ))}
                  </div>
                )}
              </div>
            </div>
          </aside>
        </div>
      )}
    </div>
  );
}
