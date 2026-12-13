import { describe, expect, it } from 'vitest';
import { nextBestSlot } from './bestTime';

const IST = 'Asia/Kolkata';
// Sunday 13 Dec 2026, 11:30 IST
const now = new Date('2026-12-13T06:00:00Z');

describe('best time', () => {
  it('falls back to fallback_time later today', () => {
    const s = nextBestSlot({ platforms: ['youtube'], bestTimes: {}, fallbackTime: '19:30:00', tz: IST, now });
    expect(s.source).toBe('fallback');
    expect(s.at.toISOString()).toBe('2026-12-13T14:00:00.000Z'); // 19:30 IST
  });

  it('falls back to tomorrow when the time has passed', () => {
    const late = new Date('2026-12-13T15:00:00Z'); // 20:30 IST
    const s = nextBestSlot({ platforms: ['x'], bestTimes: null, fallbackTime: '19:30:00', tz: IST, now: late });
    expect(s.at.toISOString()).toBe('2026-12-14T14:00:00.000Z');
  });

  it('uses 19:30 when fallback_time is missing or broken', () => {
    const s = nextBestSlot({ platforms: [], bestTimes: {}, fallbackTime: 'soon', tz: IST, now });
    expect(s.at.toISOString()).toBe('2026-12-13T14:00:00.000Z');
  });

  it('picks the earliest upcoming slot for the selected platforms', () => {
    const bestTimes = {
      youtube: [
        { dow: 2, hour: 18, minute: 0, score: 1.5 }, // Wed
        { dow: 0, hour: 19, minute: 30, score: 1.2 }, // Mon
      ],
      instagram: [{ dow: 6, hour: 12, minute: 0, score: 2 }], // Sun 12:00, in 30 min
    };
    const yt = nextBestSlot({ platforms: ['youtube'], bestTimes, fallbackTime: '19:30', tz: IST, now });
    expect(yt.source).toBe('best');
    expect(yt.at.toISOString()).toBe('2026-12-14T14:00:00.000Z'); // Mon 19:30 IST
    const both = nextBestSlot({ platforms: ['youtube', 'instagram'], bestTimes, fallbackTime: '19:30', tz: IST, now });
    expect(both.platform).toBe('instagram');
    expect(both.at.toISOString()).toBe('2026-12-13T06:30:00.000Z');
  });

  it('skips a slot that is too close and wraps to next week', () => {
    const bestTimes = { x: [{ dow: 6, hour: 11, minute: 35 }] }; // Sun 11:35, 5 min away
    const s = nextBestSlot({ platforms: ['x'], bestTimes, fallbackTime: '19:30', tz: IST, now });
    expect(s.at.toISOString()).toBe('2026-12-20T06:05:00.000Z');
  });

  it('breaks a tie by score', () => {
    const bestTimes = {
      x: [{ dow: 0, hour: 9, minute: 0, score: 1 }],
      linkedin: [{ dow: 0, hour: 9, minute: 0, score: 3 }],
    };
    const s = nextBestSlot({ platforms: ['x', 'linkedin'], bestTimes, fallbackTime: '19:30', tz: IST, now });
    expect(s.platform).toBe('linkedin');
  });
});
