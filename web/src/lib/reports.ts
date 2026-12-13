// Pure math for the weekly report.
import type { AccountStat, Platform, PostStat } from './types';

export interface Totals {
  views: number;
  likes: number;
  comments: number;
  shares: number;
  saves: number;
}

export function emptyTotals(): Totals {
  return { views: 0, likes: 0, comments: 0, shares: 0, saves: 0 };
}

type StatLike = Pick<PostStat, 'target_id' | 'captured_on' | 'views' | 'likes' | 'comments' | 'shares' | 'saves'>;

/** Latest snapshot per target with captured_on in [fromDay, toDay] (inclusive). */
export function latestPerTarget<T extends StatLike>(stats: T[], fromDay: string, toDay: string): Map<string, T> {
  const out = new Map<string, T>();
  for (const s of stats) {
    if (s.captured_on < fromDay || s.captured_on > toDay) continue;
    const cur = out.get(s.target_id);
    if (!cur || s.captured_on > cur.captured_on) out.set(s.target_id, s);
  }
  return out;
}

export function addStat(t: Totals, s: StatLike): void {
  t.views += s.views ?? 0;
  t.likes += s.likes ?? 0;
  t.comments += s.comments ?? 0;
  t.shares += s.shares ?? 0;
  t.saves += s.saves ?? 0;
}

export function totalsByPlatform<T extends StatLike>(
  latest: Map<string, T>,
  platformOf: (targetId: string) => Platform | undefined,
): Partial<Record<Platform, Totals>> {
  const out: Partial<Record<Platform, Totals>> = {};
  for (const s of latest.values()) {
    const p = platformOf(s.target_id);
    if (!p) continue;
    addStat((out[p] ??= emptyTotals()), s);
  }
  return out;
}

/**
 * Views gained per day: each snapshot minus the same target's previous snapshot
 * (which may be from before the week). A target's first snapshot counts in full.
 */
export function dailyViewGains(stats: StatLike[], days: string[]): number[] {
  const byTarget = new Map<string, StatLike[]>();
  for (const s of stats) {
    const list = byTarget.get(s.target_id) ?? [];
    list.push(s);
    byTarget.set(s.target_id, list);
  }
  const index = new Map(days.map((d, i) => [d, i]));
  const out = days.map(() => 0);
  for (const list of byTarget.values()) {
    list.sort((a, b) => (a.captured_on < b.captured_on ? -1 : a.captured_on > b.captured_on ? 1 : 0));
    let prev: number | null = null;
    for (const s of list) {
      const v = s.views ?? 0;
      const i = index.get(s.captured_on);
      if (i !== undefined) out[i] += Math.max(0, prev === null ? v : v - prev);
      prev = v;
    }
  }
  return out;
}

/**
 * Followers gained per account in [fromDay, toDay]: last snapshot in the week minus
 * the latest one before it (or the first one in the week when there is none before).
 */
export function followerChange(
  stats: Pick<AccountStat, 'account_id' | 'captured_on' | 'followers'>[],
  fromDay: string,
  toDay: string,
): Map<string, { start: number; end: number; change: number }> {
  const byAccount = new Map<string, typeof stats>();
  for (const s of stats) {
    if (s.followers === null || s.followers === undefined || s.captured_on > toDay) continue;
    const list = byAccount.get(s.account_id) ?? [];
    list.push(s);
    byAccount.set(s.account_id, list);
  }
  const out = new Map<string, { start: number; end: number; change: number }>();
  for (const [id, list] of byAccount) {
    list.sort((a, b) => (a.captured_on < b.captured_on ? -1 : 1));
    const before = list.filter((s) => s.captured_on < fromDay);
    const within = list.filter((s) => s.captured_on >= fromDay);
    if (within.length === 0) continue;
    const base = before.length ? before[before.length - 1] : within[0];
    const end = within[within.length - 1];
    const start = Number(base.followers);
    const e = Number(end.followers);
    out.set(id, { start, end: e, change: e - start });
  }
  return out;
}
