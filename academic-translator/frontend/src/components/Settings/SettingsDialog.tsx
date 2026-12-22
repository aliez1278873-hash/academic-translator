/**
 * 设置面板（模态对话框）。
 *
 * 安全要点：
 * - API Key 输入框为密码类型，不回显明文；
 * - Key 只提交给本地后端保存，**前端不持久化、不写入 bundle**；
 * - 状态区只显示掩码与来源（设置页提交 / .env 环境变量）。
 */

import { useEffect, useRef, useState } from 'react';
import {
  AlertTriangle,
  CheckCircle2,
  Eye,
  EyeOff,
  KeyRound,
  Loader2,
  Trash2,
  X,
} from 'lucide-react';

import { useAppStore } from '../../stores/useAppStore';
import { cx } from '../../utils';
import type { ThemeMode } from '../../types';

interface SettingsDialogProps {
  open: boolean;
  onClose: () => void;
}

type TestState =
  | { status: 'idle' }
  | { status: 'testing' }
  | { status: 'ok'; message: string }
  | { status: 'error'; message: string };

export function SettingsDialog({ open, onClose }: SettingsDialogProps) {
  const apiKeyStatus = useAppStore((state) => state.apiKeyStatus);
  const serverStatus = useAppStore((state) => state.serverStatus);
  const serverOnline = useAppStore((state) => state.serverOnline);
  const settings = useAppStore((state) => state.settings);
  const updateSettings = useAppStore((state) => state.updateSettings);
  const resetAllSettings = useAppStore((state) => state.resetAllSettings);
  const saveApiKeyValue = useAppStore((state) => state.saveApiKeyValue);
  const testApiKey = useAppStore((state) => state.testApiKey);
  const toggleApiKeyPersist = useAppStore((state) => state.toggleApiKeyPersist);
  const removeApiKey = useAppStore((state) => state.removeApiKey);
  const refreshApiKeyStatus = useAppStore((state) => state.refreshApiKeyStatus);
  const clearCaches = useAppStore((state) => state.clearCaches);
  const localCacheEntries = useAppStore((state) => state.localCacheEntries);
  const refreshCacheStats = useAppStore((state) => state.refreshCacheStats);
  const pushToast = useAppStore((state) => state.pushToast);

  const [keyInput, setKeyInput] = useState('');
  const [showKey, setShowKey] = useState(false);
  const [saving, setSaving] = useState(false);
  const [testing, setTesting] = useState(false);
  const [testState, setTestState] = useState<TestState>({ status: 'idle' });
  const [confirmRemove, setConfirmRemove] = useState(false);
  /** 是否记住密钥（默认开启：重启后自动读取，无需重新填写） */
  const [remember, setRemember] = useState(true);
  const dialogRef = useRef<HTMLDivElement | null>(null);
  const onCloseRef = useRef(onClose);
  onCloseRef.current = onClose;

  useEffect(() => {
    if (open) setRemember(apiKeyStatus?.configured ? !!apiKeyStatus.persisted : true);
  }, [open, apiKeyStatus?.configured, apiKeyStatus?.persisted]);

  // 打开时刷新 Key 状态与缓存统计
  useEffect(() => {
    if (!open) return;
    void refreshApiKeyStatus();
    void refreshCacheStats();
    setKeyInput('');
    setShowKey(false);
    setTestState({ status: 'idle' });
    setConfirmRemove(false);
  }, [open, refreshApiKeyStatus, refreshCacheStats]);

  // Keep keyboard navigation inside the modal and return focus to its trigger.
  useEffect(() => {
    if (!open) return;
    const previousFocus = document.activeElement instanceof HTMLElement ? document.activeElement : null;
    const dialog = dialogRef.current;
    const getFocusable = () => Array.from(dialog?.querySelectorAll<HTMLElement>(
      'button:not(:disabled), input:not(:disabled), select:not(:disabled), textarea:not(:disabled), a[href], summary, [tabindex="0"]',
    ) ?? []).filter((element) => element.getClientRects().length > 0);
    const initialFocus = window.requestAnimationFrame(() => dialog?.focus({ preventScroll: true }));
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === 'Escape') {
        event.preventDefault();
        event.stopPropagation();
        onCloseRef.current();
        return;
      }
      if (event.key !== 'Tab') return;
      const focusable = getFocusable();
      const first = focusable[0];
      const last = focusable.at(-1);
      const active = document.activeElement;
      if (!first || !last) {
        event.preventDefault();
        dialog?.focus();
      } else if (event.shiftKey && (active === first || active === dialog || !dialog?.contains(active))) {
        event.preventDefault();
        last.focus();
      } else if (!event.shiftKey && (active === last || !dialog?.contains(active))) {
        event.preventDefault();
        first.focus();
      }
    };
    const onFocusIn = (event: FocusEvent) => {
      if (event.target instanceof Node && !dialog?.contains(event.target)) dialog?.focus();
    };
    document.addEventListener('keydown', onKeyDown, true);
    document.addEventListener('focusin', onFocusIn);
    return () => {
      window.cancelAnimationFrame(initialFocus);
      document.removeEventListener('keydown', onKeyDown, true);
      document.removeEventListener('focusin', onFocusIn);
      if (previousFocus?.isConnected) previousFocus.focus({ preventScroll: true });
    };
  }, [open]);

  if (!open) return null;

  const handleTest = async () => {
    setTesting(true);
    setTestState({ status: 'testing' });
    const result = await testApiKey(keyInput.trim() || null);
    setTesting(false);
    setTestState(
      result.ok
        ? { status: 'ok', message: result.message }
        : { status: 'error', message: result.message },
    );
  };

  const handleSave = async () => {
    const key = keyInput.trim();
    if (!key) {
      setTestState({ status: 'error', message: '请先输入 API Key。' });
      return;
    }
    setSaving(true);
    const result = await saveApiKeyValue(key, remember);
    setSaving(false);
    if (result.ok) {
      setKeyInput('');
      if (result.status.delete_pending || (remember && !result.status.persisted)) {
        setTestState({ status: 'idle' });
      } else {
        setTestState({
          status: 'ok',
          message: remember ? '已加密保存，下次启动会自动读取。' : '已保存（仅本次运行）。',
        });
      }
    } else {
      setTestState({
        status: 'error',
        message: result.error?.message ?? '保存失败。',
      });
    }
  };

  const handleToggleRemember = async (next: boolean) => {
    setRemember(next);
    // 已有 Key 时立即生效，不必重新输入
    if (apiKeyStatus?.configured && apiKeyStatus.source !== 'env') {
      setSaving(true);
      setTestState({ status: 'idle' });
      const result = await toggleApiKeyPersist(next);
      setSaving(false);
      if (result.ok) {
        setRemember(result.status.persisted);
      } else {
        setRemember(apiKeyStatus.persisted);
        setTestState({
          status: 'error',
          message: result.error?.message ?? '切换失败。',
        });
      }
    }
  };

  const handleRemove = async () => {
    setSaving(true);
    setTestState({ status: 'idle' });
    await removeApiKey();
    setConfirmRemove(false);
    setSaving(false);
  };

  const handleRetryDelete = async () => {
    if (apiKeyStatus?.source === 'runtime') {
      await handleToggleRemember(false);
    } else {
      await handleRemove();
    }
  };

  return (
    <div
      className="fixed inset-0 z-[60] flex items-center justify-center bg-black/35 p-4 backdrop-blur-sm"
      onMouseDown={(event) => {
        if (event.target === event.currentTarget) onClose();
      }}
    >
      <div ref={dialogRef} role="dialog" aria-modal="true" aria-labelledby="settings-title" aria-describedby="settings-description" tabIndex={-1} className="flex max-h-[88dvh] w-full max-w-2xl flex-col overflow-hidden rounded-2xl border border-line bg-surface shadow-2xl outline-none">
        {/* 标题栏 */}
        <div className="flex shrink-0 items-center justify-between border-b border-line px-6 py-5">
          <div>
            <h2 id="settings-title" className="text-lg font-semibold tracking-tight text-ink">设置</h2>
            <p id="settings-description" className="mt-1 text-xs text-ink-muted">调整翻译与阅读体验，偏好会自动保存。</p>
          </div>
          <button type="button" className="btn-icon" onClick={onClose} aria-label="关闭设置">
            <X className="size-4" />
          </button>
        </div>

        <div className="min-h-0 space-y-6 overflow-y-auto px-6 py-5">
          <fieldset>
            <legend className="mb-3 text-sm font-semibold text-ink">翻译方式</legend>
            <div className="grid gap-2 sm:grid-cols-2">
              {([
                ['local', '免费本地模型', '英文译中文，在本机离线运行。'],
                ['api', 'DeepSeek API', '使用你的密钥，网络故障时自动转为本地翻译。'],
              ] as const).map(([engine, label, hint]) => (
                <label key={engine} className={cx(
                  'flex cursor-pointer items-start gap-2 rounded-lg border px-3 py-3',
                  settings.translationEngine === engine ? 'border-accent bg-accent/5' : 'border-line',
                )}>
                  <input type="radio" name="translation-engine" className="mt-1 accent-[var(--color-accent)]"
                    checked={settings.translationEngine === engine} onChange={() => updateSettings({ translationEngine: engine })} />
                  <span><span className="block text-sm font-medium text-ink">{label}</span>
                    <span className="mt-1 block text-xs leading-relaxed text-ink-muted">{hint}</span></span>
                </label>
              ))}
            </div>
            {serverStatus?.local_available === false && <p role="status" className="mt-2 text-xs text-warning">本地模型未就绪，请安装含模型的桌面版。</p>}
          </fieldset>

          {settings.translationEngine === 'api' && <section className="border-t border-line pt-5">
            <h3 className="mb-2 flex items-center gap-2 text-sm font-semibold text-ink">
              <KeyRound className="size-4 text-accent" />
              DeepSeek API Key
            </h3>
            <p className="mb-4 text-xs leading-relaxed text-ink-muted">
              API 翻译会将选段及启用的上下文发送到 DeepSeek。
            </p>

            {/* 当前状态 */}
            <div
              className={cx(
                'mb-4 flex flex-wrap items-center gap-x-3 gap-y-1.5 rounded-lg border px-3 py-3 text-xs',
                apiKeyStatus?.configured
                  ? 'border-success/40 bg-success/5'
                  : 'border-warning/40 bg-warning/5',
              )}
            >
              {apiKeyStatus?.configured ? (
                <>
                  <CheckCircle2 className="size-4 text-success" />
                  <span className="text-ink">已配置</span>
                  <code className="rounded bg-surface-2 px-1.5 py-0.5 font-mono text-ink-muted">
                    {apiKeyStatus.masked}
                  </code>
                  <span className="text-ink-muted">
                    {apiKeyStatus.source === 'env'
                      ? '由本机环境配置管理'
                      : apiKeyStatus.source === 'saved'
                        ? '已加密保存，重启后自动读取'
                        : apiKeyStatus.delete_pending ? '当前密钥已载入本次会话' : '仅本次运行，重启后需重新填写'}
                  </span>
                  {apiKeyStatus.saved_at ? (
                    <span className="text-ink-faint">
                      保存于 {new Date(apiKeyStatus.saved_at * 1000).toLocaleString()}
                    </span>
                  ) : null}
                </>
              ) : (
                <>
                  <AlertTriangle className="size-4 text-warning" />
                  <span className="text-ink">请填写 API Key，或选择免费本地模型。</span>
                </>
              )}
            </div>

            {apiKeyStatus?.delete_pending && (
              <div className="mb-3 rounded border border-danger/40 bg-danger/5 px-3 py-2 text-xs text-danger">
                <p role="alert">
                  旧密钥文件未能从磁盘删除，重启后可能重新载入。请检查文件权限后重试。
                </p>
                <button type="button" className="btn-secondary mt-2" disabled={saving || !serverOnline} onClick={() => void handleRetryDelete()}>
                  重试删除旧密钥文件
                </button>
              </div>
            )}

            {/* 加密持久化不可用时的明确提示 */}
            {apiKeyStatus && !apiKeyStatus.persist_available && (
              <p className="mb-3 rounded border border-warning/40 bg-warning/5 px-3 py-2 text-xs text-warning">
                加密保存当前不可用：{apiKeyStatus.persist_error || '未知原因'}
                <br />
                {apiKeyStatus.configured && !apiKeyStatus.delete_pending && '本次仍可使用，关闭软件后需要重新填写。'}
              </p>
            )}

            {!serverOnline && (
              <p className="mb-3 rounded border border-danger/40 bg-danger/5 px-3 py-2 text-xs text-danger">
                无法连接本地翻译服务。请稍候重试；若持续出现，请重新启动软件。
              </p>
            )}

            {/* 记住密钥 */}
            <label className="mb-3 flex cursor-pointer items-start gap-2.5">
              <input
                type="checkbox"
                className="mt-0.5 size-4 shrink-0 accent-[var(--color-accent)]"
                checked={remember}
                disabled={saving || apiKeyStatus?.source === 'env'}
                onChange={(event) => void handleToggleRemember(event.target.checked)}
              />
              <span className="min-w-0">
                <span className="block text-sm text-ink">
                  在这台电脑上记住密钥
                </span>
                <span className="mt-1 block text-xs leading-relaxed text-ink-muted">
                  加密保存在本机，下次打开软件时自动读取。
                </span>
              </span>
            </label>

            {apiKeyStatus?.source === 'env' && (
              <p className="mb-3 text-[11px] text-ink-faint">
                当前密钥由本机环境配置管理。如需在这里修改，请先移除环境配置中的密钥。
              </p>
            )}

            {/* 输入 */}
            <div className="flex flex-wrap gap-2">
              <div className="relative min-w-[240px] flex-1">
                <input
                  type={showKey ? 'text' : 'password'}
                  className="input w-full pr-9 font-mono text-sm"
                  placeholder="粘贴 DeepSeek API Key（sk-…）"
                  aria-label="DeepSeek API Key"
                  value={keyInput}
                  onChange={(event) => setKeyInput(event.target.value)}
                  autoComplete="off"
                  spellCheck={false}
                />
                <button
                  type="button"
                  className="absolute right-1.5 top-1/2 -translate-y-1/2 rounded p-1 text-ink-faint hover:text-ink"
                  onClick={() => setShowKey((value) => !value)}
                  title={showKey ? '隐藏' : '显示'}
                  aria-label={showKey ? '隐藏 API Key' : '显示 API Key'}
                >
                  {showKey ? <EyeOff className="size-4" /> : <Eye className="size-4" />}
                </button>
              </div>

              <button
                type="button"
                className="btn-secondary"
                onClick={() => void handleTest()}
                disabled={!serverOnline || testing || saving || (!keyInput.trim() && !apiKeyStatus?.configured)}
              >
                {testing ? <Loader2 className="size-4 animate-spin" /> : null}
                测试连接
              </button>

              <button
                type="button"
                className="btn-primary"
                onClick={() => void handleSave()}
                disabled={!serverOnline || saving || testing || !keyInput.trim()}
              >
                {saving ? <Loader2 className="size-4 animate-spin" /> : null}
                保存密钥
              </button>

              {apiKeyStatus?.configured && apiKeyStatus.source !== 'env' && (
                <>
                  {confirmRemove ? (
                    <span className="flex items-center gap-1">
                      <button
                        type="button"
                        className="btn-danger"
                        disabled={saving || !serverOnline}
                        onClick={() => void handleRemove()}
                      >
                        确认清除
                      </button>
                      <button
                        type="button"
                        className="btn-secondary"
                        onClick={() => setConfirmRemove(false)}
                      >
                        取消
                      </button>
                    </span>
                  ) : (
                    <button
                      type="button"
                      className="btn-secondary"
                      disabled={saving || !serverOnline}
                      onClick={() => setConfirmRemove(true)}
                    >
                      <Trash2 className="size-4" />
                      清除
                    </button>
                  )}
                </>
              )}
            </div>

            {testState.status === 'ok' && (
              <p role="status" className="mt-3 flex items-center gap-1.5 text-xs text-success">
                <CheckCircle2 className="size-3.5" />
                {testState.message}
              </p>
            )}
            {testState.status === 'error' && (
              <p role="alert" className="mt-3 flex items-center gap-1.5 text-xs text-danger">
                <AlertTriangle className="size-3.5" />
                {testState.message}
              </p>
            )}

            <details className="mt-4 text-xs leading-relaxed text-ink-muted">
              <summary className="w-fit cursor-pointer rounded py-1 hover:text-ink">密钥与隐私</summary>
              <p className="mt-2">密钥不会写入前端或日志。加密保存可防止密钥以明文留在磁盘上；能访问你的用户目录的人仍可能读取它，请妥善保护电脑账号。</p>
              <p className="mt-2">PDF 在本机解析。翻译时，只发送选中的片段和设置中允许的少量上下文。</p>
            </details>
          </section>}

          {/* ---------------- 翻译行为 ---------------- */}
          <section className="border-t border-line pt-5">
            <h3 className="mb-4 text-sm font-semibold text-ink">翻译偏好</h3>
            <div className="space-y-4">
              <ToggleRow
                label="选中文本后自动翻译"
                hint="拖选后立即开始翻译。使用 API 时会消耗相应额度。"
                checked={settings.autoTranslateOnSelect}
                onChange={(value) => updateSettings({ autoTranslateOnSelect: value })}
              />
              <ToggleRow
                label="保护公式、代码与引用编号"
                hint="保留原文中的公式、代码和编号，建议开启。"
                checked={settings.protectFormulas}
                onChange={(value) => updateSettings({ protectFormulas: value })}
              />
              {settings.translationEngine === 'api' && <>
              <ToggleRow
                label="发送上下文辅助理解"
                hint="附带选段附近的少量文本，帮助理解专业术语。"
                checked={settings.sendContext}
                onChange={(value) => updateSettings({ sendContext: value })}
              />
              <ToggleRow
                label="边生成边显示译文"
                hint="更快看到开始的译文，无需等待整段完成。"
                checked={settings.useStreaming}
                onChange={(value) => updateSettings({ useStreaming: value })}
              />
              </>}
              <ToggleRow
                label="启用本地翻译缓存"
                hint="重复翻译直接读取已有结果，节省时间与额度。"
                checked={settings.enableCache}
                onChange={(value) => updateSettings({ enableCache: value })}
              />

              <details className="rounded-lg border border-line bg-surface-2/50 px-4 py-3">
                <summary className="cursor-pointer rounded text-xs font-medium text-ink-muted hover:text-ink">高级选项与字号</summary>
                <div className="mt-4 grid grid-cols-1 gap-x-5 gap-y-4 sm:grid-cols-2">
                <SliderRow
                  label={`上下文长度：${settings.contextChars} 字符`}
                  min={0}
                  max={2000}
                  step={100}
                  value={settings.contextChars}
                  onChange={(value) => updateSettings({ contextChars: value })}
                  disabled={settings.translationEngine === 'local' || !settings.sendContext}
                />
                <SliderRow
                  label={`API 等待时间：${Math.round(settings.requestTimeoutMs / 1000)} 秒`}
                  min={15}
                  max={300}
                  step={5}
                  value={Math.round(settings.requestTimeoutMs / 1000)}
                  onChange={(value) => updateSettings({ requestTimeoutMs: value * 1000 })}
                />
                <SliderRow
                  label={`失败重试次数：${settings.maxRetries}`}
                  min={0}
                  max={4}
                  step={1}
                  value={settings.maxRetries}
                  onChange={(value) => updateSettings({ maxRetries: value })}
                />
                <SliderRow
                  label={`浮窗字号：${settings.popupFontSize}px`}
                  min={11}
                  max={30}
                  step={1}
                  value={settings.popupFontSize}
                  onChange={(value) => updateSettings({ popupFontSize: value })}
                />
                <SliderRow
                  label={`历史记录上限：${settings.maxHistoryEntries} 条`}
                  min={50}
                  max={2000}
                  step={50}
                  value={settings.maxHistoryEntries}
                  onChange={(value) => updateSettings({ maxHistoryEntries: value })}
                />
                </div>
              </details>
            </div>
          </section>

          {/* ---------------- 外观 ---------------- */}
          <section className="border-t border-line pt-5">
            <h3 className="mb-4 text-sm font-semibold text-ink">外观</h3>
            <div className="flex items-center gap-2">
              <span className="text-xs text-ink-muted">主题</span>
              <div className="flex flex-wrap gap-1 rounded-lg border border-line bg-surface-2 p-1" role="group" aria-label="主题">
                {(
                  [
                    ['light', '浅色'],
                    ['dark', '深色'],
                    ['system', '跟随系统'],
                  ] as Array<[ThemeMode, string]>
                ).map(([value, label]) => (
                  <button
                    key={value}
                    type="button"
                    className={cx(
                      'rounded-md px-3 py-2 text-xs transition-colors',
                      settings.theme === value
                        ? 'bg-accent text-white'
                        : 'bg-surface-2 text-ink-muted hover:text-ink',
                    )}
                    onClick={() => updateSettings({ theme: value })}
                    aria-pressed={settings.theme === value}
                  >
                    {label}
                  </button>
                ))}
              </div>
            </div>
          </section>

          {/* ---------------- 缓存与数据 ---------------- */}
          <section className="border-t border-line pt-5">
            <h3 className="mb-4 text-sm font-semibold text-ink">缓存与数据</h3>
            <div className="flex flex-wrap items-center gap-x-4 gap-y-2 text-xs text-ink-muted">
              <span>
                本地缓存：<strong className="text-ink">{localCacheEntries}</strong> 条
              </span>
              <span>
                会话缓存：<strong className="text-ink">{serverStatus?.cache.entries ?? 0}</strong> 条
              </span>
              <button
                type="button"
                className="btn-secondary ml-auto"
                onClick={() => void clearCaches()}
              >
                <Trash2 className="size-3.5" />
                清除翻译缓存
              </button>
              <button
                type="button"
                className="btn-secondary"
                onClick={() => {
                  resetAllSettings();
                  pushToast('info', '已恢复默认设置。');
                }}
              >
                恢复默认设置
              </button>
            </div>
            <p className="mt-3 text-xs leading-relaxed text-ink-muted">
              历史记录保存在本机。清除缓存会保留翻译历史。
            </p>
          </section>
        </div>
        <div className="flex shrink-0 items-center justify-between gap-3 border-t border-line bg-surface-2/50 px-6 py-4">
          <p className="text-xs text-ink-muted">阅读与翻译偏好自动保存</p>
          <button type="button" className="btn-primary px-6" onClick={onClose}>完成</button>
        </div>
      </div>
    </div>
  );
}

/* ------------------------------------------------------------------ */
/* 复用小组件                                                          */
/* ------------------------------------------------------------------ */

function ToggleRow({
  label,
  hint,
  checked,
  onChange,
}: {
  label: string;
  hint: string;
  checked: boolean;
  onChange: (value: boolean) => void;
}) {
  return (
    <label className="flex cursor-pointer items-start gap-3 rounded-lg">
      <input
        type="checkbox"
        className="mt-0.5 size-4 shrink-0 accent-[var(--color-accent)]"
        checked={checked}
        onChange={(event) => onChange(event.target.checked)}
      />
      <span className="min-w-0">
        <span className="block text-sm text-ink">{label}</span>
        <span className="mt-1 block text-xs leading-relaxed text-ink-muted">{hint}</span>
      </span>
    </label>
  );
}

function SliderRow({
  label,
  min,
  max,
  step,
  value,
  onChange,
  disabled,
}: {
  label: string;
  min: number;
  max: number;
  step: number;
  value: number;
  onChange: (value: number) => void;
  disabled?: boolean;
}) {
  return (
    <label className={cx('block', disabled && 'opacity-50')}>
      <span className="mb-2 block text-xs text-ink-muted">{label}</span>
      <input
        type="range"
        className="w-full accent-[var(--color-accent)]"
        min={min}
        max={max}
        step={step}
        value={value}
        disabled={disabled}
        onChange={(event) => onChange(Number(event.target.value))}
      />
    </label>
  );
}
