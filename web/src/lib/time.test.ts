import { describe, expect, it } from 'vitest';
import {
  addDays,
  dayKey,
  fromLocalInput,
  toLocalInput,
  weekRange,
  weekStartDay,
  zonedParts,
  zonedToUtc,
} from './time';

const IST = 'Asia/Kolkata';

describe('week boundaries in Asia/Kolkata', () => {
  it('Sunday evening UTC is already Monday in India', () => {
    // 2026-12-13 is a Sunday. 20:00 UTC = Mon 14 Dec 01:30 IST.
    const d = new Date('2026-12-13T20:00:00Z');
    expect(dayKey(d, IST)).toBe('2026-12-14');
    expect(weekStartDay(d, IST)).toBe('2026-12-14');
  });

  it('Sunday 23:59 IST still belongs to the week that started Monday', () => {
    const d = new Date('2026-12-13T18:29:00Z'); // Sun 23:59 IST
    expect(weekStartDay(d, IST)).toBe('2026-12-07');
  });

  it('week range runs Monday 00:00 IST to next Monday 00:00 IST', () => {
    const w = weekRange('2026-12-14', IST);
    expect(w.days).toEqual([
      '2026-12-14', '2026-12-15', '2026-12-16', '2026-12-17', '2026-12-18', '2026-12-19', '2026-12-20',
    ]);
    expect(w.start.toISOString()).toBe('2026-12-13T18:30:00.000Z');
    expect(w.end.toISOString()).toBe('2026-12-20T18:30:00.000Z');
  });

  it('crosses month and year ends', () => {
    expect(weekStartDay(new Date('2027-01-01T06:00:00Z'), IST)).toBe('2026-12-28');
    expect(addDays('2026-12-28', 7)).toBe('2027-01-04');
  });

  it('reports Monday as dow 0', () => {
    expect(zonedParts(new Date('2026-12-14T04:00:00Z'), IST).dow).toBe(0);
    expect(zonedParts(new Date('2026-12-13T04:00:00Z'), IST).dow).toBe(6);
  });
});

describe('zone conversions', () => {
  it('round-trips datetime-local values in the zone', () => {
    const d = fromLocalInput('2026-12-14T19:30', IST)!;
    expect(d.toISOString()).toBe('2026-12-14T14:00:00.000Z');
    expect(toLocalInput(d, IST)).toBe('2026-12-14T19:30');
  });

  it('handles a zone with daylight saving', () => {
    // London switches to BST on 2027-03-28.
    expect(zonedToUtc('2027-03-27', 12, 0, 0, 'Europe/London').toISOString()).toBe('2027-03-27T12:00:00.000Z');
    expect(zonedToUtc('2027-03-29', 12, 0, 0, 'Europe/London').toISOString()).toBe('2027-03-29T11:00:00.000Z');
  });

  it('rejects bad input', () => {
    expect(fromLocalInput('nope', IST)).toBeNull();
  });
});
