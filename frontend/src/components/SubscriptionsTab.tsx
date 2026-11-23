import { useState } from "react";
import { AlertTriangle, BellRing, CheckCircle, Ban, TrendingUp } from "lucide-react";
import { api, formatCny, formatMoney } from "../api";
import type { SubscriptionItem } from "../types";

interface SubscriptionsTabProps {
  subscriptions: SubscriptionItem[];
  onRefresh: () => Promise<void>;
}

const CYCLE_LABELS: Record<string, string> = {
  weekly: "每周",
  monthly: "每月",
  quarterly: "每季",
  yearly: "每年",
  unknown: "周期待定",
};

export function SubscriptionsTab({ subscriptions, onRefresh }: SubscriptionsTabProps) {
  const [busyId, setBusyId] = useState<number | null>(null);
  const [showIgnored, setShowIgnored] = useState(false);

  async function updateStatus(subId: number, status: "active" | "cancelled" | "ignored") {
    setBusyId(subId);
    try {
      await api.setSubscriptionStatus(subId, status);
      await onRefresh();
    } finally {
      setBusyId(null);
    }
  }

  const visible = subscriptions.filter((s) => showIgnored || s.status !== "ignored");
  const activeAnnual = subscriptions
    .filter((s) => s.status === "active")
    .reduce((acc, s) => acc + s.est_annual_cny_cents, 0);

  return (
    <div className="space-y-5">
      <div className="flex flex-wrap items-center justify-between gap-3 rounded-2xl border border-slate-200 bg-white p-5 shadow-xs">
        <div>
          <h3 className="text-base font-semibold text-slate-900">自动续费与订阅刺客雷达</h3>
          <p className="mt-0.5 text-xs text-slate-500">
            三层防线：内置国内外订阅词库（首月即捕获）+ 跨月周期/±8%汇率浮动聚簇 + 涨价与已退订复扣告警
          </p>
        </div>
        <div className="flex items-center gap-4">
          <div className="text-right">
            <div className="text-xs text-slate-500">活跃订阅年化总支出</div>
            <div className="text-xl font-bold text-rose-600 tabular-nums">
              {formatCny(activeAnnual)}
            </div>
          </div>
          <label className="flex cursor-pointer items-center gap-1.5 text-xs text-slate-600">
            <input
              type="checkbox"
              checked={showIgnored}
              onChange={(e) => setShowIgnored(e.target.checked)}
              className="rounded border-slate-300"
            />
            显示已忽略
          </label>
        </div>
      </div>

      {visible.length === 0 ? (
        <div className="rounded-2xl border border-slate-200 bg-white p-10 text-center text-sm text-slate-500">
          暂无命中的订阅刺客记录
        </div>
      ) : (
        <div className="space-y-3">
          {visible.map((sub) => (
            <div
              key={sub.sub_key}
              className={`rounded-2xl border bg-white p-5 shadow-xs ${
                sub.recharged_after_cancel
                  ? "border-rose-400 bg-rose-50/40"
                  : sub.status === "cancelled"
                  ? "border-slate-200 opacity-75"
                  : "border-slate-200"
              }`}
            >
              <div className="flex flex-wrap items-start justify-between gap-4">
                <div className="space-y-1.5">
                  <div className="flex flex-wrap items-center gap-2">
                    <h4 className="text-base font-bold text-slate-900">{sub.display_name}</h4>
                    <span className="rounded-full bg-slate-100 px-2.5 py-0.5 text-xs font-medium text-slate-700">
                      {CYCLE_LABELS[sub.billing_cycle] || sub.billing_cycle} · 已扣 {sub.charge_count} 次
                    </span>
                    {sub.orig_currency !== "CNY" && (
                      <span className="rounded-full bg-indigo-50 px-2.5 py-0.5 text-xs font-medium text-indigo-700">
                        海外/外币 ({sub.orig_currency})
                      </span>
                    )}
                    {sub.detection_source === "lexicon" && sub.charge_count === 1 && (
                      <span className="inline-flex items-center gap-1 rounded-full bg-amber-100 px-2.5 py-0.5 text-xs font-medium text-amber-800">
                        <BellRing className="h-3 w-3" />
                        首月/单月词库预警
                      </span>
                    )}
                    {sub.detection_source === "cadence" && (
                      <span className="rounded-full bg-cyan-50 px-2.5 py-0.5 text-xs font-medium text-cyan-700">
                        跨月周期算法捕获
                      </span>
                    )}
                    {sub.price_hike_pct > 0 && (
                      <span className="inline-flex items-center gap-1 rounded-full bg-rose-100 px-2.5 py-0.5 text-xs font-semibold text-rose-700">
                        <TrendingUp className="h-3 w-3" />
                        涨价预警 +{sub.price_hike_pct.toFixed(1)}%
                      </span>
                    )}
                    {sub.recharged_after_cancel && (
                      <span className="inline-flex items-center gap-1 rounded-full bg-rose-600 px-2.5 py-0.5 text-xs font-semibold text-white">
                        <AlertTriangle className="h-3 w-3" />
                        已退订却再次扣款！
                      </span>
                    )}
                  </div>

                  <div className="text-xs text-slate-600">
                    扣款渠道：{sub.channel_summary} · 最近扣款：{sub.last_charge_date} · 预计下次：{sub.next_expected_date}
                  </div>
                  <div className="text-xs text-slate-500">
                    退订指引：{sub.unsubscribe_hint}
                  </div>
                </div>

                <div className="flex flex-col items-end gap-2">
                  <div className="text-right">
                    <div className="text-lg font-bold text-slate-900 tabular-nums">
                      {formatCny(sub.est_annual_cny_cents)}
                      <span className="text-xs font-normal text-slate-500"> / 年</span>
                    </div>
                    <div className="text-xs text-slate-500 tabular-nums">
                      均价 {formatMoney(sub.avg_orig_cents, sub.orig_currency)} · 折合{" "}
                      {formatCny(sub.est_monthly_cny_cents)}/月
                    </div>
                  </div>

                  <div className="flex items-center gap-1.5">
                    {sub.status !== "active" && (
                      <button
                        type="button"
                        disabled={busyId === sub.id}
                        onClick={() => void updateStatus(sub.id, "active")}
                        className="rounded-lg border border-slate-300 bg-white px-2.5 py-1 text-xs font-medium text-slate-700 hover:bg-slate-50"
                      >
                        恢复保留
                      </button>
                    )}
                    {sub.status !== "cancelled" && (
                      <button
                        type="button"
                        disabled={busyId === sub.id}
                        onClick={() => void updateStatus(sub.id, "cancelled")}
                        className="inline-flex items-center gap-1 rounded-lg bg-emerald-600 px-2.5 py-1 text-xs font-medium text-white hover:bg-emerald-700"
                      >
                        <CheckCircle className="h-3.5 w-3.5" />
                        已去退订
                      </button>
                    )}
                    {sub.status !== "ignored" && (
                      <button
                        type="button"
                        disabled={busyId === sub.id}
                        onClick={() => void updateStatus(sub.id, "ignored")}
                        className="inline-flex items-center gap-1 rounded-lg border border-slate-300 bg-white px-2.5 py-1 text-xs font-medium text-slate-600 hover:bg-slate-100"
                      >
                        <Ban className="h-3.5 w-3.5" />
                        非订阅忽略
                      </button>
                    )}
                  </div>
                </div>
              </div>
            </div>
          ))}
        </div>
      )}
    </div>
  );
}
