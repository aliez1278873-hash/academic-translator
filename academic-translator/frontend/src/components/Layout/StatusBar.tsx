import { Check, Circle, Database } from 'lucide-react';
import { useAppStore } from '../../stores/useAppStore';
import { isDesktop } from '../../services/desktopService';

export function StatusBar({ onOpenSettings }: { onOpenSettings: () => void }) {
  const local = useAppStore((s) => s.settings.translationEngine === 'local');
  const online = useAppStore((s) => s.serverOnline);
  const status = useAppStore((s) => s.serverStatus);
  const keyStatus = useAppStore((s) => s.apiKeyStatus);
  const cacheEntries = useAppStore((s) => s.localCacheEntries);
  const configured = keyStatus?.configured ?? status?.api_key_configured ?? false;
  const ready = online && (local ? status?.local_available : configured);
  return (
    <footer className="status-bar flex shrink-0 items-center gap-5 border-t border-line bg-surface text-ink-muted" aria-label="应用状态">
      <span className="flex items-center gap-1.5" title={online ? '本地翻译服务已连接' : '本地服务未连接，请重新启动应用'}><Circle size={6} fill="currentColor" className={online ? 'text-success' : 'text-warning'} />{online ? '本地服务就绪' : '本地服务未连接'}</span>
      <button type="button" className={`status-key flex items-center gap-1.5 ${ready ? '' : 'text-accent'}`} onClick={onOpenSettings}>{ready ? <><Check size={12} />{local ? '本地翻译就绪' : 'API 翻译就绪'}</> : local ? '查看本地模型' : '配置翻译密钥 →'}</button>
      <span className="status-model">{local ? status?.local_model || '本地模型' : status?.model || 'DeepSeek'}</span>
      <span className="status-cache ml-auto flex items-center gap-1.5" title="重复片段优先使用缓存，减少等待和用量"><Database size={12} />{cacheEntries} 条本地缓存</span>
      <span className="status-platform">{isDesktop ? '桌面版' : '网页版'}</span>
    </footer>
  );
}

