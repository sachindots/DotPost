import { describe, expect, it } from 'vitest';
import { dailyViewGains, followerChange, latestPerTarget, totalsByPlatform } from './reports';

const s = (target_id: string, captured_on: string, views: number, likes = 0) => ({
  target_id, captured_on, views, likes, comments: 0, shares: 0, saves: 0,
});

describe('report math', () => {
  const stats = [s('a', '2026-12-13', 100), s('a', '2026-12-14', 150, 5), s('a', '2026-12-16', 400, 9), s('b', '2026-12-15', 50, 1)];
  const days = ['2026-12-14', '2026-12-15', '2026-12-16', '2026-12-17', '2026-12-18', '2026-12-19', '2026-12-20'];

  it('takes the latest snapshot per target in the week', () => {
    const latest = latestPerTarget(stats, '2026-12-14', '2026-12-20');
    expect(latest.get('a')?.views).toBe(400);
    const totals = totalsByPlatform(latest, (id) => (id === 'a' ? 'youtube' : 'x'));
    expect(totals.youtube).toEqual({ views: 400, likes: 9, comments: 0, shares: 0, saves: 0 });
    expect(totals.x?.views).toBe(50);
  });

  it('turns snapshots into daily gains', () => {
    expect(dailyViewGains(stats, days)).toEqual([50, 50, 250, 0, 0, 0, 0]);
  });

  it('measures follower change from the last snapshot before the week', () => {
    const fc = followerChange(
      [
        { account_id: 'x1', captured_on: '2026-12-12', followers: 90 },
        { account_id: 'x1', captured_on: '2026-12-13', followers: 100 },
        { account_id: 'x1', captured_on: '2026-12-20', followers: 130 },
        { account_id: 'y1', captured_on: '2026-12-15', followers: 10 },
        { account_id: 'y1', captured_on: '2026-12-18', followers: 8 },
      ],
      '2026-12-14',
      '2026-12-20',
    );
    expect(fc.get('x1')).toEqual({ start: 100, end: 130, change: 30 });
    expect(fc.get('y1')?.change).toBe(-2);
  });
});
