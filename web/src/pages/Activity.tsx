import { useEffect, useState } from 'react';
import { useApp } from '../AppContext';
import { Empty, ErrorNote, errMsg } from '../components';
import { ACTOR_LABEL, humanize } from '../lib/labels';
import { listActivity } from '../lib/queries';
import { formatDateTime } from '../lib/time';
import type { ActivityLog, Actor } from '../lib/types';

const ACTORS: Actor[] = ['owner', 'claude_code', 'builtin_agent'];

export default function Activity() {
  const { tz } = useApp();
  const [actor, setActor] = useState<Actor | null>(null);
  const [rows, setRows] = useState<ActivityLog[] | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let live = true;
    setRows(null);
    setError(null);
    listActivity(actor)
      .then((r) => live && setRows(r))
      .catch((e) => live && setError(errMsg(e)));
    return () => {
      live = false;
    };
  }, [actor]);

  return (
    <section>
      <div className="page-head">
        <h1>Activity</h1>
        <label className="row small">
          Who
          <select value={actor ?? ''} onChange={(e) => setActor((e.target.value || null) as Actor | null)}>
            <option value="">Everyone</option>
            {ACTORS.map((a) => (
              <option key={a} value={a}>
                {ACTOR_LABEL[a]}
              </option>
            ))}
          </select>
        </label>
      </div>
      <p className="muted small">The latest 100 changes.</p>
      <ErrorNote error={error} />
      {!rows && !error && <p className="muted">Loading…</p>}
      {rows && rows.length === 0 && <Empty>Nothing here yet.</Empty>}
      {rows && rows.length > 0 && (
        <div className="table-wrap">
          <table className="table">
            <thead>
              <tr>
                <th>When</th>
                <th>Who</th>
                <th>What</th>
                <th>Item</th>
              </tr>
            </thead>
            <tbody>
              {rows.map((r) => (
                <tr key={r.id}>
                  <td className="nowrap">{formatDateTime(new Date(r.created_at), tz)}</td>
                  <td className="nowrap">
                    <span className={`actor actor-${r.actor}`}>{ACTOR_LABEL[r.actor] ?? r.actor}</span>
                  </td>
                  <td>{humanize(r.action)}</td>
                  <td className="muted small">
                    {r.item_type ? humanize(r.item_type) : ''} {r.item_id ? <code>{r.item_id.slice(0, 8)}</code> : null}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </section>
  );
}
