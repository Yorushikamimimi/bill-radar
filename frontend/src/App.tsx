import { useCallback, useEffect, useState } from "react";
import {
  BarChart3,
  ListChecks,
  Radar,
  Scale,
  Shield,
  Sparkles,
  Trash2,
  Upload,
} from "lucide-react";
import { api } from "./api";
import { CustomSelect } from "./components/CustomSelect";
import { ImportModal } from "./components/ImportModal";
import { OverviewTab } from "./components/OverviewTab";
import { ReviewTab } from "./components/ReviewTab";
import { SubscriptionsTab } from "./components/SubscriptionsTab";
import { TransactionsTab } from "./components/TransactionsTab";
import type {
  FxActiveEntry,
  KeywordRuleItem,
  MerchantRuleItem,
  OverviewData,
  ReviewItem,
  SubscriptionItem,
} from "./types";

type TabId = "overview" | "reviews" | "subscriptions" | "transactions";

export default function App() {
  const [tab, setTab] = useState<TabId>("overview");
  const [months, setMonths] = useState<string[]>([]);
  const [selectedMonth, setSelectedMonth] = useState<string>("all");
  const [largeThresholdCents, setLargeThresholdCents] = useState<number>(30000);
  const [categoriesList, setCategoriesList] = useState<string[]>([]);
  const [customCategories, setCustomCategories] = useState<string[]>([]);
  const [merchantRules, setMerchantRules] = useState<MerchantRuleItem[]>([]);
  const [keywordRules, setKeywordRules] = useState<KeywordRuleItem[]>([]);
  const [overview, setOverview] = useState<OverviewData | null>(null);
  const [reviews, setReviews] = useState<{ pending: ReviewItem[]; resolved: ReviewItem[] }>({
    pending: [],
    resolved: [],
  });
  const [subscriptions, setSubscriptions] = useState<SubscriptionItem[]>([]);
  const [fxEntries, setFxEntries] = useState<FxActiveEntry[]>([]);
  const [importOpen, setImportOpen] = useState(false);
  const [busyDemo, setBusyDemo] = useState(false);

  const refreshAll = useCallback(
    async (targetMonth?: string, targetThreshold?: number) => {
      const mList = await api.getMonths();
      setMonths(mList);

      const effectiveMonth =
        targetMonth ?? (selectedMonth !== "all" && mList.includes(selectedMonth) ? selectedMonth : "all");
      if (effectiveMonth !== selectedMonth) {
        setSelectedMonth(effectiveMonth);
      }

      const effectiveThreshold = targetThreshold ?? largeThresholdCents;
      if (effectiveThreshold !== largeThresholdCents) {
        setLargeThresholdCents(effectiveThreshold);
      }

      const [ov, rev, subs, fx, catsRes, rulesRes, kwRulesRes] = await Promise.all([
        api.getOverview(effectiveMonth, effectiveThreshold),
        api.getReviews(),
        api.getSubscriptions(),
        api.getFxRates(),
        api.getCategories(),
        api.getMerchantRules(),
        api.getKeywordRules(),
      ]);
      setOverview(ov);
      setReviews(rev);
      setSubscriptions(subs);
      setFxEntries(fx.active_entries);
      setCategoriesList(catsRes.categories);
      setCustomCategories(catsRes.custom_categories);
      setMerchantRules(rulesRes);
      setKeywordRules(kwRulesRes);
    },
    [selectedMonth, largeThresholdCents]
  );

  const handleCreateCategory = useCallback(async (name: string): Promise<string> => {
    const res = await api.createCategory(name);
    setCategoriesList(res.categories);
    setCustomCategories(res.custom_categories);
    return res.name;
  }, []);

  const handleDeleteCategory = useCallback(
    async (name: string): Promise<void> => {
      await api.deleteCategory(name);
      await refreshAll();
    },
    [refreshAll]
  );

  useEffect(() => {
    void refreshAll();
  }, [refreshAll]);

  async function handleMonthChange(nextMonth: string) {
    setSelectedMonth(nextMonth);
    await refreshAll(nextMonth);
  }

  async function handleThresholdChange(nextCents: number) {
    setLargeThresholdCents(nextCents);
    await refreshAll(undefined, nextCents);
  }

  async function handleLoadDemo() {
    setBusyDemo(true);
    try {
      await api.loadDemoFixtures();
      await refreshAll("all");
    } finally {
      setBusyDemo(false);
    }
  }

  async function handleReset() {
    await api.resetLedger();
    setSelectedMonth("all");
    await refreshAll("all");
  }

  const hasData = (overview?.transaction_count ?? 0) > 0;

  return (
    <div className="min-h-screen bg-slate-50">
      {/* Top Privacy & Navigation Bar */}
      <header className="sticky top-0 z-30 border-b border-slate-200 bg-white/95 backdrop-blur-xs">
        <div className="mx-auto flex max-w-6xl flex-wrap items-center justify-between gap-3 px-4 py-3">
          <div className="flex items-center gap-3">
            <div className="flex h-9 w-9 items-center justify-center rounded-xl bg-slate-900 text-white">
              <Radar className="h-5 w-5 text-emerald-400" />
            </div>
            <div>
              <div className="flex items-center gap-2">
                <span className="text-base font-bold text-slate-900">bill-radar</span>
                <span className="inline-flex items-center gap-1 rounded-full bg-emerald-50 px-2 py-0.5 text-[11px] font-medium text-emerald-700">
                  <Shield className="h-3 w-3" />
                  100% 本地离线 · 127.0.0.1
                </span>
              </div>
              <p className="text-[11px] text-slate-500">多渠道脏账单自动清洗合并 & 订阅防刺客雷达</p>
            </div>
          </div>

          <div className="flex flex-wrap items-center gap-2">
            {months.length > 0 && (
              <CustomSelect
                size="sm"
                value={selectedMonth}
                onChange={(next) => void handleMonthChange(next)}
                options={[
                  { value: "all", label: `全部已导入月份 (${months.length} 个月)` },
                  ...months.map((m) => ({ value: m, label: m })),
                ]}
                className="min-w-44"
              />
            )}

            <button
              type="button"
              onClick={() => setImportOpen(true)}
              className="inline-flex items-center gap-1.5 rounded-lg bg-slate-900 px-3.5 py-1.5 text-xs font-semibold text-white hover:bg-slate-700"
            >
              <Upload className="h-3.5 w-3.5" />
              导入账单
            </button>

            {hasData && (
              <button
                type="button"
                onClick={() => void handleReset()}
                className="inline-flex items-center gap-1 rounded-lg border border-slate-300 bg-white px-2.5 py-1.5 text-xs text-slate-600 hover:bg-rose-50 hover:text-rose-700"
                title="清空本地数据库"
              >
                <Trash2 className="h-3.5 w-3.5" />
                清空
              </button>
            )}
          </div>
        </div>

        {hasData && (
          <div className="mx-auto flex max-w-6xl gap-1 px-4">
            <button
              type="button"
              onClick={() => setTab("overview")}
              className={`inline-flex items-center gap-1.5 border-b-2 px-4 py-2.5 text-xs font-semibold transition ${
                tab === "overview"
                  ? "border-slate-900 text-slate-900"
                  : "border-transparent text-slate-500 hover:text-slate-800"
              }`}
            >
              <BarChart3 className="h-4 w-4" />
              净花销总览
            </button>

            <button
              type="button"
              onClick={() => setTab("reviews")}
              className={`inline-flex items-center gap-1.5 border-b-2 px-4 py-2.5 text-xs font-semibold transition ${
                tab === "reviews"
                  ? "border-slate-900 text-slate-900"
                  : "border-transparent text-slate-500 hover:text-slate-800"
              }`}
            >
              <Scale className="h-4 w-4" />
              10秒待复核
              {reviews.pending.length > 0 && (
                <span className="rounded-full bg-amber-500 px-1.5 py-0.5 text-[10px] font-bold text-white">
                  {reviews.pending.length}
                </span>
              )}
            </button>

            <button
              type="button"
              onClick={() => setTab("subscriptions")}
              className={`inline-flex items-center gap-1.5 border-b-2 px-4 py-2.5 text-xs font-semibold transition ${
                tab === "subscriptions"
                  ? "border-slate-900 text-slate-900"
                  : "border-transparent text-slate-500 hover:text-slate-800"
              }`}
            >
              <Radar className="h-4 w-4" />
              防刺客雷达
              <span className="rounded-full bg-slate-100 px-1.5 py-0.5 text-[10px] text-slate-700">
                {subscriptions.filter((s) => s.status !== "ignored").length}
              </span>
            </button>

            <button
              type="button"
              onClick={() => setTab("transactions")}
              className={`inline-flex items-center gap-1.5 border-b-2 px-4 py-2.5 text-xs font-semibold transition ${
                tab === "transactions"
                  ? "border-slate-900 text-slate-900"
                  : "border-transparent text-slate-500 hover:text-slate-800"
              }`}
            >
              <ListChecks className="h-4 w-4" />
              全量明细与证据链
            </button>
          </div>
        )}
      </header>

      {/* Main Content */}
      <main className="mx-auto max-w-6xl px-4 py-6">
        {!hasData ? (
          <div className="mx-auto mt-10 max-w-2xl rounded-3xl border border-slate-200 bg-white p-10 text-center shadow-xs">
            <div className="mx-auto mb-4 flex h-14 w-14 items-center justify-center rounded-2xl bg-emerald-50 text-emerald-600">
              <Upload className="h-7 w-7" />
            </div>
            <h1 className="text-xl font-bold text-slate-900">把账单拖进来，1 分钟算清真实净花销</h1>
            <p className="mt-2 text-sm leading-relaxed text-slate-600">
              支持微信 (.xlsx/.csv/加密.zip)、支付宝 (GBK .csv/.zip) 与银行卡/海外信用卡 CSV。
              也可以点击导入后一键扫描本地 ~/Downloads 下载目录，全程 100% 离线完成。
            </p>
            <div className="mt-6 flex flex-wrap justify-center gap-3">
              <button
                type="button"
                onClick={() => setImportOpen(true)}
                className="inline-flex items-center gap-2 rounded-xl bg-slate-900 px-5 py-2.5 text-sm font-semibold text-white hover:bg-slate-700"
              >
                <Upload className="h-4 w-4" />
                拖拽 / 扫描本地账单文件
              </button>
              <button
                type="button"
                disabled={busyDemo}
                onClick={() => void handleLoadDemo()}
                className="inline-flex items-center gap-2 rounded-xl border border-slate-300 bg-white px-5 py-2.5 text-sm font-semibold text-slate-800 hover:bg-slate-50 disabled:opacity-50"
              >
                <Sparkles className="h-4 w-4 text-emerald-600" />
                {busyDemo ? "正在加载模拟账单..." : "先用 3 个月假数据体验一下"}
              </button>
            </div>
          </div>
        ) : (
          <>
            {tab === "overview" && overview && (
              <OverviewTab
                overview={overview}
                fxEntries={fxEntries}
                categoriesList={categoriesList}
                customCategories={customCategories}
                merchantRules={merchantRules}
                keywordRules={keywordRules}
                selectedMonth={selectedMonth}
                onSelectMonth={handleMonthChange}
                largeThresholdCents={largeThresholdCents}
                onChangeLargeThreshold={handleThresholdChange}
                onCreateCategory={handleCreateCategory}
                onDeleteCategory={handleDeleteCategory}
                onRefresh={() => refreshAll()}
                onJumpToReviews={() => setTab("reviews")}
                onJumpToSubs={() => setTab("subscriptions")}
              />
            )}
            {tab === "reviews" && (
              <ReviewTab
                pending={reviews.pending}
                resolved={reviews.resolved}
                onRefresh={() => refreshAll()}
              />
            )}
            {tab === "subscriptions" && (
              <SubscriptionsTab
                subscriptions={subscriptions}
                onRefresh={() => refreshAll()}
              />
            )}
            {tab === "transactions" && (
              <TransactionsTab
                month={selectedMonth}
                categoriesList={categoriesList}
                customCategories={customCategories}
                onCreateCategory={handleCreateCategory}
                onRefresh={() => refreshAll()}
              />
            )}
          </>
        )}
      </main>

      <ImportModal
        open={importOpen}
        onClose={() => setImportOpen(false)}
        onSuccess={() => refreshAll()}
      />
    </div>
  );
}
