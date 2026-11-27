/**
 * 浮窗容器：渲染所有翻译浮窗。
 */

import { useAppStore } from '../../stores/useAppStore';
import { TranslationPopup } from './TranslationPopup';

export function TranslationPopupHost() {
  const popups = useAppStore((state) => state.popups);

  if (popups.length === 0) return null;

  return (
    <>
      {popups.map((popup) => (
        <TranslationPopup key={popup.id} popup={popup} />
      ))}
    </>
  );
}
