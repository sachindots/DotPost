import { useCallback, useEffect, useState } from 'react';
import { useApp } from '../AppContext';
import { Empty, ErrorNote, PlatformBadge, StatusChip, errMsg } from '../components';
import { firstLineOf } from '../lib/labels';
import { cancelTarget, listProblems, retryTarget } from '../lib/queries';
import { formatDateTime } from '../lib/time';
import type { TargetWithRefs } from '../lib/types';

export default function Failures() {
  const { tz } = useApp();
  const [rows, setRows] = useState<TargetWithRefs[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState<string | null>(null);

  const load = useCallback(async () => {
    setError(null);
    try {
      setRows(await listProblems());
    } catch (e) {
      setError(errMsg(e));
    }
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  async function run(id: string, fn: () => Promise<void>) {
    setBusy(id);
    setError(null);
    try {
      await fn();
      await load();
    } catch (e) {
      setError(errMsg(e));
    } finally {
      setBusy(null);
    }
  }

  return (
    <section>
      <h1>Problems</h1>
      <p className="muted small">Posts that couldn't post, and posts on hold.</p>
      <ErrorNote error={error} />
      {!rows && !error && <p className="muted">Loading…</p>}
      {rows && rows.length === 0 && <Empty>All good. Nothing failed or on hold.</Empty>}
      <div className="stack">
        {rows?.map((t) => (
          <article key={t.id} className="card">
            <p className="row wrap">
              {t.accounts && <PlatformBadge platform={t.accounts.platform} />}
              <span className="handle">@{t.accounts?.handle}</span>
              <StatusChip status={t.status} />
              <span className="muted small">{formatDateTime(new Date(t.scheduled_at), tz)}</span>
              {t.retry_count > 0 && <span className="muted small">Tried {t.retry_count}×</span>}
            </p>
            <p>{firstLineOf(t.text_override?.trim() ? t.text_override : t.posts?.base_text, 140) || <em>No text</em>}</p>
            {t.last_error ? (
              <p className="note note-error small">{t.last_error}</p>
            ) : (
              <p className="muted small">No error was recorded.</p>
            )}
            <div className="row">
              <button className="btn btn-primary" disabled={busy === t.id} onClick={() => run(t.id, () => retryTarget(t.id))}>
                Try again
              </button>
              <button className="btn" disabled={busy === t.id} onClick={() => run(t.id, () => cancelTarget(t.id))}>
                Cancel
              </button>
            </div>
          </article>
        ))}
      </div>
    </section>
  );
}
