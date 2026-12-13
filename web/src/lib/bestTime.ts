// Picks the next good time to post from settings.best_times, else settings.fallback_time.
import type { BestTimes, Platform } from './types';
import { addDays, civilDow, dayKey, parseTimeOfDay, parseYmd, zonedToUtc } from './time';

export interface BestSlot {
  at: Date;
  source: 'best' | 'fallback';
  platform?: Platform;
  score?: number;
}

export interface BestTimeInput {
  platforms: Platform[]; // selected platforms; empty means "any listed platform"
  bestTimes: BestTimes | null | undefined;
  fallbackTime: string | null | undefined; // "19:30:00"
  tz: string;
  now: Date;
  leadMinutes?: number; // a slot must be at least this far ahead (default 10)
}

/** Earliest upcoming best-time slot for the selected platforms (higher score wins a tie). */
export function nextBestSlot(input: BestTimeInput): BestSlot {
  const { bestTimes, tz, now } = input;
  const earliest = now.getTime() + (input.leadMinutes ?? 10) * 60_000;
  const platforms =
    input.platforms.length > 0 ? input.platforms : (Object.keys(bestTimes ?? {}) as Platform[]);
  const today = dayKey(now, tz);

  let best: BestSlot | null = null;
  for (let i = 0; i <= 7; i++) {
    const day = addDays(today, i);
    const { year, month, day: d } = parseYmd(day);
    const dow = civilDow(year, month, d);
    for (const platform of platforms) {
      for (const slot of bestTimes?.[platform] ?? []) {
        if (!isValidSlot(slot) || slot.dow !== dow) continue;
        const at = zonedToUtc(day, slot.hour, slot.minute ?? 0, 0, tz);
        if (at.getTime() < earliest) continue;
        const score = slot.score ?? 0;
        if (
          !best ||
          at.getTime() < best.at.getTime() ||
          (at.getTime() === best.at.getTime() && score > (best.score ?? 0))
        ) {
          best = { at, source: 'best', platform, score };
        }
      }
    }
  }
  if (best) return best;

  const fb = parseTimeOfDay(input.fallbackTime) ?? { hour: 19, minute: 30 };
  let at = zonedToUtc(today, fb.hour, fb.minute, 0, tz);
  if (at.getTime() < earliest) at = zonedToUtc(addDays(today, 1), fb.hour, fb.minute, 0, tz);
  return { at, source: 'fallback' };
}

function isValidSlot(s: unknown): s is { dow: number; hour: number; minute: number; score?: number } {
  if (!s || typeof s !== 'object') return false;
  const o = s as Record<string, unknown>;
  return (
    Number.isInteger(o.dow) &&
    (o.dow as number) >= 0 &&
    (o.dow as number) <= 6 &&
    Number.isInteger(o.hour) &&
    (o.hour as number) >= 0 &&
    (o.hour as number) <= 23 &&
    Number.isInteger(o.minute ?? 0) &&
    ((o.minute ?? 0) as number) >= 0 &&
    ((o.minute ?? 0) as number) <= 59
  );
}
