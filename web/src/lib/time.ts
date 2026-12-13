// Time zone and week math with Intl and plain Date (no date library).
// A "day" is a civil date string "YYYY-MM-DD" in the owner's time zone.

export const DEFAULT_TZ = 'Asia/Kolkata';

export interface ZonedParts {
  year: number;
  month: number; // 1-12
  day: number;
  hour: number;
  minute: number;
  second: number;
  dow: number; // 0 = Monday ... 6 = Sunday
}

const fmtCache = new Map<string, Intl.DateTimeFormat>();
function partsFormatter(tz: string): Intl.DateTimeFormat {
  let f = fmtCache.get(tz);
  if (!f) {
    f = new Intl.DateTimeFormat('en-US', {
      timeZone: tz,
      year: 'numeric',
      month: '2-digit',
      day: '2-digit',
      hour: '2-digit',
      minute: '2-digit',
      second: '2-digit',
      hourCycle: 'h23',
    });
    fmtCache.set(tz, f);
  }
  return f;
}

/** Wall-clock parts of an instant in a time zone. */
export function zonedParts(date: Date, tz: string): ZonedParts {
  const p: Record<string, string> = {};
  for (const part of partsFormatter(tz).formatToParts(date)) p[part.type] = part.value;
  const year = Number(p.year);
  const month = Number(p.month);
  const day = Number(p.day);
  const hour = Number(p.hour) % 24;
  return {
    year,
    month,
    day,
    hour,
    minute: Number(p.minute),
    second: Number(p.second),
    dow: civilDow(year, month, day),
  };
}

/** Monday = 0 ... Sunday = 6 for a civil date. */
export function civilDow(year: number, month: number, day: number): number {
  const js = new Date(Date.UTC(year, month - 1, day)).getUTCDay(); // 0 = Sunday
  return (js + 6) % 7;
}

function pad(n: number, w = 2): string {
  return String(n).padStart(w, '0');
}

export function ymd(year: number, month: number, day: number): string {
  return `${pad(year, 4)}-${pad(month)}-${pad(day)}`;
}

export function parseYmd(s: string): { year: number; month: number; day: number } {
  const [y, m, d] = s.split('-').map(Number);
  return { year: y, month: m, day: d };
}

/** The civil date of an instant in a time zone. */
export function dayKey(date: Date, tz: string): string {
  const p = zonedParts(date, tz);
  return ymd(p.year, p.month, p.day);
}

export function addDays(day: string, n: number): string {
  const { year, month, day: d } = parseYmd(day);
  const t = new Date(Date.UTC(year, month - 1, d + n));
  return ymd(t.getUTCFullYear(), t.getUTCMonth() + 1, t.getUTCDate());
}

/** Offset (ms) of the zone from UTC at an instant: local wall clock minus UTC. */
export function tzOffsetMs(date: Date, tz: string): number {
  const p = zonedParts(date, tz);
  const asUtc = Date.UTC(p.year, p.month - 1, p.day, p.hour, p.minute, p.second);
  return asUtc - Math.floor(date.getTime() / 1000) * 1000;
}

/** The instant at which the zone's wall clock shows the given civil time. */
export function zonedToUtc(
  day: string,
  hour: number,
  minute: number,
  second: number,
  tz: string,
): Date {
  const { year, month, day: d } = parseYmd(day);
  const guess = Date.UTC(year, month - 1, d, hour, minute, second);
  let t = guess - tzOffsetMs(new Date(guess), tz);
  // Second pass handles a DST change between the guess and the answer.
  const off2 = tzOffsetMs(new Date(t), tz);
  t = guess - off2;
  return new Date(t);
}

/** Monday of the week (in the zone) containing the instant. */
export function weekStartDay(date: Date, tz: string): string {
  const p = zonedParts(date, tz);
  return addDays(ymd(p.year, p.month, p.day), -p.dow);
}

export interface WeekRange {
  days: string[]; // 7 civil dates, Monday first
  start: Date; // Monday 00:00 in the zone
  end: Date; // next Monday 00:00 in the zone (exclusive)
}

export function weekRange(mondayDay: string, tz: string): WeekRange {
  const days = Array.from({ length: 7 }, (_, i) => addDays(mondayDay, i));
  return {
    days,
    start: zonedToUtc(mondayDay, 0, 0, 0, tz),
    end: zonedToUtc(addDays(mondayDay, 7), 0, 0, 0, tz),
  };
}

/** "YYYY-MM-DDTHH:mm" for <input type="datetime-local">, in the zone. */
export function toLocalInput(date: Date, tz: string): string {
  const p = zonedParts(date, tz);
  return `${ymd(p.year, p.month, p.day)}T${pad(p.hour)}:${pad(p.minute)}`;
}

/** Reads a datetime-local value as wall-clock time in the zone. */
export function fromLocalInput(value: string, tz: string): Date | null {
  const m = /^(\d{4}-\d{2}-\d{2})T(\d{2}):(\d{2})(?::(\d{2}))?$/.exec(value);
  if (!m) return null;
  return zonedToUtc(m[1], Number(m[2]), Number(m[3]), Number(m[4] ?? 0), tz);
}

/** "19:30:00" or "19:30" to hours and minutes. */
export function parseTimeOfDay(s: string | null | undefined): { hour: number; minute: number } | null {
  const m = /^(\d{1,2}):(\d{2})/.exec(s ?? '');
  if (!m) return null;
  const hour = Number(m[1]);
  const minute = Number(m[2]);
  if (hour > 23 || minute > 59) return null;
  return { hour, minute };
}

export function isValidTimeZone(tz: string): boolean {
  try {
    new Intl.DateTimeFormat('en-US', { timeZone: tz });
    return true;
  } catch {
    return false;
  }
}

// Display helpers -----------------------------------------------------------

export function formatTime(date: Date, tz: string): string {
  return new Intl.DateTimeFormat(undefined, { timeZone: tz, hour: 'numeric', minute: '2-digit' }).format(date);
}

export function formatDateTime(date: Date, tz: string): string {
  return new Intl.DateTimeFormat(undefined, {
    timeZone: tz,
    weekday: 'short',
    day: 'numeric',
    month: 'short',
    hour: 'numeric',
    minute: '2-digit',
  }).format(date);
}

/** "Mon 14 Dec" for a civil day (formatted at noon UTC so the date never shifts). */
export function formatDay(day: string, opts: Intl.DateTimeFormatOptions = { weekday: 'short', day: 'numeric', month: 'short' }): string {
  const { year, month, day: d } = parseYmd(day);
  return new Intl.DateTimeFormat(undefined, { ...opts, timeZone: 'UTC' }).format(
    new Date(Date.UTC(year, month - 1, d, 12)),
  );
}
