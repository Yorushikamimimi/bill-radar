import { useRef, useState } from "react";
import {
  AlertCircle,
  CheckCircle2,
  FolderSearch,
  Lock,
  Sparkles,
  TableProperties,
  Upload,
  X,
} from "lucide-react";
import { api } from "../api";
import type {
  CsvMappingConfig,
  DownloadScanFile,
  ImportBatchSummary,
  ImportResponse,
  NeedsCsvMappingPrompt,
  NeedsPasswordPrompt,
} from "../types";

interface ImportModalProps {
  open: boolean;
  onClose: () => void;
  onSuccess: () => Promise<void>;
}

const CHANNEL_BADGE: Record<string, { label: string; cls: string }> = {
  wechat: { label: "微信", cls: "bg-emerald-50 text-emerald-700" },
  alipay: { label: "支付宝", cls: "bg-sky-50 text-sky-700" },
  bank_csv: { label: "银行/卡", cls: "bg-indigo-50 text-indigo-700" },
  unknown: { label: "待识别", cls: "bg-slate-100 text-slate-600" },
};

function formatFileSize(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
}

export function ImportModal({ open, onClose, onSuccess }: ImportModalProps) {
  const inputRef = useRef<HTMLInputElement | null>(null);
  const [dragging, setDragging] = useState(false);
  const [busy, setBusy] = useState(false);

  const [importSource, setImportSource] = useState<"upload" | "downloads">("upload");
  const [pendingFiles, setPendingFiles] = useState<File[]>([]);
  const [pendingDownloadNames, setPendingDownloadNames] = useState<string[]>([]);
  const [needsPasswords, setNeedsPasswords] = useState<NeedsPasswordPrompt[]>([]);
  const [passwordInputs, setPasswordInputs] = useState<Record<string, string>>({});

  const [csvPrompt, setCsvPrompt] = useState<NeedsCsvMappingPrompt | null>(null);
  const [csvMapping, setCsvMapping] = useState<CsvMappingConfig>({
    date_col: "",
    merchant_col: "",
    amount_col: "",
    currency_col: "",
    default_currency: "CNY",
    account_label: "自定义银行卡",
    negative_is_income: true,
  });
  const [templateName, setTemplateName] = useState("");

  // Local ~/Downloads scanner state
  const [scanningDownloads, setScanningDownloads] = useState(false);
  const [showAllDownloads, setShowAllDownloads] = useState(false);
  const [scannedDir, setScannedDir] = useState<string | null>(null);
  const [downloadFiles, setDownloadFiles] = useState<DownloadScanFile[]>([]);
  const [selectedDownloads, setSelectedDownloads] = useState<string[]>([]);

  const [importedSummaries, setImportedSummaries] = useState<ImportBatchSummary[]>([]);
  const [errorMsgs, setErrorMsgs] = useState<string[]>([]);

  if (!open) return null;

  async function applyImportResponse(
    res: ImportResponse,
    source: "upload" | "downloads",
    submittedFiles: File[],
    submittedDownloadNames: string[]
  ) {
    if (res.imported.length > 0) {
      setImportedSummaries((prev) => [...prev, ...res.imported]);
    }
    if (res.errors.length > 0) {
      setErrorMsgs(res.errors.map((e) => `${e.file_name}: ${e.message}`));
    }

    if (res.needs_password.length > 0) {
      setNeedsPasswords(res.needs_password);
      if (source === "upload") {
        setPendingFiles(
          submittedFiles.filter((f) => res.needs_password.some((np) => np.file_name === f.name))
        );
      } else {
        setPendingDownloadNames(
          submittedDownloadNames.filter((name) =>
            res.needs_password.some((np) => np.file_name === name)
          )
        );
      }
    } else {
      setNeedsPasswords([]);
    }

    if (res.needs_csv_mapping.length > 0) {
      const first = res.needs_csv_mapping[0];
      setCsvPrompt(first);
      setCsvMapping({
        date_col: first.headers[0] || "",
        merchant_col: first.headers[1] || first.headers[0] || "",
        amount_col: first.headers[2] || first.headers[0] || "",
        currency_col: "",
        default_currency: "CNY",
        account_label: "自定义银行卡",
        negative_is_income: true,
      });
      if (res.needs_password.length === 0) {
        if (source === "upload") {
          setPendingFiles(submittedFiles.filter((f) => f.name === first.file_name));
        } else {
          setPendingDownloadNames(submittedDownloadNames.filter((n) => n === first.file_name));
        }
      }
    } else {
      setCsvPrompt(null);
    }

    await onSuccess();
    if (
      res.needs_password.length === 0 &&
      res.needs_csv_mapping.length === 0 &&
      res.errors.length === 0
    ) {
      setPendingFiles([]);
      setPendingDownloadNames([]);
      if (source === "downloads") {
        setSelectedDownloads([]);
      }
    }
  }

  async function processUpload(
    files: File[],
    passwords: Record<string, string>,
    mapping?: CsvMappingConfig,
    saveTplName?: string
  ) {
    setBusy(true);
    setErrorMsgs([]);
    setImportSource("upload");
    try {
      const res = await api.importBills(files, passwords, mapping, saveTplName);
      await applyImportResponse(res, "upload", files, []);
    } catch (err) {
      setErrorMsgs([err instanceof Error ? err.message : "导入失败"]);
    } finally {
      setBusy(false);
    }
  }

  async function processDownloadsImport(
    fileNames: string[],
    passwords: Record<string, string>,
    mapping?: CsvMappingConfig,
    saveTplName?: string
  ) {
    if (fileNames.length === 0) return;
    setBusy(true);
    setErrorMsgs([]);
    setImportSource("downloads");
    try {
      const res = await api.importFromDownloads(fileNames, passwords, mapping, saveTplName);
      await applyImportResponse(res, "downloads", [], fileNames);
    } catch (err) {
      setErrorMsgs([err instanceof Error ? err.message : "从下载目录导入失败"]);
    } finally {
      setBusy(false);
    }
  }

  function handleFileList(list: FileList | null) {
    if (!list || list.length === 0) return;
    const files = Array.from(list);
    setImportedSummaries([]);
    setPendingFiles(files);
    setPendingDownloadNames([]);
    void processUpload(files, {});
  }

  async function handleScanDownloads(nextShowAll?: boolean) {
    const showAllFlag = nextShowAll ?? showAllDownloads;
    setScanningDownloads(true);
    setErrorMsgs([]);
    try {
      const res = await api.scanDownloads(showAllFlag);
      setScannedDir(res.downloads_dir);
      setDownloadFiles(res.files);
      setSelectedDownloads([]);
    } catch (err) {
      setErrorMsgs([err instanceof Error ? err.message : "扫描下载目录失败"]);
    } finally {
      setScanningDownloads(false);
    }
  }

  function toggleDownloadSelect(fname: string) {
    setSelectedDownloads((prev) =>
      prev.includes(fname) ? prev.filter((x) => x !== fname) : [...prev, fname]
    );
  }

  async function submitPasswords() {
    if (importSource === "downloads") {
      await processDownloadsImport(pendingDownloadNames, passwordInputs);
    } else {
      await processUpload(pendingFiles, passwordInputs);
    }
  }

  async function submitCsvMapping() {
    if (!csvPrompt) return;
    if (importSource === "downloads") {
      await processDownloadsImport(
        [csvPrompt.file_name],
        passwordInputs,
        csvMapping,
        templateName
      );
    } else {
      const targetFiles = pendingFiles.filter((f) => f.name === csvPrompt.file_name);
      await processUpload(targetFiles, passwordInputs, csvMapping, templateName);
    }
  }

  async function handleDemoLoad() {
    setBusy(true);
    setErrorMsgs([]);
    try {
      const res = await api.loadDemoFixtures();
      setImportedSummaries(res.imported);
      await onSuccess();
      onClose();
    } catch (err) {
      setErrorMsgs([err instanceof Error ? err.message : "加载模拟样本失败"]);
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-slate-900/50 p-4 backdrop-blur-xs">
      <div className="max-h-[90vh] w-full max-w-2xl overflow-y-auto rounded-2xl bg-white p-6 shadow-2xl">
        <div className="mb-4 flex items-center justify-between">
          <div>
            <h2 className="text-lg font-semibold text-slate-900">导入多渠道账单</h2>
            <p className="text-xs text-slate-500">
              100% 本地内存解析落库，绝不上传云端。支持重复文件自动跳过。
            </p>
          </div>
          <button
            type="button"
            onClick={onClose}
            className="rounded-lg p-1.5 text-slate-400 hover:bg-slate-100 hover:text-slate-700"
          >
            <X className="h-5 w-5" />
          </button>
        </div>

        <div
          onDragOver={(e) => {
            e.preventDefault();
            setDragging(true);
          }}
          onDragLeave={() => setDragging(false)}
          onDrop={(e) => {
            e.preventDefault();
            setDragging(false);
            handleFileList(e.dataTransfer.files);
          }}
          onClick={() => inputRef.current?.click()}
          className={`cursor-pointer rounded-xl border-2 border-dashed p-7 text-center transition ${
            dragging
              ? "border-emerald-500 bg-emerald-50"
              : "border-slate-300 bg-slate-50 hover:border-slate-400"
          }`}
        >
          <input
            ref={inputRef}
            type="file"
            multiple
            accept=".csv,.xlsx,.zip"
            className="hidden"
            onChange={(e) => handleFileList(e.target.files)}
          />
          <Upload className="mx-auto mb-2.5 h-8 w-8 text-emerald-600" />
          <p className="text-sm font-medium text-slate-800">
            将微信 (.xlsx/.csv/.zip)、支付宝 (.csv/.zip)、银行卡/海外卡 CSV 拖到这里，或点击选择
          </p>
          <p className="mt-1 text-xs text-slate-500">
            从邮箱下载的加密 .zip 无需手动解压，直接拖进来填 6 位提取码即可
          </p>
        </div>

        {/* One-Click ~/Downloads Scanner Panel */}
        <div className="mt-3 rounded-xl border border-slate-200 bg-slate-50/70 p-3.5 text-xs">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div className="flex items-center gap-2">
              <FolderSearch className="h-4 w-4 text-slate-600" />
              <span className="font-semibold text-slate-800">从本地 Downloads 下载目录直接导入</span>
            </div>
            <div className="flex items-center gap-3">
              <label className="flex cursor-pointer items-center gap-1.5 text-[11px] text-slate-600">
                <input
                  type="checkbox"
                  checked={showAllDownloads}
                  onChange={(e) => {
                    const next = e.target.checked;
                    setShowAllDownloads(next);
                    if (scannedDir !== null) {
                      void handleScanDownloads(next);
                    }
                  }}
                  className="h-3.5 w-3.5 rounded border-slate-300 text-emerald-600"
                />
                <span>显示全部 .zip/.xlsx/.csv</span>
              </label>

              <button
                type="button"
                disabled={scanningDownloads || busy}
                onClick={() => void handleScanDownloads()}
                className="inline-flex items-center gap-1.5 rounded-full border border-slate-300 bg-white px-3 py-1.5 font-medium text-slate-800 hover:bg-slate-100 disabled:opacity-50"
              >
                <FolderSearch className="h-3.5 w-3.5 text-emerald-600" />
                {scanningDownloads ? "扫描中..." : "一键扫描 ~/Downloads 账单"}
              </button>
            </div>
          </div>

          {scannedDir !== null && (
            <div className="mt-3">
              {downloadFiles.length === 0 ? (
                <div className="rounded-lg border border-slate-200 bg-white px-3 py-2.5 text-[11px] text-slate-500">
                  在 <span className="font-mono">{scannedDir}</span> 未发现疑似微信/支付宝/银行账单文件；如文件名特殊，可勾选「显示全部 .zip/.xlsx/.csv」重扫。
                </div>
              ) : (
                <div className="space-y-2">
                  <div className="max-h-44 divide-y divide-slate-100 overflow-y-auto rounded-lg border border-slate-200 bg-white">
                    {downloadFiles.map((f) => {
                      const badge = CHANNEL_BADGE[f.likely_channel] || CHANNEL_BADGE.unknown;
                      const checked = selectedDownloads.includes(f.file_name);
                      return (
                        <label
                          key={f.file_name}
                          className="flex cursor-pointer items-center justify-between gap-2 px-3 py-2 hover:bg-slate-50"
                        >
                          <div className="flex min-w-0 flex-1 items-center gap-2">
                            <input
                              type="checkbox"
                              checked={checked}
                              onChange={() => toggleDownloadSelect(f.file_name)}
                              className="h-3.5 w-3.5 rounded border-slate-300 text-emerald-600"
                            />
                            <span className={`shrink-0 rounded px-1.5 py-0.5 text-[10px] font-medium ${badge.cls}`}>
                              {badge.label}
                            </span>
                            <span className="truncate font-medium text-slate-800">{f.file_name}</span>
                            {f.is_encrypted_zip && (
                              <span className="inline-flex shrink-0 items-center gap-0.5 rounded bg-amber-50 px-1.5 py-0.5 text-[10px] text-amber-700">
                                <Lock className="h-2.5 w-2.5" />
                                加密
                              </span>
                            )}
                          </div>
                          <span className="shrink-0 text-[10px] text-slate-400 tabular-nums">
                            {formatFileSize(f.size_bytes)} · {f.modified_at.slice(5, 16)}
                          </span>
                        </label>
                      );
                    })}
                  </div>
                  <div className="flex items-center justify-between">
                    <span className="text-[11px] text-slate-500">
                      目录：<span className="font-mono">{scannedDir}</span>
                    </span>
                    <button
                      type="button"
                      disabled={busy || selectedDownloads.length === 0}
                      onClick={() => {
                        setImportedSummaries([]);
                        setPendingFiles([]);
                        setPendingDownloadNames(selectedDownloads);
                        void processDownloadsImport(selectedDownloads, {});
                      }}
                      className="rounded-lg bg-emerald-600 px-3.5 py-1.5 font-medium text-white hover:bg-emerald-700 disabled:opacity-50"
                    >
                      导入已勾选文件 ({selectedDownloads.length})
                    </button>
                  </div>
                </div>
              )}
            </div>
          )}
        </div>

        <div className="mt-3 flex items-center justify-between rounded-xl bg-slate-50 px-4 py-2.5 text-xs text-slate-600">
          <span>只想先体验对账与防刺客效果，不想拿真实账单试？</span>
          <button
            type="button"
            disabled={busy}
            onClick={() => void handleDemoLoad()}
            className="inline-flex items-center gap-1.5 rounded-full bg-slate-900 px-3 py-1.5 font-medium text-white hover:bg-slate-700 disabled:opacity-50"
          >
            <Sparkles className="h-3.5 w-3.5" />
            载入 3 个月全合成模拟测试账单
          </button>
        </div>

        {needsPasswords.length > 0 && (
          <div className="mt-4 rounded-xl border border-amber-200 bg-amber-50 p-4">
            <div className="mb-2 flex items-center gap-2 text-sm font-semibold text-amber-900">
              <Lock className="h-4 w-4" />
              需要输入压缩包 6 位提取码（仅在本次内存解压中使用，绝不保存）
            </div>
            <div className="space-y-2.5">
              {needsPasswords.map((item) => (
                <div key={item.file_name} className="flex flex-col gap-1 sm:flex-row sm:items-center">
                  <div className="flex-1 text-xs text-amber-900">
                    <span className="font-medium">{item.file_name}</span>
                    {item.reason === "invalid" && (
                      <span className="ml-2 text-rose-600">提取码错误，请核对后重试</span>
                    )}
                  </div>
                  <input
                    type="password"
                    placeholder="输入 6 位提取码"
                    value={passwordInputs[item.file_name] || ""}
                    onChange={(e) =>
                      setPasswordInputs((prev) => ({
                        ...prev,
                        [item.file_name]: e.target.value,
                      }))
                    }
                    className="w-44 rounded-lg border border-amber-300 bg-white px-3 py-1.5 text-sm focus:border-emerald-500 focus:outline-none"
                  />
                </div>
              ))}
            </div>
            <button
              type="button"
              disabled={busy}
              onClick={() => void submitPasswords()}
              className="mt-3 rounded-lg bg-amber-700 px-4 py-1.5 text-xs font-medium text-white hover:bg-amber-800 disabled:opacity-50"
            >
              解锁并继续导入
            </button>
          </div>
        )}

        {csvPrompt && (
          <div className="mt-4 rounded-xl border border-blue-200 bg-blue-50 p-4">
            <div className="mb-2 flex items-center gap-2 text-sm font-semibold text-blue-900">
              <TableProperties className="h-4 w-4" />
              未识别的 CSV 表头：{csvPrompt.file_name}（3 步指定列映射）
            </div>
            <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
              <label className="text-xs text-slate-700">
                1. 交易日期列（必填）
                <select
                  value={csvMapping.date_col}
                  onChange={(e) => setCsvMapping({ ...csvMapping, date_col: e.target.value })}
                  className="mt-1 w-full rounded-lg border border-slate-300 bg-white px-2.5 py-1.5 text-xs"
                >
                  {csvPrompt.headers.map((h) => (
                    <option key={h} value={h}>
                      {h}
                    </option>
                  ))}
                </select>
              </label>
              <label className="text-xs text-slate-700">
                2. 商户/摘要列（必填）
                <select
                  value={csvMapping.merchant_col}
                  onChange={(e) => setCsvMapping({ ...csvMapping, merchant_col: e.target.value })}
                  className="mt-1 w-full rounded-lg border border-slate-300 bg-white px-2.5 py-1.5 text-xs"
                >
                  {csvPrompt.headers.map((h) => (
                    <option key={h} value={h}>
                      {h}
                    </option>
                  ))}
                </select>
              </label>
              <label className="text-xs text-slate-700">
                3. 交易金额列（必填）
                <select
                  value={csvMapping.amount_col}
                  onChange={(e) => setCsvMapping({ ...csvMapping, amount_col: e.target.value })}
                  className="mt-1 w-full rounded-lg border border-slate-300 bg-white px-2.5 py-1.5 text-xs"
                >
                  {csvPrompt.headers.map((h) => (
                    <option key={h} value={h}>
                      {h}
                    </option>
                  ))}
                </select>
              </label>
              <label className="text-xs text-slate-700">
                币种列（可选，默认 {csvMapping.default_currency}）
                <select
                  value={csvMapping.currency_col || ""}
                  onChange={(e) => setCsvMapping({ ...csvMapping, currency_col: e.target.value })}
                  className="mt-1 w-full rounded-lg border border-slate-300 bg-white px-2.5 py-1.5 text-xs"
                >
                  <option value="">无（使用默认币种）</option>
                  {csvPrompt.headers.map((h) => (
                    <option key={h} value={h}>
                      {h}
                    </option>
                  ))}
                </select>
              </label>
              <label className="text-xs text-slate-700">
                默认币种
                <select
                  value={csvMapping.default_currency}
                  onChange={(e) =>
                    setCsvMapping({ ...csvMapping, default_currency: e.target.value })
                  }
                  className="mt-1 w-full rounded-lg border border-slate-300 bg-white px-2.5 py-1.5 text-xs"
                >
                  <option value="CNY">CNY（人民币）</option>
                  <option value="USD">USD（美元）</option>
                  <option value="EUR">EUR（欧元）</option>
                  <option value="JPY">JPY（日元）</option>
                  <option value="HKD">HKD（港币）</option>
                </select>
              </label>
              <label className="text-xs text-slate-700">
                保存为模板名称（可选，下次自动识别）
                <input
                  type="text"
                  placeholder="如：我的中信信用卡"
                  value={templateName}
                  onChange={(e) => setTemplateName(e.target.value)}
                  className="mt-1 w-full rounded-lg border border-slate-300 bg-white px-2.5 py-1.5 text-xs"
                />
              </label>
            </div>
            <button
              type="button"
              disabled={busy}
              onClick={() => void submitCsvMapping()}
              className="mt-3 rounded-lg bg-blue-700 px-4 py-1.5 text-xs font-medium text-white hover:bg-blue-800 disabled:opacity-50"
            >
              按此映射导入
            </button>
          </div>
        )}

        {errorMsgs.length > 0 && (
          <div className="mt-4 rounded-xl border border-rose-200 bg-rose-50 p-3 text-xs text-rose-700">
            {errorMsgs.map((msg, idx) => (
              <div key={idx} className="flex items-center gap-1.5">
                <AlertCircle className="h-4 w-4 shrink-0" />
                <span>{msg}</span>
              </div>
            ))}
          </div>
        )}

        {importedSummaries.length > 0 && (
          <div className="mt-4 rounded-xl border border-emerald-200 bg-emerald-50 p-3 text-xs text-emerald-900">
            <div className="mb-1.5 flex items-center gap-1.5 font-semibold">
              <CheckCircle2 className="h-4 w-4 text-emerald-600" />
              本次导入结果
            </div>
            <ul className="space-y-1">
              {importedSummaries.map((item, i) => (
                <li key={i} className="flex justify-between">
                  <span>{item.file_name}</span>
                  <span className="tabular-nums">
                    新增 {item.inserted_count} 条 · 幂等跳过重复 {item.skipped_dup_count} 条
                  </span>
                </li>
              ))}
            </ul>
          </div>
        )}
      </div>
    </div>
  );
}
