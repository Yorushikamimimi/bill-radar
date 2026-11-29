import type {
  AiGenerateResult,
  AiStatus,
  AiSuggestionItem,
  CategoriesResponse,
  CategoryBudgetItem,
  CsvMappingConfig,
  DownloadScanFile,
  FxActiveEntry,
  ImportResponse,
  KeywordRuleItem,
  MerchantRuleItem,
  OverviewData,
  ReviewItem,
  SubscriptionItem,
  TransactionItem,
} from "./types";

async function requestJson<T>(url: string, init?: RequestInit): Promise<T> {
  const res = await fetch(url, init);
  if (!res.ok) {
    const errText = await res.text();
    throw new Error(errText || `HTTP ${res.status}`);
  }
  return (await res.json()) as T;
}

export function formatCny(cents: number): string {
  const sign = cents < 0 ? "-" : "";
  const val = Math.abs(cents) / 100;
  return `${sign}¥${val.toLocaleString("zh-CN", {
    minimumFractionDigits: 2,
    maximumFractionDigits: 2,
  })}`;
}

export function formatMoney(cents: number, currency: string): string {
  const val = (cents / 100).toLocaleString("zh-CN", {
    minimumFractionDigits: 2,
    maximumFractionDigits: 2,
  });
  return currency === "CNY" ? `¥${val}` : `${currency} ${val}`;
}

export const api = {
  getMonths: () => requestJson<string[]>("/api/months"),

  getCategories: () => requestJson<CategoriesResponse>("/api/categories"),

  createCategory: (name: string) =>
    requestJson<{
      status: string;
      name: string;
      categories: string[];
      builtin_categories: string[];
      custom_categories: string[];
    }>("/api/categories", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ name }),
    }),

  deleteCategory: (name: string) =>
    requestJson<{ deleted: boolean }>(`/api/categories/${encodeURIComponent(name)}`, {
      method: "DELETE",
    }),

  getOverview: (month: string, largeThresholdCents = 30000) => {
    const sp = new URLSearchParams({
      month,
      large_threshold_cents: String(largeThresholdCents),
    });
    return requestJson<OverviewData>(`/api/overview?${sp.toString()}`);
  },

  getReviews: () =>
    requestJson<{ pending: ReviewItem[]; resolved: ReviewItem[] }>("/api/reviews"),

  decideReview: (linkKey: string, decision: "confirm" | "reject") =>
    requestJson<{ status: string }>("/api/reviews/decide", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ link_key: linkKey, decision }),
    }),

  setPrepaidTransit: (exclude: boolean) =>
    requestJson<{ status: string }>("/api/settings/prepaid-transit", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ exclude_prepaid_transit: exclude }),
    }),

  setFixedLarge: (exclude: boolean) =>
    requestJson<{ status: string }>("/api/settings/fixed-large", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ exclude_fixed_large: exclude }),
    }),

  classifyTransaction: (
    txId: number,
    category: string,
    rememberMerchant = false,
    rememberScope: "auto" | "merchant" | "sub_merchant" = "auto"
  ) =>
    requestJson<{ status: string; category: string }>(`/api/transactions/${txId}/classify`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        category,
        remember_merchant: rememberMerchant,
        remember_scope: rememberScope,
      }),
    }),

  classifyMerchant: (normMerchant: string, category: string) =>
    requestJson<{ status: string; rule_id: number; category: string }>("/api/merchants/classify", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ norm_merchant: normMerchant, category }),
    }),

  getMerchantRules: () => requestJson<MerchantRuleItem[]>("/api/merchant-rules"),

  deleteMerchantRule: (ruleId: number) =>
    requestJson<{ deleted: boolean }>(`/api/merchant-rules/${ruleId}`, { method: "DELETE" }),

  clearTransactionCategoryOverride: (txId: number) =>
    requestJson<{ status: string }>(`/api/transactions/${txId}/classify`, { method: "DELETE" }),

  getKeywordRules: () => requestJson<KeywordRuleItem[]>("/api/keyword-rules"),

  upsertKeywordRule: (keyword: string, category: string) =>
    requestJson<{ status: string; rule_id: number; keyword: string; category: string }>(
      "/api/keyword-rules",
      {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ keyword, category }),
      }
    ),

  deleteKeywordRule: (ruleId: number) =>
    requestJson<{ deleted: boolean }>(`/api/keyword-rules/${ruleId}`, { method: "DELETE" }),

  flagTransaction: (
    txId: number,
    flag: "normal" | "non_expense" | "fixed_large" | "force_expense"
  ) =>
    requestJson<{ status: string; flag: string }>(`/api/transactions/${txId}/flag`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ flag }),
    }),

  getBudgets: () => requestJson<CategoryBudgetItem[]>("/api/budgets"),

  setBudget: (category: string, monthlyLimitCents: number) =>
    requestJson<{ status: string }>("/api/budgets", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ category, monthly_limit_cents: monthlyLimitCents }),
    }),

  deleteBudget: (category: string) =>
    requestJson<{ deleted: boolean }>(`/api/budgets/${encodeURIComponent(category)}`, {
      method: "DELETE",
    }),

  getFxRates: () =>
    requestJson<{ active_entries: FxActiveEntry[]; manual_overrides: Record<string, string> }>(
      "/api/fx-rates"
    ),

  setFxRate: (currency: string, month: string, rate: string) =>
    requestJson<{ status: string }>("/api/fx-rates", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ currency, month, rate }),
    }),

  getSubscriptions: () => requestJson<SubscriptionItem[]>("/api/subscriptions"),

  setSubscriptionStatus: (subId: number, status: "active" | "cancelled" | "ignored") =>
    requestJson<{ status: string }>(`/api/subscriptions/${subId}/status`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ status }),
    }),

  getTransactions: (params: {
    month: string;
    channel: string;
    role: string;
    category: string;
    q: string;
    merchant?: string;
    sort?: "time_desc" | "amount_desc";
    min_cents?: number;
  }) => {
    const sp = new URLSearchParams();
    sp.set("month", params.month);
    sp.set("channel", params.channel);
    sp.set("role", params.role);
    sp.set("category", params.category);
    sp.set("q", params.q);
    if (params.merchant) sp.set("merchant", params.merchant);
    if (params.sort) sp.set("sort", params.sort);
    if (params.min_cents && params.min_cents > 0) sp.set("min_cents", String(params.min_cents));
    return requestJson<TransactionItem[]>(`/api/transactions?${sp.toString()}`);
  },

  scanDownloads: (showAll = false) =>
    requestJson<{ downloads_dir: string; files: DownloadScanFile[] }>(
      `/api/downloads/scan?show_all=${showAll ? "true" : "false"}`
    ),

  importFromDownloads: (
    fileNames: string[],
    zipPasswords: Record<string, string>,
    csvMapping?: CsvMappingConfig,
    saveTemplateName?: string
  ) =>
    requestJson<ImportResponse>("/api/imports/from-downloads", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        file_names: fileNames,
        zip_passwords: zipPasswords,
        csv_mapping: csvMapping ?? null,
        save_template_name: saveTemplateName ?? "",
      }),
    }),

  importBills: (
    files: File[],
    zipPasswords: Record<string, string>,
    csvMapping?: CsvMappingConfig,
    saveTemplateName?: string
  ) => {
    const fd = new FormData();
    for (const file of files) {
      fd.append("files", file);
    }
    fd.append("zip_passwords", JSON.stringify(zipPasswords));
    if (csvMapping) {
      fd.append("csv_mapping", JSON.stringify(csvMapping));
    }
    if (saveTemplateName) {
      fd.append("save_template_name", saveTemplateName);
    }
    return requestJson<ImportResponse>("/api/imports", {
      method: "POST",
      body: fd,
    });
  },

  loadDemoFixtures: () =>
    requestJson<ImportResponse>("/api/demo/load-fixtures", { method: "POST" }),

  resetLedger: () => requestJson<{ status: string }>("/api/ledger/reset", { method: "POST" }),

  getAiStatus: () => requestJson<AiStatus>("/api/ai/status"),

  getAiSuggestions: () => requestJson<AiSuggestionItem[]>("/api/ai/suggestions"),

  generateAiSuggestions: (month = "all", limit = 30) =>
    requestJson<AiGenerateResult>("/api/ai/suggestions/generate", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ month, limit }),
    }),

  acceptAiSuggestion: (id: number, category?: string) =>
    requestJson<{ status: string; category: string }>(`/api/ai/suggestions/${id}/accept`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(category ? { category } : {}),
    }),

  rejectAiSuggestion: (id: number) =>
    requestJson<{ status: string }>(`/api/ai/suggestions/${id}/reject`, { method: "POST" }),
};
