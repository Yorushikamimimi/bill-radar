export interface RuleTraceStep {
  rule_id: string;
  summary: string;
  detail: string;
}

export interface ReconcileLink {
  id: number;
  link_key: string;
  link_type: "cross_channel_dup" | "refund_offset" | "aa_offset" | "credit_repayment" | "transit_topup";
  primary_tx_id: number;
  secondary_tx_id: number;
  offset_cny_cents: number;
  confidence: "high" | "medium";
  rule_id: string;
  reason_text: string;
}

export type AccountingRole =
  | "net_expense"
  | "net_income"
  | "excluded_dup"
  | "excluded_invalid"
  | "excluded_internal"
  | "excluded_refunded"
  | "excluded_user"
  | "prepaid_transit"
  | "fixed_large";

export interface TransactionItem {
  id: number;
  batch_id: number;
  fingerprint: string;
  channel: "wechat" | "alipay" | "bank_csv";
  account_label: string;
  external_tx_id: string;
  tx_time: string;
  post_time: string;
  direction: "expense" | "income" | "neutral";
  orig_currency: string;
  orig_amount_cents: number;
  cny_amount_cents: number;
  fx_rate_used: string;
  fx_source: string;
  raw_merchant: string;
  norm_merchant: string;
  tx_type: string;
  payment_method: string;
  raw_status: string;
  raw_remark: string;
  raw_payload: Record<string, unknown>;
  accounting_role: AccountingRole;
  effective_cny_cents: number;
  category: string;
  category_source: "rule" | "merchant_rule" | "keyword_rule" | "tx_override";
  user_flag: "" | "non_expense" | "fixed_large" | "force_expense";
  is_pending_review: number;
  effective_fx_rate: string;
  effective_fx_source: "native" | "static_table" | "manual";
  effective_cny_base_cents: number;
  rule_trace: RuleTraceStep[];
  links?: ReconcileLink[];
  display_title: string;
  display_subtitle: string;
  platform_tag: string;
  is_aggregator: boolean;
  sub_merchant_key: string;
  sub_merchant_label: string;
  matched_merchant_rule_id?: number | null;
}

export interface KeywordRuleItem {
  id: number;
  keyword: string;
  category: string;
  updated_at: string;
}

export interface CategoriesResponse {
  categories: string[];
  builtin_categories: string[];
  custom_categories: string[];
  fallback: string;
}

export interface WaterfallStep {
  step: string;
  cents: number;
  kind: "total" | "deduct" | "net";
}

export interface CategorySummaryItem {
  category: string;
  cents: number;
  count: number;
  share_pct: number;
  monthly_avg_cents: number;
  budget_cents: number | null;
  budget_used_pct: number | null;
}

export interface LargeExpenseItem {
  id: number;
  tx_time: string;
  channel: "wechat" | "alipay" | "bank_csv";
  raw_merchant: string;
  norm_merchant: string;
  display_title: string;
  display_subtitle: string;
  platform_tag: string;
  is_aggregator: boolean;
  category: string;
  accounting_role: AccountingRole;
  user_flag: "" | "non_expense" | "fixed_large" | "force_expense";
  effective_cny_cents: number;
  effective_cny_base_cents: number;
  orig_currency: string;
  orig_amount_cents: number;
  raw_remark: string;
  product: string;
  is_excluded_by_toggle: boolean;
}

export interface UnclassifiedMerchantItem {
  norm_merchant: string;
  sample_raw_merchant: string;
  total_cents: number;
  tx_count: number;
  latest_tx_time: string;
  is_aggregator: boolean;
}

export interface TopMerchantItem {
  norm_merchant: string;
  display_merchant: string;
  category: string;
  total_cents: number;
  tx_count: number;
  avg_cents: number;
}

export interface MonthlyTrendItem {
  month: string;
  net_expense_cents: number;
  raw_expense_cents: number;
  by_category: Record<string, number>;
}

export interface MerchantRuleItem {
  id: number;
  norm_merchant: string;
  category: string;
  updated_at: string;
}

export interface CategoryBudgetItem {
  category: string;
  monthly_limit_cents: number;
  updated_at: string;
}

export interface DownloadScanFile {
  file_name: string;
  size_bytes: number;
  modified_at: string;
  ext: string;
  is_encrypted_zip: boolean;
  likely_channel: "wechat" | "alipay" | "bank_csv" | "unknown";
}

export interface OverviewData {
  month: string;
  month_span: number;
  large_threshold_cents: number;
  exclude_prepaid_transit: boolean;
  exclude_fixed_large: boolean;
  fixed_large_count: number;
  raw_expense_cents: number;
  excluded_invalid_internal_cents: number;
  excluded_dup_cents: number;
  excluded_prepaid_cents: number;
  excluded_user_cents: number;
  excluded_fixed_large_cents: number;
  refund_and_aa_offset_cents: number;
  excluded_total_cents: number;
  net_expense_cents: number;
  pending_review_count: number;
  active_subscriptions_count: number;
  active_subscriptions_monthly_cents: number;
  active_subscriptions_annual_cents: number;
  waterfall: WaterfallStep[];
  categories: CategorySummaryItem[];
  channels: { channel: string; cents: number }[];
  large_expenses: LargeExpenseItem[];
  unclassified_merchants: UnclassifiedMerchantItem[];
  unclassified_total_cents: number;
  unclassified_share_pct: number;
  top_merchants: TopMerchantItem[];
  monthly_trend: MonthlyTrendItem[];
  budgets: CategoryBudgetItem[];
  transaction_count: number;
}

export interface ReviewItem extends ReconcileLink {
  decision: "confirm" | "reject" | null;
  primary_tx: TransactionItem | null;
  secondary_tx: TransactionItem | null;
}

export interface SubscriptionItem {
  id: number;
  sub_key: string;
  norm_merchant: string;
  display_name: string;
  billing_cycle: string;
  avg_orig_cents: number;
  orig_currency: string;
  est_monthly_cny_cents: number;
  est_annual_cny_cents: number;
  charge_count: number;
  last_charge_date: string;
  next_expected_date: string;
  detection_source: "lexicon" | "cadence" | "both";
  price_hike_pct: number;
  status: "active" | "cancelled" | "ignored";
  recharged_after_cancel: boolean;
  channel_summary: string;
  unsubscribe_hint: string;
  evidence_tx_ids: number[];
}

export interface FxActiveEntry {
  currency: string;
  month: string;
  rate: string;
  source: "static_table" | "manual";
}

export interface NeedsPasswordPrompt {
  file_name: string;
  reason: "missing" | "invalid";
  message: string;
}

export interface NeedsCsvMappingPrompt {
  file_name: string;
  headers: string[];
  sample_rows: string[][];
}

export interface ImportBatchSummary {
  file_name: string;
  channel: string;
  status: string;
  row_count: number;
  inserted_count: number;
  skipped_dup_count: number;
}

export interface ImportResponse {
  imported: ImportBatchSummary[];
  needs_password: NeedsPasswordPrompt[];
  needs_csv_mapping: NeedsCsvMappingPrompt[];
  errors: { file_name: string; message: string }[];
}

export interface CsvMappingConfig {
  date_col: string;
  post_date_col?: string;
  merchant_col: string;
  amount_col: string;
  currency_col?: string;
  default_currency: string;
  cny_amount_col?: string;
  direction_col?: string;
  account_label: string;
  negative_is_income: boolean;
}

export interface AiStatus {
  running: boolean;
  installed: boolean;
  model: string;
}

export interface AiSuggestionItem {
  id: number;
  merchant_key: string;
  sample_merchant: string;
  sample_product: string;
  suggested_category: string;
  model: string;
  status: string;
  tx_count: number;
  total_cents: number;
}

export interface AiGenerateResult {
  asked: number;
  suggested: number;
  unsure: number;
  model: string;
  started_ollama: boolean;
  pending: AiSuggestionItem[];
}
