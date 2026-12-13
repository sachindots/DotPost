// Rules for moving a post target on the calendar, and for next_attempt_at.
import type { Platform, PostTarget, TargetStatus } from './types';
import { zonedParts, zonedToUtc } from './time';

const MOVABLE: TargetStatus[] = ['draft', 'scheduled', 'held', 'platform_scheduled'];

export function canMove(status: TargetStatus): boolean {
  return MOVABLE.includes(status);
}

/**
 * When the worker should next pick the target up. YouTube schedules natively,
 * so its upload happens now and YouTube publishes at scheduled_at; every other
 * platform is posted at scheduled_at.
 */
export function nextAttemptAt(platform: Platform, scheduledAt: Date, now: Date): Date {
  return platform === 'youtube' ? now : scheduledAt;
}

export interface MoveUpdate {
  scheduled_at: string;
  next_attempt_at: string;
  status?: TargetStatus;
  options?: Record<string, unknown>;
}

export type MoveResult = { ok: true; update: MoveUpdate } | { ok: false; reason: string };

type MovableTarget = Pick<PostTarget, 'status' | 'scheduled_at' | 'options'>;

/** Plan moving a target to a new instant. Pure: returns the row update or why not. */
export function planMoveTo(
  target: MovableTarget,
  platform: Platform,
  newAt: Date,
  now: Date,
): MoveResult {
  if (!canMove(target.status)) {
    const why: Partial<Record<TargetStatus, string>> = {
      posted: 'This one is already posted.',
      posting: 'This one is being posted right now.',
      failed: "This one couldn't post. Use Try again on the Problems page.",
      cancelled: 'This one is cancelled.',
    };
    return { ok: false, reason: why[target.status] ?? "This one can't be moved." };
  }
  if (Number.isNaN(newAt.getTime())) return { ok: false, reason: 'Pick a valid date and time.' };
  if (newAt.getTime() <= now.getTime()) return { ok: false, reason: "You can't move a post into the past." };

  const scheduled_at = newAt.toISOString();
  if (target.status === 'platform_scheduled') {
    // Already uploaded to YouTube: the worker must change the publish time there.
    return {
      ok: true,
      update: {
        scheduled_at,
        status: 'scheduled',
        next_attempt_at: now.toISOString(),
        options: { ...(target.options ?? {}), reschedule: true },
      },
    };
  }
  return {
    ok: true,
    update: { scheduled_at, next_attempt_at: nextAttemptAt(platform, newAt, now).toISOString() },
  };
}

/** Same time of day (in the zone), new civil date. */
export function sameTimeOnDay(scheduledAt: Date, newDay: string, tz: string): Date {
  const p = zonedParts(scheduledAt, tz);
  return zonedToUtc(newDay, p.hour, p.minute, p.second, tz);
}

/** Plan a drag to another day: keep the time of day, change the date. */
export function planMoveToDay(
  target: MovableTarget,
  platform: Platform,
  newDay: string,
  tz: string,
  now: Date,
): MoveResult {
  const newAt = sameTimeOnDay(new Date(target.scheduled_at), newDay, tz);
  return planMoveTo(target, platform, newAt, now);
}

/** Status a new or approved target should get, from the platform and account switches. */
export function readyStatus(
  platformEnabled: Partial<Record<Platform, boolean>> | null | undefined,
  platform: Platform,
  accountEnabled: boolean,
): 'scheduled' | 'held' {
  return platformEnabled?.[platform] === true && accountEnabled ? 'scheduled' : 'held';
}
