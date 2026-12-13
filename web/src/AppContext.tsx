import { createContext, useContext } from 'react';
import type { Account, Settings } from './lib/types';

export interface AppData {
  settings: Settings;
  accounts: Account[];
  tz: string;
  email: string;
  reload: () => Promise<void>;
}

export const AppContext = createContext<AppData | null>(null);

export function useApp(): AppData {
  const v = useContext(AppContext);
  if (!v) throw new Error('useApp outside AppContext');
  return v;
}
