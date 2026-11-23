import { useState } from "react";
import { Check, XCircle, Scale, CheckCircle2 } from "lucide-react";
import { api, formatCny } from "../api";
import type { ReviewItem } from "../types";

interface ReviewTabProps {
  pending: ReviewItem[];
  resolved: ReviewItem[];
  onRefresh: () => Promise<void>;
}

const LINK_TYPE_LABELS: Record<string, string> = {
  aa_offset: "疑似好友 AA 拼单冲正",
  cross_channel_dup: "疑似优惠微差跨渠道重复",
  refund_offset: "疑似模糊退款冲正",
};

export function ReviewTab({ pending, resolved, onRefresh }: ReviewTabProps) {
  const [busyKey, setBusyKey] = useState<string | null>(null);

  async function decide(linkKey: string, decision: "confirm" | "reject") {
    setBusyKey(linkKey);
    try {
      await api.decideReview(linkKey, decision);
      await onRefresh();
    } finally {
      setBusyKey(null);
    }
  }

  return (
    <div className="space-y-6">
      <div className="rounded-2xl border border-amber-200 bg-amber-50/60 p-4 text-xs text-amber-900">
        <strong>为什么放进这里？</strong> 涉及好友 AA 转账或银行立减差额的账目，系统不擅自作主扣减。只需花 10 秒点一次确认，真实净花销会立即重算更新。
      </div>

      {pending.length === 0 ? (
        <div className="rounded-2xl border border-slate-200 bg-white p-10 text-center shadow-xs">
          <CheckCircle2 className="mx-auto mb-3 h-10 w-10 text-emerald-500" />
          <p className="text-sm font-semibold text-slate-900">全部灰色账目已复核完毕</p>
          <p className="mt-1 text-xs text-slate-500">当前净花销统计已达到 100% 确定状态</p>
        </div>
      ) : (
        <div className="space-y-4">
          {pending.map((item) => (
            <div
              key={item.link_key}
              className="rounded-2xl border border-slate-200 bg-white p-5 shadow-xs"
            >
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div className="flex items-center gap-2">
                  <span className="inline-flex items-center gap-1 rounded-full bg-amber-100 px-2.5 py-0.5 text-xs font-medium text-amber-900">
                    <Scale className="h-3.5 w-3.5" />
                    {LINK_TYPE_LABELS[item.link_type] || item.link_type}
                  </span>
                  <span className="text-xs text-slate-400">规则 {item.rule_id}</span>
                </div>
                <span className="text-sm font-bold text-slate-900 tabular-nums">
                  涉及冲减/剔除 {formatCny(item.offset_cny_cents)}
                </span>
              </div>

              <p className="mt-3 text-sm leading-relaxed text-slate-800">{item.reason_text}</p>

              <div className="mt-3 grid grid-cols-1 gap-3 sm:grid-cols-2">
                {item.primary_tx && (
                  <div className="rounded-xl bg-slate-50 p-3 text-xs">
                    <div className="font-semibold text-slate-700">主记录（保留原消费）</div>
                    <div className="mt-1 text-slate-900">
                      {item.primary_tx.raw_merchant} ·{" "}
                      <span className="font-semibold tabular-nums">
                        {formatCny(item.primary_tx.effective_cny_base_cents)}
                      </span>
                    </div>
                    <div className="mt-0.5 text-slate-500">
                      {item.primary_tx.tx_time} · {item.primary_tx.account_label}
                    </div>
                  </div>
                )}
                {item.secondary_tx && (
                  <div className="rounded-xl bg-slate-50 p-3 text-xs">
                    <div className="font-semibold text-slate-700">关联记录（待裁决项）</div>
                    <div className="mt-1 text-slate-900">
                      {item.secondary_tx.raw_merchant} ·{" "}
                      <span className="font-semibold tabular-nums">
                        {formatCny(item.secondary_tx.effective_cny_base_cents)}
                      </span>
                    </div>
                    <div className="mt-0.5 text-slate-500">
                      {item.secondary_tx.tx_time} · {item.secondary_tx.account_label}
                    </div>
                  </div>
                )}
              </div>

              <div className="mt-4 flex flex-wrap gap-2.5">
                <button
                  type="button"
                  disabled={busyKey === item.link_key}
                  onClick={() => void decide(item.link_key, "confirm")}
                  className="inline-flex items-center gap-1.5 rounded-lg bg-emerald-600 px-4 py-2 text-xs font-semibold text-white hover:bg-emerald-700 disabled:opacity-50"
                >
                  <Check className="h-4 w-4" />
                  {item.link_type === "aa_offset" ? "确认是 AA，从支出中冲减" : "确认重复，剔除此银行记录"}
                </button>
                <button
                  type="button"
                  disabled={busyKey === item.link_key}
                  onClick={() => void decide(item.link_key, "reject")}
                  className="inline-flex items-center gap-1.5 rounded-lg border border-slate-300 bg-white px-4 py-2 text-xs font-medium text-slate-700 hover:bg-slate-50 disabled:opacity-50"
                >
                  <XCircle className="h-4 w-4" />
                  不是，保留独立记账
                </button>
              </div>
            </div>
          ))}
        </div>
      )}

      {resolved.length > 0 && (
        <div className="rounded-2xl border border-slate-200 bg-white p-5 shadow-xs">
          <h3 className="mb-3 text-sm font-semibold text-slate-900">
            已复核历史（{resolved.length} 条，可随时改判）
          </h3>
          <div className="space-y-2.5">
            {resolved.map((item) => (
              <div
                key={item.link_key}
                className="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-slate-100 bg-slate-50 px-4 py-2.5 text-xs"
              >
                <div className="flex-1 text-slate-700">
                  <span className="mr-2 font-semibold">
                    [{item.decision === "confirm" ? "已确认冲减/剔除" : "已否决保留"}]
                  </span>
                  {item.reason_text}
                </div>
                <button
                  type="button"
                  disabled={busyKey === item.link_key}
                  onClick={() =>
                    void decide(
                      item.link_key,
                      item.decision === "confirm" ? "reject" : "confirm"
                    )
                  }
                  className="rounded border border-slate-300 bg-white px-2.5 py-1 text-slate-700 hover:bg-slate-100"
                >
                  撤销重判
                </button>
              </div>
            ))}
          </div>
        </div>
      )}
    </div>
  );
}
