import { useCallback, useEffect, useState } from "react";
import { Clock3, Moon, Sparkles, Sun, Trash2, Upload } from "lucide-react";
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
type ThemeMode = "auto" | "day" | "night";

// 嵌在夜灯控制台里（?embed=1）时，日夜由控制台用 postMessage 告诉我们；单独打开时自己按时间走。
const embedded = new URLSearchParams(window.location.search).get("embed") === "1";
const CONSOLE_ORIGINS = new Set(["http://127.0.0.1:61702", "http://localhost:61702"]);
const THEME_KEY = "bill-radar-theme";

function isNightHour(d = new Date()): boolean {
  const h = d.getHours();
  return h >= 19 || h < 6; // 和控制台一样：19:00–6:00 换夜间
}

function useYedengTheme(): [ThemeMode, (m: ThemeMode) => void] {
  const [mode, setMode] = useState<ThemeMode>(() => {
    try {
      const saved = localStorage.getItem(THEME_KEY);
      if (saved === "day" || saved === "night" || saved === "auto") return saved;
    } catch {
      /* 读不到就跟时间 */
    }
    return "auto";
  });
  const [consoleNight, setConsoleNight] = useState<boolean | null>(null);
  const [tick, setTick] = useState(0);

  useEffect(() => {
    if (!embedded) return;
    const onMsg = (e: MessageEvent) => {
      if (!CONSOLE_ORIGINS.has(e.origin)) return;
      const d = e.data as { type?: string; night?: boolean } | null;
      if (d && d.type === "qy-theme" && typeof d.night === "boolean") setConsoleNight(d.night);
    };
    window.addEventListener("message", onMsg);
    window.parent?.postMessage({ type: "bill-radar-ready" }, "*");
    return () => window.removeEventListener("message", onMsg);
  }, []);

  useEffect(() => {
    if (mode !== "auto") return;
    const id = window.setInterval(() => setTick((t) => t + 1), 60_000);
    return () => window.clearInterval(id);
  }, [mode]);

  useEffect(() => {
    const night =
      embedded && consoleNight !== null ? consoleNight : mode === "night" || (mode === "auto" && isNightHour());
    document.documentElement.toggleAttribute("data-night", night);
  }, [mode, consoleNight, tick]);

  const update = (m: ThemeMode) => {
    setMode(m);
    try {
      localStorage.setItem(THEME_KEY, m);
    } catch {
      /* 存不了也不影响当次 */
    }
  };
  return [mode, update];
}

function ThemeSeg({ mode, onChange }: { mode: ThemeMode; onChange: (m: ThemeMode) => void }) {
  const items: [ThemeMode, string, typeof Sun][] = [
    ["auto", "自动", Clock3],
    ["day", "白天", Sun],
    ["night", "夜晚", Moon],
  ];
  return (
    <div className="yd-seg" role="radiogroup" aria-label="配色">
      {items.map(([m, label, Icon]) => (
        <button
          key={m}
          type="button"
          role="radio"
          aria-checked={mode === m}
          aria-pressed={mode === m}
          title={m === "auto" ? "19:00–6:00 自动换夜间" : undefined}
          onClick={() => onChange(m)}
          className="!px-3 !py-1 !text-xs"
        >
          <Icon className="h-3 w-3" />
          {label}
        </button>
      ))}
    </div>
  );
}

export default function App() {
  const [themeMode, setThemeMode] = useYedengTheme();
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
  const subCount = subscriptions.filter((s) => s.status !== "ignored").length;
  const tabs: { id: TabId; label: string; badge?: number; badgeMute?: boolean }[] = [
    { id: "overview", label: "总览" },
    { id: "reviews", label: "待复核", badge: reviews.pending.length },
    { id: "subscriptions", label: "防刺客", badge: subCount, badgeMute: true },
    { id: "transactions", label: "明细与证据链" },
  ];

  return (
    <div className="min-h-screen">
      <header className={`mx-auto max-w-[1180px] px-8 ${embedded ? "pt-7" : "pt-8"}`}>
        <div className="mb-5 flex flex-wrap items-end gap-x-6 gap-y-3">
          <div>
            <h1 className="yd-title">
              账<em>本</em>
            </h1>
            <p className="mt-1.5 text-sm text-slate-600">
              微信、支付宝、银行卡账单合到一起，去掉重复和冲正，算出这个月真正花了多少。
            </p>
          </div>
          <div className="ml-auto flex flex-col items-end gap-2">
            <div className="text-right font-mono text-xs leading-relaxed text-slate-500">
              <span className="mr-1.5 inline-block h-[7px] w-[7px] rounded-full bg-emerald-500" />
              <b className="font-medium text-slate-600">本地账本</b> · 127.0.0.1 · 数据只在本机
              <br />
              {months.length > 0 ? `已导入 ${[...months].sort()[0]} – ${[...months].sort()[months.length - 1]} · ${months.length} 个月` : "还没有导入账单"}
            </div>
            {!embedded && <ThemeSeg mode={themeMode} onChange={setThemeMode} />}
          </div>
        </div>

        <div className="mb-6 flex flex-wrap items-center gap-2.5">
          {hasData && (
            <div className="yd-seg" role="tablist" aria-label="账本页面">
              {tabs.map((t) => (
                <button
                  key={t.id}
                  type="button"
                  role="tab"
                  aria-pressed={tab === t.id}
                  aria-selected={tab === t.id}
                  onClick={() => setTab(t.id)}
                >
                  {t.label}
                  {t.badge !== undefined && t.badge > 0 && (
                    <span
                      className={`rounded-full px-1.5 font-mono text-[11px] font-semibold leading-[18px] ${
                        t.badgeMute ? "bg-slate-200 text-slate-600" : "bg-amber-500 text-white"
                      }`}
                    >
                      {t.badge}
                    </span>
                  )}
                </button>
              ))}
            </div>
          )}
          <div className="flex-1" />
          {months.length > 0 && (
            <CustomSelect
              size="sm"
              value={selectedMonth}
              onChange={(next) => void handleMonthChange(next)}
              options={[
                { value: "all", label: `全部月份（${months.length} 个月）` },
                ...months.map((m) => ({ value: m, label: m })),
              ]}
              className="min-w-44"
            />
          )}
          <button type="button" onClick={() => setImportOpen(true)} className="yd-btn">
            <Upload className="h-3.5 w-3.5" />
            导入账单
          </button>
          {hasData && (
            <button
              type="button"
              onClick={() => void handleReset()}
              className="yd-ghost danger"
              title="清空本地数据库"
            >
              <Trash2 className="h-3.5 w-3.5" />
              清空
            </button>
          )}
        </div>
      </header>

      {/* Main Content */}
      <main className="mx-auto max-w-[1180px] px-8 pb-16">
        {!hasData ? (
          <div className="yd-rise mx-auto mt-6 max-w-2xl rounded-3xl bg-slate-50 p-10 text-center">
            <div className="mx-auto mb-4 flex h-14 w-14 items-center justify-center rounded-full bg-white text-slate-900">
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
                className="yd-btn"
              >
                <Upload className="h-4 w-4" />
                拖拽 / 扫描本地账单文件
              </button>
              <button
                type="button"
                disabled={busyDemo}
                onClick={() => void handleLoadDemo()}
                className="yd-ghost"
              >
                <Sparkles className="h-4 w-4 text-indigo-600" />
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
