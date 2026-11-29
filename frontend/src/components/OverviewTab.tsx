import { useEffect, useRef, useState } from "react";
import {
  BarChart,
  Bar,
  XAxis,
  YAxis,
  Tooltip,
  ResponsiveContainer,
  Cell,
} from "recharts";
import {
  Ban,
  BookmarkCheck,
  ChevronDown,
  ChevronRight,
  Coins,
  Download,
  Flame,
  Home,
  SlidersHorizontal,
  Sparkles,
  Store,
  Target,
  Trash2,
} from "lucide-react";
import { api, formatCny, formatMoney } from "../api";
import type {
  FxActiveEntry,
  KeywordRuleItem,
  LargeExpenseItem,
  MerchantRuleItem,
  OverviewData,
  WaterfallStep,
} from "../types";
import { AiSuggestPanel } from "./AiSuggestPanel";
import { CategorySelect } from "./CategorySelect";
import { CustomSelect } from "./CustomSelect";
import { DrilldownDrawer, type DrilldownFilter } from "./DrilldownDrawer";

interface OverviewTabProps {
  overview: OverviewData;
  fxEntries: FxActiveEntry[];
  categoriesList: string[];
  customCategories: string[];
  merchantRules: MerchantRuleItem[];
  keywordRules: KeywordRuleItem[];
  selectedMonth: string;
  onSelectMonth: (month: string) => Promise<void>;
  largeThresholdCents: number;
  onChangeLargeThreshold: (cents: number) => Promise<void>;
  onCreateCategory: (name: string) => Promise<string>;
  onDeleteCategory: (name: string) => Promise<void>;
  onRefresh: () => Promise<void>;
  onJumpToReviews: () => void;
  onJumpToSubs: () => void;
}

const THRESHOLD_OPTIONS: { label: string; cents: number }[] = [
  { label: "Top 10", cents: 0 },
  { label: "≥¥100", cents: 10000 },
  { label: "≥¥300", cents: 30000 },
  { label: "≥¥500", cents: 50000 },
  { label: "≥¥1000", cents: 100000 },
];

const YD_TOOLTIP: React.CSSProperties = {
  background: "var(--card)",
  border: "1px solid var(--line)",
  borderRadius: 12,
  fontSize: 12,
  color: "var(--ink)",
};

const DEDUCT_SHADES = [
  "var(--late)",
  "color-mix(in srgb, var(--late) 72%, var(--bg))",
  "color-mix(in srgb, var(--late) 48%, var(--bg))",
  "color-mix(in srgb, var(--late) 30%, var(--bg))",
  "color-mix(in srgb, var(--late) 18%, var(--bg))",
];

/**
 * 「钱是怎么算出来的」：一根完整长条代表原始账单，黑色是真实净花销，后面一段段橙色是扣掉的；
 * 下面一张明细表写清每一项金额和占比。（v1 用瀑布柱，扣减项太小看不清，11-29 本人指出后改成这样）
 */
function MoneyBar({ steps }: { steps: WaterfallStep[] }) {
  const total = steps.find((s) => s.kind === "total");
  const net = steps.find((s) => s.kind === "net");
  const deducts = steps.filter((s) => s.kind === "deduct" && s.cents !== 0);
  const raw = Math.abs(total?.cents ?? 0);
  const [grown, setGrown] = useState(false);
  useEffect(() => {
    setGrown(false);
    const id = requestAnimationFrame(() => setGrown(true));
    return () => cancelAnimationFrame(id);
  }, [raw, net?.cents]);
  if (!raw || !net) return <p className="text-xs text-slate-500">这个月还没有账单</p>;
  const pct = (c: number) => (Math.abs(c) / raw) * 100;
  const segs = [
    { name: net.step, cents: net.cents, color: "var(--ink)" },
    ...deducts.map((d, i) => ({ name: d.step, cents: d.cents, color: DEDUCT_SHADES[i % DEDUCT_SHADES.length] })),
  ];
  return (
    <div className="rounded-[22px] bg-slate-50 px-5 py-5">
      <div className="mb-4 flex h-[30px] overflow-hidden rounded-[10px] bg-slate-200" role="img" aria-label="原始账单构成">
        {segs.map((sg, i) => (
          <span
            key={sg.name}
            title={`${sg.name} ${formatCny(Math.abs(sg.cents))}`}
            style={{
              width: grown ? `${pct(sg.cents)}%` : 0,
              background: sg.color,
              transition: `width .9s var(--ease) ${120 + i * 140}ms`,
              boxShadow: i ? "inset 2px 0 0 var(--soft)" : undefined,
            }}
          />
        ))}
      </div>
      <div className="grid text-[13.5px]">
        <div className="grid grid-cols-[12px_1fr_auto_56px] items-center gap-2.5 py-1.5">
          <i className="h-3 w-3 rounded-[3px] bg-slate-200" />
          <span>{total?.step ?? "原始账单合计"}</span>
          <span className="tabular-nums text-[13px] font-semibold">{formatCny(raw)}</span>
          <span className="tabular-nums text-right text-xs text-slate-500">100%</span>
        </div>
        {segs.slice(1).map((sg) => (
          <div
            key={sg.name}
            className="grid grid-cols-[12px_1fr_auto_56px] items-center gap-2.5 border-t border-dashed border-slate-200 py-1.5"
          >
            <i className="h-3 w-3 rounded-[3px]" style={{ background: sg.color }} />
            <span>减 {sg.name.replace(/^[−\-–—]\s*/, "").replace(/^(剔除|减去)/, "")}</span>
            <span className="tabular-nums text-[13px] font-semibold">−{formatCny(Math.abs(sg.cents))}</span>
            <span className="tabular-nums text-right text-xs text-slate-500">{pct(sg.cents).toFixed(1)}%</span>
          </div>
        ))}
        <div className="grid grid-cols-[12px_1fr_auto_56px] items-center gap-2.5 border-t border-slate-400 py-1.5 font-bold">
          <i className="h-3 w-3 rounded-[3px] bg-slate-900" />
          <span>{net.step}</span>
          <span className="tabular-nums text-[15px]">{formatCny(net.cents)}</span>
          <span className="tabular-nums text-right text-xs font-normal text-slate-500">{pct(net.cents).toFixed(1)}%</span>
        </div>
      </div>
    </div>
  );
}

/** 金额从上一个值滚到新值（约 0.9 秒，缓出），用户偏好减少动效时直接显示。 */
function CountUp({ cents, whole = false }: { cents: number; whole?: boolean }) {
  const [shown, setShown] = useState(cents);
  const fromRef = useRef(0);
  useEffect(() => {
    const from = fromRef.current;
    fromRef.current = cents;
    if (window.matchMedia?.("(prefers-reduced-motion: reduce)").matches || from === cents) {
      setShown(cents);
      return;
    }
    const t0 = performance.now();
    let raf = 0;
    const step = (t: number) => {
      const p = Math.min(1, (t - t0) / 900);
      const e = 1 - Math.pow(1 - p, 3);
      setShown(Math.round(from + (cents - from) * e));
      if (p < 1) raf = requestAnimationFrame(step);
    };
    raf = requestAnimationFrame(step);
    return () => cancelAnimationFrame(raf);
  }, [cents]);
  if (whole) return <>{`¥${Math.round(shown / 100).toLocaleString("zh-CN")}`}</>;
  return <>{formatCny(shown)}</>;
}

export function OverviewTab({
  overview,
  fxEntries,
  categoriesList,
  customCategories,
  merchantRules,
  keywordRules,
  selectedMonth,
  onSelectMonth,
  largeThresholdCents,
  onChangeLargeThreshold,
  onCreateCategory,
  onDeleteCategory,
  onRefresh,
  onJumpToReviews,
  onJumpToSubs,
}: OverviewTabProps) {
  const [editingFx, setEditingFx] = useState<Record<string, string>>({});
  const [saving, setSaving] = useState(false);

  const [drawerFilter, setDrawerFilter] = useState<DrilldownFilter | null>(null);
  const [unclassifiedExpanded, setUnclassifiedExpanded] = useState(
    overview.unclassified_share_pct >= 15
  );
  const [quickCatSelection, setQuickCatSelection] = useState<Record<string, string>>({});
  const [editingBudgetCat, setEditingBudgetCat] = useState<string | null>(null);
  const [budgetYuanInput, setBudgetYuanInput] = useState("");
  const [trendCat, setTrendCat] = useState<string>("all");
  const [rulesExpanded, setRulesExpanded] = useState(false);
  const [newKeyword, setNewKeyword] = useState("");
  const [newKeywordCat, setNewKeywordCat] = useState("");

  useEffect(() => {
    if (overview.unclassified_share_pct >= 15) {
      setUnclassifiedExpanded(true);
    }
  }, [overview.unclassified_share_pct]);

  const assignableCategories = categoriesList.filter((c) => c !== "其他消费");
  const defaultQuickCategory = assignableCategories[0] || "餐饮与外卖";

  const categoryChartData = overview.categories
    .filter((c) => c.cents > 0)
    .map((c) => ({
      name: c.category,
      amountYuan: Number((c.cents / 100).toFixed(2)),
      cents: c.cents,
    }));

  const trendChartData = overview.monthly_trend.map((m) => {
    const cents = trendCat === "all" ? m.net_expense_cents : m.by_category[trendCat] || 0;
    return {
      month: m.month,
      amountYuan: Number((cents / 100).toFixed(2)),
      cents,
    };
  });

  function openCategoryDrawer(category: string) {
    setDrawerFilter({
      title: `分类明细：${category}`,
      category,
      role: "active_expense",
    });
  }

  function openMerchantDrawer(normMerchant: string, displayLabel: string) {
    setDrawerFilter({
      title: `商户明细：${displayLabel}`,
      subtitle: `标准化商户：${normMerchant}`,
      merchant: normMerchant,
      role: "active_expense",
    });
  }

  async function handleTogglePrepaid(nextVal: boolean) {
    setSaving(true);
    try {
      await api.setPrepaidTransit(nextVal);
      await onRefresh();
    } finally {
      setSaving(false);
    }
  }

  async function handleToggleFixedLarge(nextVal: boolean) {
    setSaving(true);
    try {
      await api.setFixedLarge(nextVal);
      await onRefresh();
    } finally {
      setSaving(false);
    }
  }

  async function handleSaveFx(entry: FxActiveEntry) {
    const key = `${entry.currency}:${entry.month}`;
    const val = (editingFx[key] ?? entry.rate).trim();
    if (!val) return;
    setSaving(true);
    try {
      await api.setFxRate(entry.currency, entry.month, val);
      await onRefresh();
    } finally {
      setSaving(false);
    }
  }

  async function handleQuickRememberMerchant(normMerchant: string) {
    const chosenCat = quickCatSelection[normMerchant] || defaultQuickCategory;
    setSaving(true);
    try {
      await api.classifyMerchant(normMerchant, chosenCat);
      await onRefresh();
    } finally {
      setSaving(false);
    }
  }

  async function handleFlagLarge(item: LargeExpenseItem, nextFlag: "normal" | "non_expense" | "fixed_large") {
    setSaving(true);
    try {
      await api.flagTransaction(item.id, nextFlag);
      await onRefresh();
    } finally {
      setSaving(false);
    }
  }

  async function handleSaveBudget(category: string) {
    const yuan = Number(budgetYuanInput.trim());
    if (!Number.isFinite(yuan) || yuan <= 0) return;
    setSaving(true);
    try {
      await api.setBudget(category, Math.round(yuan * 100));
      setEditingBudgetCat(null);
      setBudgetYuanInput("");
      await onRefresh();
    } finally {
      setSaving(false);
    }
  }

  async function handleDeleteBudget(category: string) {
    setSaving(true);
    try {
      await api.deleteBudget(category);
      setEditingBudgetCat(null);
      await onRefresh();
    } finally {
      setSaving(false);
    }
  }

  async function handleDeleteMerchantRule(ruleId: number) {
    setSaving(true);
    try {
      await api.deleteMerchantRule(ruleId);
      await onRefresh();
    } finally {
      setSaving(false);
    }
  }

  async function handleUpdateMerchantRule(normMerchant: string, nextCategory: string) {
    setSaving(true);
    try {
      await api.classifyMerchant(normMerchant, nextCategory);
      await onRefresh();
    } finally {
      setSaving(false);
    }
  }

  async function handleAddKeywordRule() {
    const kw = newKeyword.trim();
    const cat = newKeywordCat || defaultQuickCategory;
    if (!kw || !cat) return;
    setSaving(true);
    try {
      await api.upsertKeywordRule(kw, cat);
      setNewKeyword("");
      await onRefresh();
    } finally {
      setSaving(false);
    }
  }

  async function handleUpdateKeywordRule(keyword: string, nextCategory: string) {
    setSaving(true);
    try {
      await api.upsertKeywordRule(keyword, nextCategory);
      await onRefresh();
    } finally {
      setSaving(false);
    }
  }

  async function handleDeleteKeywordRule(ruleId: number) {
    setSaving(true);
    try {
      await api.deleteKeywordRule(ruleId);
      await onRefresh();
    } finally {
      setSaving(false);
    }
  }

  return (
    <div className="space-y-6">
      {/* KPI Cards：控制台速览格 */}
      <div className="grid grid-cols-1 gap-3.5 sm:grid-cols-2 lg:grid-cols-[1.35fr_1fr_1fr_1fr]">
        <div className="yd-tile hero">
          <span className="yd-tile-hd" style={{ ["--dot" as string]: "var(--mint)" }}>
            <i />
            {selectedMonth === "all" ? "全部月份 · 真实净花销" : `${selectedMonth} · 真实净花销`}
          </span>
          <b className="yd-big">
            <CountUp cents={overview.net_expense_cents} />
          </b>
          <small className="tabular-nums">
            原始 {formatCny(overview.raw_expense_cents)}
            {overview.excluded_fixed_large_cents > 0 &&
              ` · 已隐藏固定大额 ${formatCny(overview.excluded_fixed_large_cents)}`}
          </small>
        </div>

        <div className="yd-tile" style={{ ["--i" as string]: 1 }}>
          <span className="yd-tile-hd">
            <i />
            已剔除
          </span>
          <b className="yd-big">
            <CountUp cents={overview.excluded_total_cents} />
          </b>
          <small className="tabular-nums">
            重复 {formatCny(overview.excluded_dup_cents)} · 退款/AA {formatCny(overview.refund_and_aa_offset_cents)}
            {overview.excluded_user_cents > 0 && ` · 非消费 ${formatCny(overview.excluded_user_cents)}`}
          </small>
        </div>

        <button
          type="button"
          onClick={onJumpToReviews}
          className="yd-tile"
          style={{ ["--i" as string]: 2, ["--dot" as string]: "var(--late)" }}
        >
          <span className="yd-tile-hd">
            <i />
            等你复核
          </span>
          <b className={`yd-big ${overview.pending_review_count > 0 ? "" : "text-slate-500"}`}>
            {overview.pending_review_count}
          </b>
          <small>
            {overview.pending_review_count > 0 ? "拿不准的，点进去 10 秒搞定 →" : "都复核完了"}
          </small>
        </button>

        <button
          type="button"
          onClick={onJumpToSubs}
          className="yd-tile"
          style={{ ["--i" as string]: 3, ["--dot" as string]: "var(--stop)" }}
        >
          <span className="yd-tile-hd">
            <i />
            订阅年化
          </span>
          <b className="yd-big text-rose-600">
            <CountUp cents={overview.active_subscriptions_annual_cents} whole />
          </b>
          <small className="tabular-nums">
            {overview.active_subscriptions_count} 项在扣 · 约 {formatCny(overview.active_subscriptions_monthly_cents)}/月 →
          </small>
        </button>
      </div>

      {/* Controls & Export Bar */}
      <div className="flex flex-wrap items-center justify-between gap-3 px-1 py-1">
        <div className="flex flex-wrap items-center gap-x-6 gap-y-2">
          <label className="flex cursor-pointer items-center gap-2 text-xs font-medium text-slate-700">
            <input
              type="checkbox"
              disabled={saving}
              checked={overview.exclude_prepaid_transit}
              onChange={(e) => void handleTogglePrepaid(e.target.checked)}
              className="h-4 w-4 rounded border-slate-300 text-emerald-600 focus:ring-emerald-500"
            />
            <span>不计入「交通卡/储值卡预充值」（防重复计算）</span>
          </label>

          <label className="flex cursor-pointer items-center gap-2 text-xs font-medium text-slate-700">
            <input
              type="checkbox"
              disabled={saving}
              checked={overview.exclude_fixed_large}
              onChange={(e) => void handleToggleFixedLarge(e.target.checked)}
              className="h-4 w-4 rounded border-slate-300 text-indigo-600 focus:ring-indigo-500"
            />
            <span>
              不计入「固定大额（如房租）」
              {overview.fixed_large_count > 0 && (
                <span className="ml-1 rounded-full bg-indigo-50 px-1.5 py-0.5 text-[10px] text-indigo-700">
                  {overview.fixed_large_count} 笔
                </span>
              )}
            </span>
          </label>
        </div>

        <div className="flex items-center gap-2">
          <a
            href={`/api/export/markdown?month=${encodeURIComponent(overview.month)}`}
            className="yd-ghost !text-xs"
          >
            <Download className="h-3.5 w-3.5" />
            Markdown 月报
          </a>
          <a
            href={`/api/export/csv?month=${encodeURIComponent(overview.month)}`}
            className="yd-ghost !text-xs"
          >
            <Download className="h-3.5 w-3.5" />
            明细 CSV
          </a>
        </div>
      </div>

      {/* Cross-Month Trend & 算账长条 */}
      <div className="grid grid-cols-1 gap-3.5 lg:grid-cols-2">
        <div className="yd-rise rounded-[22px] bg-slate-50 p-5" style={{ ["--i" as string]: 4 }}>
          <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
            <div className="yd-h2 !mb-0">
              <h3>跨月趋势</h3>
              <small>点柱子切到那个月</small>
            </div>
            <CustomSelect
              size="sm"
              value={trendCat}
              onChange={setTrendCat}
              options={[
                { value: "all", label: "全部净花销" },
                ...categoriesList.map((cat) => ({ value: cat, label: cat })),
              ]}
              className="min-w-36"
            />
          </div>
          <div className="h-64 w-full">
            <ResponsiveContainer width="100%" height="100%">
              <BarChart data={trendChartData} margin={{ top: 8, right: 12, left: 0, bottom: 8 }}>
                <XAxis dataKey="month" tick={{ fontSize: 11 }} axisLine={false} tickLine={false} />
                <YAxis tick={{ fontSize: 11 }} axisLine={false} tickLine={false} width={48} />
                <Tooltip
                  cursor={{ fill: "var(--hover)" }}
                  contentStyle={YD_TOOLTIP}
                  formatter={(value: number) => [
                    `¥${value.toFixed(2)}`,
                    trendCat === "all" ? "真实净花销" : trendCat,
                  ]}
                />
                <Bar dataKey="amountYuan" radius={[10, 10, 4, 4]} maxBarSize={64} className="cursor-pointer">
                  {trendChartData.map((entry) => (
                    <Cell
                      key={entry.month}
                      className={selectedMonth === entry.month ? "yd-bar-on" : "yd-bar"}
                      cursor="pointer"
                      onClick={() => void onSelectMonth(entry.month)}
                    />
                  ))}
                </Bar>
              </BarChart>
            </ResponsiveContainer>
          </div>
        </div>

        <div className="yd-rise" style={{ ["--i" as string]: 5 }}>
          <div className="yd-h2">
            <h3>钱是怎么算出来的</h3>
            <small>整根是原始账单，扣掉的部分标橙</small>
          </div>
          <MoneyBar steps={overview.waterfall} />
        </div>
      </div>

      {/* Unclassified Merchant Quick-Clear Card */}
      {overview.unclassified_merchants.length > 0 && (
        <div
          className={`rounded-2xl border p-5 shadow-xs ${
            overview.unclassified_share_pct >= 15
              ? "border-amber-300 bg-amber-50/50"
              : "border-slate-200 bg-white"
          }`}
        >
          <button
            type="button"
            onClick={() => setUnclassifiedExpanded((v) => !v)}
            className="flex w-full items-center justify-between gap-3 text-left"
          >
            <div className="flex items-center gap-2.5">
              <div className="flex h-8 w-8 items-center justify-center rounded-xl bg-amber-100 text-amber-700">
                <Sparkles className="h-4 w-4" />
              </div>
              <div>
                <div className="flex flex-wrap items-center gap-2">
                  <h3 className="text-base font-bold text-slate-900">未分类大户速清（认领一次，永久记住）</h3>
                  <span className="rounded-full bg-amber-100 px-2 py-0.5 text-[11px] font-semibold text-amber-800 tabular-nums">
                    剩余 {overview.unclassified_share_pct}% · {formatCny(overview.unclassified_total_cents)}
                  </span>
                </div>
                <p className="text-xs text-slate-600">
                  路边小店/单位食堂/个人收款码可在这里点一次归类，以后所有月账单自动归位
                </p>
              </div>
            </div>
            <span className="text-xs font-medium text-slate-500">
              {unclassifiedExpanded ? (
                <span className="inline-flex items-center gap-1">
                  收起 <ChevronDown className="h-4 w-4" />
                </span>
              ) : (
                <span className="inline-flex items-center gap-1">
                  展开速清 <ChevronRight className="h-4 w-4" />
                </span>
              )}
            </span>
          </button>

          {unclassifiedExpanded && (
            <AiSuggestPanel
              categories={assignableCategories}
              customCategories={customCategories}
              onCreateCategory={onCreateCategory}
              onRefresh={onRefresh}
            />
          )}

          {unclassifiedExpanded && (
            <div className="mt-4 divide-y divide-amber-200/60 rounded-xl border border-amber-200/80 bg-white">
              {overview.unclassified_merchants.slice(0, 8).map((u) => {
                const chosenCat = quickCatSelection[u.norm_merchant] || defaultQuickCategory;
                return (
                  <div
                    key={u.norm_merchant}
                    className="flex flex-wrap items-center justify-between gap-3 px-4 py-2.5 text-xs"
                  >
                    <button
                      type="button"
                      onClick={() => openMerchantDrawer(u.norm_merchant, u.sample_raw_merchant)}
                      className="min-w-44 flex-1 text-left hover:underline"
                    >
                      <div className="flex flex-wrap items-center gap-1.5 font-semibold text-slate-900">
                        <span>{u.sample_raw_merchant}</span>
                        {u.is_aggregator && (
                          <span className="rounded bg-amber-100 px-1.5 py-0.5 text-[10px] font-medium text-amber-800">
                            聚合平台 · 多品类
                          </span>
                        )}
                      </div>
                      <div className="text-[11px] text-slate-500">
                        共 {u.tx_count} 笔 · 累计{" "}
                        <span className="font-semibold text-slate-800 tabular-nums">
                          {formatCny(u.total_cents)}
                        </span>{" "}
                        · {u.is_aggregator ? "点击按子店分别归类 →" : "点击查看原始记录 →"}
                      </div>
                    </button>

                    {u.is_aggregator ? (
                      <button
                        type="button"
                        onClick={() => openMerchantDrawer(u.norm_merchant, u.sample_raw_merchant)}
                        className="inline-flex items-center gap-1 rounded-full border border-amber-300 bg-amber-50 px-3 py-1 font-medium text-amber-800 hover:bg-amber-100"
                      >
                        展开按子店归类 →
                      </button>
                    ) : (
                      <div className="flex items-center gap-2">
                        <CategorySelect
                          size="sm"
                          disabled={saving}
                          value={chosenCat}
                          categories={assignableCategories}
                          customCategories={customCategories}
                          onChange={(nextCat) =>
                            setQuickCatSelection((prev) => ({
                              ...prev,
                              [u.norm_merchant]: nextCat,
                            }))
                          }
                          onCreateCategory={onCreateCategory}
                          className="min-w-36"
                        />

                        <button
                          type="button"
                          disabled={saving}
                          onClick={() => void handleQuickRememberMerchant(u.norm_merchant)}
                          className="inline-flex items-center gap-1 rounded-lg bg-emerald-600 px-3 py-1 font-medium text-white hover:bg-emerald-700 disabled:opacity-50"
                        >
                          <BookmarkCheck className="h-3.5 w-3.5" />
                          记住归类
                        </button>
                      </div>
                    )}
                  </div>
                );
              })}
            </div>
          )}
        </div>
      )}

      {/* Interactive Category Distribution & Budget Progress */}
      <div className="grid grid-cols-1 gap-6 lg:grid-cols-12">
        <div className="rounded-[22px] bg-slate-50 p-5 lg:col-span-6">
          <h3 className="mb-1 text-base font-bold text-slate-900">消费分类净花销分布（可点击下钻）</h3>
          <p className="mb-4 text-xs text-slate-500">
            点击任意分类柱子或右侧条目，立即展开该分类的每笔消费与改类抽屉
          </p>
          <div className="h-80 w-full">
            <ResponsiveContainer width="100%" height="100%">
              <BarChart
                data={categoryChartData}
                layout="vertical"
                margin={{ top: 4, right: 20, left: 16, bottom: 4 }}
              >
                <XAxis type="number" tick={{ fontSize: 11 }} />
                <YAxis type="category" dataKey="name" width={102} tick={{ fontSize: 11 }} />
                <Tooltip formatter={(value: number) => [`¥${value.toFixed(2)}`, "净支出"]} />
                <Bar dataKey="amountYuan" radius={[0, 6, 6, 0]} className="cursor-pointer">
                  {categoryChartData.map((entry) => (
                    <Cell
                      key={entry.name}
                      className={entry.name === "其他消费" ? "yd-bar-late" : "yd-bar-on"}
                      cursor="pointer"
                      onClick={() => openCategoryDrawer(entry.name)}
                    />
                  ))}
                </Bar>
              </BarChart>
            </ResponsiveContainer>
          </div>
        </div>

        <div className="rounded-[22px] bg-slate-50 p-5 lg:col-span-6">
          <div className="mb-3 flex items-center justify-between">
            <div>
              <h3 className="flex items-center gap-1.5 text-base font-bold text-slate-900">
                <Target className="h-4 w-4 text-sky-600" />
                分类明细与月预算红线
              </h3>
              <p className="text-xs text-slate-500">
                {overview.month_span > 1
                  ? `按导入 ${overview.month_span} 个月折算月均与预算对比`
                  : "点分类名下钻明细，或点「设预算」设置月上限"}
              </p>
            </div>
          </div>

          <div className="max-h-80 space-y-2.5 overflow-y-auto pr-1">
            {overview.categories.map((cat) => {
              const pctUsed = cat.budget_used_pct ?? 0;
              const isOver = pctUsed > 100;
              const isWarn = pctUsed >= 80 && pctUsed <= 100;
              const isEditingThis = editingBudgetCat === cat.category;

              return (
                <div
                  key={cat.category}
                  className="rounded-xl border border-slate-100 bg-slate-50/80 px-3.5 py-2.5 text-xs transition hover:border-sky-200 hover:bg-sky-50/30"
                >
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <button
                      type="button"
                      onClick={() => openCategoryDrawer(cat.category)}
                      className="flex items-center gap-2 text-left font-semibold text-slate-900 hover:text-sky-700"
                    >
                      <span>{cat.category}</span>
                      <span className="text-[11px] font-normal text-slate-500">
                        {cat.count} 笔 · {cat.share_pct}%
                      </span>
                    </button>

                    <div className="flex items-center gap-2">
                      <span className="font-bold text-slate-900 tabular-nums">
                        {formatCny(cat.cents)}
                      </span>
                      <button
                        type="button"
                        onClick={() => {
                          if (isEditingThis) {
                            setEditingBudgetCat(null);
                          } else {
                            setEditingBudgetCat(cat.category);
                            setBudgetYuanInput(
                              cat.budget_cents ? String(Math.round(cat.budget_cents / 100)) : ""
                            );
                          }
                        }}
                        className="rounded border border-slate-200 bg-white px-2 py-0.5 text-[10px] text-slate-600 hover:bg-slate-100"
                      >
                        {cat.budget_cents ? "改预算" : "设预算"}
                      </button>
                    </div>
                  </div>

                  {cat.budget_cents != null && (
                    <div className="mt-2">
                      <div className="mb-1 flex items-center justify-between text-[11px]">
                        <span className="text-slate-500 tabular-nums">
                          {overview.month_span > 1 ? "月均 " : "本月 "}
                          {formatCny(cat.monthly_avg_cents)} / 上限 {formatCny(cat.budget_cents)}
                        </span>
                        <span
                          className={`font-semibold tabular-nums ${
                            isOver
                              ? "text-rose-600"
                              : isWarn
                              ? "text-amber-600"
                              : "text-emerald-700"
                          }`}
                        >
                          {isOver ? `超支 (${pctUsed}%)` : `${pctUsed}%`}
                        </span>
                      </div>
                      <div className="h-1.5 w-full overflow-hidden rounded-full bg-slate-200">
                        <div
                          className={`h-full rounded-full transition-all ${
                            isOver ? "bg-rose-500" : isWarn ? "bg-amber-500" : "bg-emerald-500"
                          }`}
                          style={{ width: `${Math.min(100, pctUsed)}%` }}
                        />
                      </div>
                    </div>
                  )}

                  {isEditingThis && (
                    <div className="mt-2 flex flex-wrap items-center gap-2 border-t border-slate-200 pt-2">
                      <span className="text-[11px] text-slate-600">月预算 (元)：</span>
                      <input
                        type="number"
                        min={1}
                        placeholder="如 1500"
                        value={budgetYuanInput}
                        onChange={(e) => setBudgetYuanInput(e.target.value)}
                        className="w-24 rounded border border-slate-300 bg-white px-2 py-1 text-xs tabular-nums"
                      />
                      <button
                        type="button"
                        disabled={saving}
                        onClick={() => void handleSaveBudget(cat.category)}
                        className="rounded bg-slate-900 px-2.5 py-1 text-[11px] font-medium text-white hover:bg-slate-700"
                      >
                        保存
                      </button>
                      {cat.budget_cents != null && (
                        <button
                          type="button"
                          disabled={saving}
                          onClick={() => void handleDeleteBudget(cat.category)}
                          className="rounded border border-rose-200 px-2 py-1 text-[11px] text-rose-600 hover:bg-rose-50"
                        >
                          清除
                        </button>
                      )}
                    </div>
                  )}
                </div>
              );
            })}
          </div>
        </div>
      </div>

      {/* Large Expenses Top Board & Top Merchants Board */}
      <div className="grid grid-cols-1 gap-6 lg:grid-cols-12">
        <div className="rounded-[22px] bg-slate-50 p-5 lg:col-span-7">
          <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
            <div>
              <h3 className="flex items-center gap-1.5 text-base font-bold text-slate-900">
                <Flame className="h-4 w-4 text-rose-500" />
                大额支出 Top 榜
              </h3>
              <p className="text-xs text-slate-500">
                一眼揪出大头开销；亲友转账/房租/报销可一键标成「非消费」或「固定大额」
              </p>
            </div>

            <div className="flex flex-wrap items-center gap-1">
              {THRESHOLD_OPTIONS.map((opt) => (
                <button
                  key={opt.cents}
                  type="button"
                  onClick={() => void onChangeLargeThreshold(opt.cents)}
                  className={`rounded-lg px-2 py-1 text-[11px] font-medium transition ${
                    largeThresholdCents === opt.cents
                      ? "bg-slate-900 text-white"
                      : "bg-slate-100 text-slate-600 hover:bg-slate-200"
                  }`}
                >
                  {opt.label}
                </button>
              ))}
            </div>
          </div>

          {overview.large_expenses.length === 0 ? (
            <div className="rounded-xl bg-slate-50 p-6 text-center text-xs text-slate-500">
              当前门槛下暂无大额支出记录，可切换左侧门槛查看 Top 10。
            </div>
          ) : (
            <div className="max-h-80 divide-y divide-slate-100 overflow-y-auto">
              {overview.large_expenses.map((item) => (
                <div
                  key={item.id}
                  className={`flex flex-wrap items-center justify-between gap-2 py-2.5 text-xs ${
                    item.is_excluded_by_toggle ? "opacity-60" : ""
                  }`}
                >
                  <div className="min-w-44 flex-1">
                    <div className="flex flex-wrap items-center gap-1.5">
                      <span className="font-semibold text-slate-900">
                        {item.display_title || item.raw_merchant}
                      </span>
                      {item.platform_tag && (
                        <span className="rounded bg-slate-100 px-1.5 py-0.5 text-[10px] text-slate-500">
                          {item.platform_tag}
                        </span>
                      )}
                      <span className="rounded bg-slate-100 px-1.5 py-0.5 text-[10px] text-slate-600">
                        {item.category}
                      </span>
                      {item.user_flag === "fixed_large" && (
                        <span className="rounded bg-indigo-50 px-1.5 py-0.5 text-[10px] font-medium text-indigo-700">
                          {item.is_excluded_by_toggle ? "固定大额·已隐藏" : "固定大额"}
                        </span>
                      )}
                    </div>
                    <div className="mt-0.5 text-[11px] text-slate-500">
                      <span className="tabular-nums">{item.tx_time.slice(0, 10)}</span>
                      {item.display_subtitle && ` · ${item.display_subtitle}`}
                      {item.raw_remark && item.raw_remark !== "/" && ` · ${item.raw_remark}`}
                    </div>
                  </div>

                  <div className="flex items-center gap-2">
                    <div className="text-right">
                      <div className="font-bold text-slate-900 tabular-nums">
                        {formatCny(
                          item.is_excluded_by_toggle
                            ? item.effective_cny_base_cents
                            : item.effective_cny_cents
                        )}
                      </div>
                      {item.orig_currency !== "CNY" && (
                        <div className="text-[10px] text-indigo-600 tabular-nums">
                          {formatMoney(item.orig_amount_cents, item.orig_currency)}
                        </div>
                      )}
                    </div>

                    <button
                      type="button"
                      onClick={() => openMerchantDrawer(item.norm_merchant, item.raw_merchant)}
                      className="rounded border border-slate-200 px-2 py-1 text-[10px] font-medium text-slate-600 hover:bg-slate-100"
                    >
                      查/改
                    </button>

                    <button
                      type="button"
                      disabled={saving}
                      onClick={() => void handleFlagLarge(item, "non_expense")}
                      className="inline-flex items-center gap-0.5 rounded border border-slate-200 px-2 py-1 text-[10px] text-slate-600 hover:border-rose-200 hover:bg-rose-50 hover:text-rose-700"
                      title="标为非消费（转账/理财/报销），从净花销扣除"
                    >
                      <Ban className="h-3 w-3" />
                      非消费
                    </button>

                    <button
                      type="button"
                      disabled={saving}
                      onClick={() =>
                        void handleFlagLarge(
                          item,
                          item.user_flag === "fixed_large" ? "normal" : "fixed_large"
                        )
                      }
                      className={`inline-flex items-center gap-0.5 rounded border px-2 py-1 text-[10px] ${
                        item.user_flag === "fixed_large"
                          ? "border-indigo-300 bg-indigo-50 text-indigo-700"
                          : "border-slate-200 text-slate-600 hover:border-indigo-200 hover:bg-indigo-50"
                      }`}
                      title="标记为房租等固定大额支出"
                    >
                      <Home className="h-3 w-3" />
                      固定大额
                    </button>
                  </div>
                </div>
              ))}
            </div>
          )}
        </div>

        <div className="rounded-[22px] bg-slate-50 p-5 lg:col-span-5">
          <h3 className="mb-1 flex items-center gap-1.5 text-base font-bold text-slate-900">
            <Store className="h-4 w-4 text-emerald-600" />
            商户花钱 Top 10
          </h3>
          <p className="mb-3 text-xs text-slate-500">点击任意商户即可展开所有消费流水并改类</p>

          <div className="max-h-80 divide-y divide-slate-100 overflow-y-auto">
            {overview.top_merchants.map((m, idx) => (
              <button
                key={m.norm_merchant}
                type="button"
                onClick={() => openMerchantDrawer(m.norm_merchant, m.display_merchant)}
                className="flex w-full items-center justify-between gap-2 py-2.5 text-left text-xs transition hover:bg-slate-50"
              >
                <div className="flex min-w-0 flex-1 items-center gap-2.5">
                  <span
                    className={`flex h-5 w-5 shrink-0 items-center justify-center rounded-full text-[10px] font-bold ${
                      idx < 3
                        ? "bg-slate-900 text-white"
                        : "bg-slate-100 text-slate-600"
                    }`}
                  >
                    {idx + 1}
                  </span>
                  <div className="min-w-0 flex-1">
                    <div className="truncate font-semibold text-slate-900">{m.display_merchant}</div>
                    <div className="text-[11px] text-slate-500">
                      <span className="rounded bg-slate-100 px-1.5 py-0.5 text-[10px]">
                        {m.category}
                      </span>{" "}
                      · {m.tx_count} 笔 · 笔均 {formatCny(m.avg_cents)}
                    </div>
                  </div>
                </div>
                <span className="font-bold text-slate-900 tabular-nums">
                  {formatCny(m.total_cents)}
                </span>
              </button>
            ))}
          </div>
        </div>
      </div>

      {/* Offline FX Rates Panel */}
      {fxEntries.length > 0 && (
        <div className="rounded-[22px] bg-slate-50 p-5">
          <div className="mb-3 flex items-center gap-2">
            <Coins className="h-4 w-4 text-slate-600" />
            <h3 className="text-base font-bold text-slate-900">
              离线参考汇率面板（未带银行人民币入账金额的外币消费）
            </h3>
          </div>
          <div className="grid grid-cols-1 gap-2.5 sm:grid-cols-2 lg:grid-cols-3">
            {fxEntries.map((entry) => {
              const key = `${entry.currency}:${entry.month}`;
              return (
                <div
                  key={key}
                  className="flex items-center justify-between gap-2 rounded-xl border border-slate-200 bg-slate-50 px-3 py-2 text-xs"
                >
                  <div>
                    <div className="font-semibold text-slate-800">
                      {entry.currency} · {entry.month}
                    </div>
                    <div className="text-slate-500">
                      {entry.source === "manual" ? "手动覆盖汇率" : "内置静态参考汇率"}
                    </div>
                  </div>
                  <div className="flex items-center gap-1.5">
                    <input
                      type="text"
                      value={editingFx[key] ?? entry.rate}
                      onChange={(e) =>
                        setEditingFx((prev) => ({ ...prev, [key]: e.target.value }))
                      }
                      className="w-16 rounded border border-slate-300 bg-white px-2 py-1 text-right tabular-nums"
                    />
                    <button
                      type="button"
                      disabled={saving}
                      onClick={() => void handleSaveFx(entry)}
                      className="rounded bg-slate-800 px-2.5 py-1 font-medium text-white hover:bg-slate-700 disabled:opacity-50"
                    >
                      应用
                    </button>
                  </div>
                </div>
              );
            })}
          </div>
        </div>
      )}

      {/* Saved Custom Categories, Keyword Rules & Merchant Memory Rules Manager */}
      <div className="rounded-[22px] bg-slate-50 p-5">
        <button
          type="button"
          onClick={() => setRulesExpanded((v) => !v)}
          className="flex w-full items-center justify-between text-left"
        >
          <div className="flex items-center gap-2">
            <SlidersHorizontal className="h-4 w-4 text-slate-600" />
            <span className="text-sm font-semibold text-slate-900">
              自定义分类（{customCategories.length} 个）· 关键词规则（{keywordRules.length} 条）·
              已记忆商户（{merchantRules.length} 条）
            </span>
          </div>
          <span className="text-xs text-slate-500">
            {rulesExpanded ? "收起" : "展开管理 / 新增规则"}
          </span>
        </button>

        {rulesExpanded && (
          <div className="mt-4 space-y-5">
            {customCategories.length > 0 && (
              <div>
                <div className="mb-2 text-xs font-medium text-slate-500">
                  我的自定义分类（清空账本时保留；删除后相关交易将恢复规则自动分类）
                </div>
                <div className="flex flex-wrap gap-2">
                  {customCategories.map((catName) => (
                    <div
                      key={catName}
                      className="inline-flex items-center gap-1.5 rounded-lg border border-indigo-200 bg-indigo-50/70 px-2.5 py-1 text-xs font-medium text-indigo-800"
                    >
                      <span>{catName}</span>
                      <button
                        type="button"
                        disabled={saving}
                        onClick={async () => {
                          setSaving(true);
                          try {
                            await onDeleteCategory(catName);
                          } finally {
                            setSaving(false);
                          }
                        }}
                        className="rounded p-0.5 text-indigo-400 hover:bg-rose-100 hover:text-rose-600"
                        title={`删除自定义分类「${catName}」`}
                      >
                        <Trash2 className="h-3 w-3" />
                      </button>
                    </div>
                  ))}
                </div>
              </div>
            )}

            {/* Custom Keyword Rules Section */}
            <div>
              <div className="mb-2 text-xs font-medium text-slate-500">
                自定义关键词规则（优先级高于系统默认词库；修改或删除后即时重算全盘分类）
              </div>
              <div className="mb-3 flex flex-wrap items-center gap-2">
                <input
                  type="text"
                  maxLength={32}
                  value={newKeyword}
                  onChange={(e) => setNewKeyword(e.target.value)}
                  onKeyDown={(e) => {
                    if (e.key === "Enter") {
                      e.preventDefault();
                      void handleAddKeywordRule();
                    }
                  }}
                  placeholder="输入关键词，如：校园打印 / 羽毛球..."
                  className="min-w-44 flex-1 rounded-lg border border-slate-300 bg-white px-3 py-1.5 text-xs text-slate-900 focus:border-emerald-500 focus:outline-none sm:max-w-72"
                />
                <CategorySelect
                  size="sm"
                  disabled={saving}
                  value={newKeywordCat || defaultQuickCategory}
                  categories={categoriesList}
                  customCategories={customCategories}
                  onCreateCategory={onCreateCategory}
                  onChange={setNewKeywordCat}
                  className="min-w-36"
                />
                <button
                  type="button"
                  disabled={saving || !newKeyword.trim()}
                  onClick={() => void handleAddKeywordRule()}
                  className="rounded-full bg-slate-900 px-3 py-1.5 text-xs font-medium text-white hover:bg-slate-700 disabled:opacity-50"
                >
                  添加规则
                </button>
              </div>

              {keywordRules.length > 0 && (
                <div className="grid grid-cols-1 gap-2 sm:grid-cols-2 lg:grid-cols-3">
                  {keywordRules.map((kr) => (
                    <div
                      key={kr.id}
                      className="flex items-center justify-between gap-2 rounded-xl border border-indigo-100 bg-indigo-50/40 px-3 py-2 text-xs"
                    >
                      <div className="min-w-0 flex-1 space-y-1">
                        <div className="truncate font-semibold text-slate-800">{kr.keyword}</div>
                        <CategorySelect
                          size="sm"
                          disabled={saving}
                          value={kr.category}
                          categories={categoriesList}
                          customCategories={customCategories}
                          onCreateCategory={onCreateCategory}
                          onChange={(nextCat) => void handleUpdateKeywordRule(kr.keyword, nextCat)}
                          className="w-full"
                        />
                      </div>
                      <button
                        type="button"
                        disabled={saving}
                        onClick={() => void handleDeleteKeywordRule(kr.id)}
                        className="rounded p-1 text-slate-400 hover:bg-rose-50 hover:text-rose-600"
                        title="删除关键词规则"
                      >
                        <Trash2 className="h-3.5 w-3.5" />
                      </button>
                    </div>
                  ))}
                </div>
              )}
            </div>

            {/* Editable Merchant / Sub-Merchant Memory Rules Section */}
            {merchantRules.length > 0 && (
              <div>
                <div className="mb-2 text-xs font-medium text-slate-500">
                  已记忆的商户 / 子店规则（可直接切换目标分类或删除）
                </div>
                <div className="grid grid-cols-1 gap-2 sm:grid-cols-2 lg:grid-cols-3">
                  {merchantRules.map((r) => {
                    const displayKey = r.norm_merchant.includes("::")
                      ? r.norm_merchant.split("::").join(" · ")
                      : r.norm_merchant;
                    return (
                      <div
                        key={r.id}
                        className="flex items-center justify-between gap-2 rounded-xl border border-slate-200 bg-slate-50 px-3 py-2 text-xs"
                      >
                        <div className="min-w-0 flex-1 space-y-1">
                          <div className="truncate font-semibold text-slate-800">{displayKey}</div>
                          <CategorySelect
                            size="sm"
                            disabled={saving}
                            value={r.category}
                            categories={categoriesList}
                            customCategories={customCategories}
                            onCreateCategory={onCreateCategory}
                            onChange={(nextCat) =>
                              void handleUpdateMerchantRule(r.norm_merchant, nextCat)
                            }
                            className="w-full"
                          />
                        </div>
                        <button
                          type="button"
                          disabled={saving}
                          onClick={() => void handleDeleteMerchantRule(r.id)}
                          className="rounded p-1 text-slate-400 hover:bg-rose-50 hover:text-rose-600"
                          title="删除记忆规则"
                        >
                          <Trash2 className="h-3.5 w-3.5" />
                        </button>
                      </div>
                    );
                  })}
                </div>
              </div>
            )}
          </div>
        )}
      </div>

      <DrilldownDrawer
        filter={drawerFilter}
        month={selectedMonth}
        categoriesList={categoriesList}
        customCategories={customCategories}
        onCreateCategory={onCreateCategory}
        onClose={() => setDrawerFilter(null)}
        onRefreshLedger={onRefresh}
      />
    </div>
  );
}
