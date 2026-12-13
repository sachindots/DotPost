import { describe, expect, it } from 'vitest';
import { canMove, nextAttemptAt, planMoveTo, planMoveToDay, readyStatus } from './moves';
import type { TargetStatus } from './types';

const IST = 'Asia/Kolkata';
const now = new Date('2026-12-13T06:00:00Z'); // Sun 11:30 IST
const at = '2026-12-15T14:00:00.000Z'; // Tue 19:30 IST

function t(status: TargetStatus, options: Record<string, unknown> = {}) {
  return { status, scheduled_at: at, options };
}

describe('next_attempt_at', () => {
  it('is now for YouTube (native scheduling) and scheduled_at elsewhere', () => {
    const s = new Date(at);
    expect(nextAttemptAt('youtube', s, now)).toEqual(now);
    for (const p of ['instagram', 'x', 'linkedin'] as const) expect(nextAttemptAt(p, s, now)).toEqual(s);
  });
});

describe('move rules', () => {
  it('keeps the time of day and changes the date', () => {
    const r = planMoveToDay(t('scheduled'), 'instagram', '2026-12-18', IST, now);
    expect(r.ok).toBe(true);
    if (r.ok) {
      expect(r.update.scheduled_at).toBe('2026-12-18T14:00:00.000Z');
      expect(r.update.next_attempt_at).toBe('2026-12-18T14:00:00.000Z');
      expect(r.update.status).toBeUndefined();
      expect(r.update.options).toBeUndefined();
    }
  });

  it.each(['scheduled', 'draft', 'held'] as const)('moves %s targets without changing status', (status) => {
    const r = planMoveToDay(t(status), 'x', '2026-12-16', IST, now);
    expect(r.ok && r.update.status).toBeFalsy();
    expect(r.ok).toBe(true);
  });

  it('sets next_attempt_at to now for a scheduled YouTube target', () => {
    const r = planMoveToDay(t('scheduled'), 'youtube', '2026-12-16', IST, now);
    expect(r.ok && r.update.next_attempt_at).toBe(now.toISOString());
    expect(r.ok && r.update.scheduled_at).toBe('2026-12-16T14:00:00.000Z');
  });

  it('reschedules a target already uploaded to YouTube', () => {
    const r = planMoveToDay(t('platform_scheduled', { privacy: 'public' }), 'youtube', '2026-12-17', IST, now);
    expect(r.ok).toBe(true);
    if (r.ok) {
      expect(r.update.status).toBe('scheduled');
      expect(r.update.next_attempt_at).toBe(now.toISOString());
      expect(r.update.options).toEqual({ privacy: 'public', reschedule: true });
      expect(r.update.scheduled_at).toBe('2026-12-17T14:00:00.000Z');
    }
  });

  it.each(['posted', 'posting', 'failed', 'cancelled'] as const)('refuses to move %s targets', (status) => {
    expect(canMove(status)).toBe(false);
    const r = planMoveToDay(t(status), 'instagram', '2026-12-16', IST, now);
    expect(r.ok).toBe(false);
  });

  it('blocks moves into the past', () => {
    const r = planMoveToDay(t('scheduled'), 'instagram', '2026-12-12', IST, now);
    expect(r).toEqual({ ok: false, reason: "You can't move a post into the past." });
    // Today, but at a time that has already passed (19:30 IST is later today, 10:00 is not).
    expect(planMoveTo(t('scheduled'), 'x', new Date('2026-12-13T04:30:00Z'), now).ok).toBe(false);
    expect(planMoveToDay(t('scheduled'), 'x', '2026-12-13', IST, now).ok).toBe(true);
  });
});

describe('readyStatus', () => {
  it('holds when the platform or the account is off', () => {
    expect(readyStatus({ youtube: true }, 'youtube', true)).toBe('scheduled');
    expect(readyStatus({ x: false }, 'x', true)).toBe('held');
    expect(readyStatus({ youtube: true }, 'youtube', false)).toBe('held');
    expect(readyStatus({}, 'linkedin', true)).toBe('held');
  });
});
