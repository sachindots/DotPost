import { useCallback, useEffect, useMemo, useState } from 'react';
import { useApp } from '../AppContext';
import { Empty, ErrorNote, PlatformBadge, StatusChip, errMsg } from '../components';
import { firstLineOf } from '../lib/labels';
import { canMove, planMoveTo, planMoveToDay, type MoveResult } from '../lib/moves';
import { listTargetsBetween, updateTarget } from '../lib/queries';
import {
  addDays,
  dayKey,
  formatDateTime,
  formatDay,
  formatTime,
  fromLocalInput,
  toLocalInput,
  weekRange,
  weekStartDay,
} from '../lib/time';
import type { TargetWithRefs } from '../lib/types';

function targetText(t: TargetWithRefs): string {
  return t.text_override?.trim() ? t.text_override : t.posts?.base_text ?? '';
}

export default function Week() {
  const { tz } = useApp();
  const [monday, setMonday] = useState(() => weekStartDay(new Date(), tz));
  const [targets, setTargets] = useState<TargetWithRefs[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [selected, setSelected] = useState<TargetWithRefs | null>(null);
  const [dragId, setDragId] = useState<string | null>(null);
  const [overDay, setOverDay] = useState<string | null>(null);

  const week = useMemo(() => weekRange(monday, tz), [monday, tz]);
  const today = dayKey(new Date(), tz);

  const load = useCallback(async () => {
    setError(null);
    try {
      setTargets(await listTargetsBetween(week.start, week.end));
    } catch (e) {
      setError(errMsg(e));
    }
  }, [week]);

  useEffect(() => {
    setTargets(null);
    void load();
  }, [load]);

  const byDay = useMemo(() => {
    const m = new Map<string, TargetWithRefs[]>(week.days.map((d) => [d, []]));
    for (const t of targets ?? []) m.get(dayKey(new Date(t.scheduled_at), tz))?.push(t);
    return m;
  }, [targets, week, tz]);

  async function applyMove(t: TargetWithRefs, result: MoveResult): Promise<string | null> {
    if (!result.ok) {
      setNotice(result.reason);
      return result.reason;
    }
    setNotice(null);
    try {
      await updateTarget(t.id, result.update, 'move_target', {
        from: t.scheduled_at,
        to: result.update.scheduled_at,
      });
      setNotice(`Moved to ${formatDateTime(new Date(result.update.scheduled_at), tz)}.`);
      setSelected(null);
      await load();
      return null;
    } catch (e) {
      setError(errMsg(e));
      return errMsg(e);
    }
  }

  function moveToDay(id: string, day: string) {
    const t = targets?.find((x) => x.id === id);
    if (!t || !t.accounts) return;
    if (dayKey(new Date(t.scheduled_at), tz) === day) return;
    void applyMove(t, planMoveToDay(t, t.accounts.platform, day, tz, new Date()));
  }

  const dragging = targets?.find((t) => t.id === dragId) ?? null;

  return (
    <section>
      <div className="page-head">
        <h1>
          Week of {formatDay(week.days[0], { day: 'numeric', month: 'long' })}
        </h1>
        <div className="row">
          <button className="btn btn-small" onClick={() => setMonday(addDays(monday, -7))} aria-label="Previous week">
            ‹ Prev
          </button>
          <button className="btn btn-small" onClick={() => setMonday(weekStartDay(new Date(), tz))}>
            Today
          </button>
          <button className="btn btn-small" onClick={() => setMonday(addDays(monday, 7))} aria-label="Next week">
            Next ›
          </button>
        </div>
      </div>
      <p className="muted small">
        Times are in {tz}. Drag a post to another day to move it, or tap it to pick a new time.
      </p>
      <ErrorNote error={error} />
      {notice && (
        <p className="note" role="status">
          {notice}
        </p>
      )}

      <div className="week">
        {week.days.map((day) => {
          const list = byDay.get(day) ?? [];
          const isPast = day < today;
          const canDrop = Boolean(dragging) && !isPast;
          return (
            <div
              key={day}
              className={[
                'day',
                day === today ? 'is-today' : '',
                isPast ? 'is-past' : '',
                overDay === day && canDrop ? 'is-over' : '',
              ].join(' ')}
              onDragOver={(e) => {
                if (!canDrop) return;
                e.preventDefault();
                e.dataTransfer.dropEffect = 'move';
                setOverDay(day);
              }}
              onDragLeave={() => setOverDay((d) => (d === day ? null : d))}
              onDrop={(e) => {
                e.preventDefault();
                const id = e.dataTransfer.getData('text/plain') || dragId;
                setOverDay(null);
                setDragId(null);
                if (id && !isPast) moveToDay(id, day);
              }}
            >
              <div className="day-head">
                <span>{formatDay(day, { weekday: 'short' })}</span>
                <span className="day-num">{formatDay(day, { day: 'numeric', month: 'short' })}</span>
              </div>
              {targets === null ? null : list.length === 0 ? (
                <p className="day-empty">Nothing</p>
              ) : (
                list.map((t) => {
                  const movable = canMove(t.status);
                  return (
                    <button
                      key={t.id}
                      type="button"
                      className={`post-card status-${t.status}${movable ? ' is-movable' : ''}`}
                      draggable={movable}
                      onDragStart={(e) => {
                        e.dataTransfer.setData('text/plain', t.id);
                        e.dataTransfer.effectAllowed = 'move';
                        setDragId(t.id);
                      }}
                      onDragEnd={() => {
                        setDragId(null);
                        setOverDay(null);
                      }}
                      onClick={() => setSelected(t)}
                    >
                      <span className="post-card-top">
                        <span className="time">{formatTime(new Date(t.scheduled_at), tz)}</span>
                        {t.accounts && <PlatformBadge platform={t.accounts.platform} />}
                      </span>
                      <span className="handle">@{t.accounts?.handle ?? 'unknown'}</span>
                      <span className="post-card-text">{firstLineOf(targetText(t), 80) || <em>No text</em>}</span>
                      <StatusChip status={t.status} />
                    </button>
                  );
                })
              )}
            </div>
          );
        })}
      </div>
      {targets !== null && targets.length === 0 && <Empty>No posts this week.</Empty>}
      {targets === null && !error && <p className="muted">Loading…</p>}

      {selected && (
        <Detail
          target={selected}
          tz={tz}
          onClose={() => setSelected(null)}
          onMove={(at) =>
            selected.accounts
              ? applyMove(selected, planMoveTo(selected, selected.accounts.platform, at, new Date()))
              : Promise.resolve('This account is missing.')
          }
        />
      )}
    </section>
  );
}

function Detail(props: {
  target: TargetWithRefs;
  tz: string;
  onClose: () => void;
  onMove: (at: Date) => Promise<string | null>;
}) {
  const { target: t, tz } = props;
  const [value, setValue] = useState(() => toLocalInput(new Date(t.scheduled_at), tz));
  const [msg, setMsg] = useState<string | null>(null);
  const movable = canMove(t.status);

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => e.key === 'Escape' && props.onClose();
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [props]);

  return (
    <div className="overlay" onClick={props.onClose}>
      <div
        className="panel"
        role="dialog"
        aria-modal="true"
        aria-label="Post details"
        onClick={(e) => e.stopPropagation()}
      >
        <div className="panel-head">
          <div className="row">
            {t.accounts && <PlatformBadge platform={t.accounts.platform} />}
            <span className="handle">@{t.accounts?.handle}</span>
            <StatusChip status={t.status} />
          </div>
          <button className="btn btn-quiet btn-small" onClick={props.onClose} aria-label="Close">
            Close
          </button>
        </div>
        <p className="muted small">{formatDateTime(new Date(t.scheduled_at), tz)}</p>
        <p className="full-text">{targetText(t) || <em>No text</em>}</p>
        {t.first_comment && (
          <p className="small">
            <strong>First comment:</strong> {t.first_comment}
          </p>
        )}
        {t.last_error && <p className="note note-error small">{t.last_error}</p>}
        {t.platform_url && /^https?:\/\//.test(t.platform_url) && (
          <p className="small">
            <a href={t.platform_url} target="_blank" rel="noreferrer noopener">
              Open on the platform
            </a>
          </p>
        )}
        {movable ? (
          <form
            className="stack"
            onSubmit={(e) => {
              e.preventDefault();
              const at = fromLocalInput(value, tz);
              if (!at) {
                setMsg('Pick a valid date and time.');
                return;
              }
              setMsg(null);
              void props.onMove(at).then((reason) => reason && setMsg(reason));
            }}
          >
            <label className="field">
              <span>New time ({tz})</span>
              <input type="datetime-local" value={value} onChange={(e) => setValue(e.target.value)} required />
            </label>
            {msg && <p className="note note-error small">{msg}</p>}
            <div className="row">
              <button className="btn btn-primary" type="submit">
                Move
              </button>
            </div>
          </form>
        ) : (
          <p className="muted small">This one can't be moved.</p>
        )}
      </div>
    </div>
  );
}
