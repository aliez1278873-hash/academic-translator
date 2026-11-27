import { useEffect, useState } from 'react';

export type Appearance = 'research' | 'library';
const STORAGE_KEY = 'academic-translator-appearance';

export function useAppearance() {
  const [appearance, setAppearance] = useState<Appearance>(() => {
    try { return localStorage.getItem(STORAGE_KEY) === 'library' ? 'library' : 'research'; }
    catch { return 'research'; }
  });
  useEffect(() => {
    document.documentElement.dataset.appearance = appearance;
    try { localStorage.setItem(STORAGE_KEY, appearance); } catch { /* Session preference still works. */ }
  }, [appearance]);
  return [appearance, setAppearance] as const;
}

