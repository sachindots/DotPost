import { useEffect, useMemo, useState } from 'react';
import { useApp } from '../AppContext';
import { Empty, ErrorNote, PlatformBadge, errMsg } from '../components';
import { PLATFORM_LABEL } from '../lib/caption';
import { firstLineOf } from '../lib/labels';
import { loadReport, type ReportData } from '../lib/queries';
import { dailyViewGains, emptyTotals, followerChange, latestPerTarget, totalsByPlatform } from '../lib/reports';
import { addDays, formatDay, weekRange, weekStartDay } from '../lib/time';
import { PLATFORMS, type Platform } from '../lib/types';

const nf = new Intl.NumberFormat();

export default function Reports() {
  const { tz, accounts, settings } = useApp();
  const [monday, setMonday] = useState(() => addDays(weekStartDay(new Date(), tz), -7));
  const [data, setData] = useState<ReportData | null>(null);
  const [error, setError] = useState<string | null>(null);
  const week = useMemo(() => weekRange(monday, tz), [monday, tz]);
  const thisWeek = weekStartDay(new Date(), tz);

  useEffect(() => {
    let live = true;
    setData(null);
    setError(null);
    // Stats start a week early so the first day's gains have something to compare with.
    loadReport(addDays(week.days[0], -7), week.days[6], week.start, week.end)
      .then((d) => live && setData(d))
      .catch((e) => live && setError(errMsg(e)));
    return () => {
      live = false;
    };
  }, [week]);

  const report = useMemo(() => {
    if (!data) return null;
    const from = week.days[0];
    const to = week.days[6];
    const platformOf = new Map<string, Platform>();
    const info = new Map<string, { text: string; platform?: Platform; handle?: string }>();
    for (const s of data.stats) {
      const t = s.post_targets;
      if (t?.accounts) platformOf.set(s.target_id, t.accounts.platform);
      info.set(s.target_id, {
        text: (t?.text_override?.trim() ? t.text_override : t?.posts?.base_text) ?? '',
        platform: t?.accounts?.platform,
        handle: t?.accounts?.handle,
      });
    }
    const latest = latestPerTarget(data.stats, from, to);
    const totals = totalsByPlatform(latest, (id) => platformOf.get(id));

    const posted: Partial<Record<Platform, number>> = {};
    for (const p of data.posted) if (p.accounts) posted[p.accounts.platform] = (posted[p.accounts.platform] ?? 0) + 1;

    const accountPlatform = new Map(accounts.map((a) => [a.id, a.platform]));
    const followers: Partial<Record<Platform, number>> = {};
    for (const [id, f] of followerChange(data.accountStats, from, to)) {
      const p = accountPlatform.get(id);
      if (p) followers[p] = (followers[p] ?? 0) + f.change;
    }

    const top = [...latest.values()]
      .filter((s) => (s.views ?? 0) > 0)
      .sort((a, b) => (b.views ?? 0) - (a.views ?? 0))
      .slice(0, 5)
      .map((s) => ({ ...info.get(s.target_id), id: s.target_id, views: s.views ?? 0, likes: s.likes ?? 0 }));

    const clicksByCode = new Map<string, { url: string; n: number }>();
    for (const c of data.clicks) {
      const cur = clicksByCode.get(c.code) ?? { url: c.short_links?.target_url ?? '', n: 0 };
      cur.n += 1;
      clicksByCode.set(c.code, cur);
    }
    const links = [...clicksByCode.entries()].sort((a, b) => b[1].n - a[1].n).slice(0, 5);

    const shown = PLATFORMS.filter(
      (p) => totals[p] || posted[p] || followers[p] !== undefined || accounts.some((a) => a.platform === p),
    );
    return {
      totals,
      posted,
      followers,
      top,
      links,
      clicks: data.clicks.length,
      daily: dailyViewGains(data.stats, week.days),
      shown,
    };
  }, [data, week, accounts]);

  return (
    <section>
      <div className="page-head">
        <h1>
          Report: {formatDay(week.days[0], { day: 'numeric', month: 'short' })} –{' '}
          {formatDay(week.days[6], { day: 'numeric', month: 'short', year: 'numeric' })}
        </h1>
        <div className="row">
          <button className="btn btn-small" onClick={() => setMonday(addDays(monday, -7))}>
            ‹ Prev
          </button>
          <button className="btn btn-small" onClick={() => setMonday(addDays(thisWeek, -7))}>
            Last week
          </button>
          <button className="btn btn-small" disabled={monday >= thisWeek} onClick={() => setMonday(addDays(monday, 7))}>
            Next ›
          </button>
        </div>
      </div>
      <ErrorNote error={error} />
      {!report && !error && <p className="muted">Loading…</p>}
      {report && (
        <div className="stack">
          <div className="card">
            <h2>Views per day</h2>
            <BarChart values={report.daily} labels={week.days.map((d) => formatDay(d, { weekday: 'short' }))} />
          </div>

          <div className="card">
            <h2>By platform</h2>
            {report.shown.length === 0 ? (
              <Empty>No numbers for this week.</Empty>
            ) : (
              <div className="table-wrap">
                <table className="table num">
                  <thead>
                    <tr>
                      <th>Platform</th>
                      <th>Posts</th>
                      <th>Views</th>
                      <th>Likes</th>
                      <th>Comments</th>
                      <th>Shares</th>
                      <th>Saves</th>
                      <th>Followers</th>
                    </tr>
                  </thead>
                  <tbody>
                    {report.shown.map((p) => {
                      const t = report.totals[p] ?? emptyTotals();
                      const f = report.followers[p];
                      return (
                        <tr key={p}>
                          <td>
                            <PlatformBadge platform={p} />
                          </td>
                          <td>{nf.format(report.posted[p] ?? 0)}</td>
                          <td>{nf.format(t.views)}</td>
                          <td>{nf.format(t.likes)}</td>
                          <td>{nf.format(t.comments)}</td>
                          <td>{nf.format(t.shares)}</td>
                          <td>{nf.format(t.saves)}</td>
                          <td>{f === undefined ? '–' : (f > 0 ? '+' : '') + nf.format(f)}</td>
                        </tr>
                      );
                    })}
                  </tbody>
                </table>
              </div>
            )}
          </div>

          <div className="card">
            <h2>Top posts by views</h2>
            {report.top.length === 0 ? (
              <Empty>No views recorded this week.</Empty>
            ) : (
              <ol className="top">
                {report.top.map((t) => (
                  <li key={t.id}>
                    <span className="row wrap">
                      {t.platform && <PlatformBadge platform={t.platform} />}
                      <span>{firstLineOf(t.text, 80) || <em>No text</em>}</span>
                    </span>
                    <span className="muted small">
                      {nf.format(t.views)} views · {nf.format(t.likes)} likes
                    </span>
                  </li>
                ))}
              </ol>
            )}
          </div>

          <div className="grid-2">
            <div className="card">
              <h2>Link clicks</h2>
              <p className="big">{nf.format(report.clicks)}</p>
              {report.links.length > 0 && (
                <ul className="plain small">
                  {report.links.map(([code, l]) => (
                    <li key={code} className="row spread">
                      <span className="ellipsis" title={l.url}>
                        <code>{code}</code> {l.url}
                      </span>
                      <span>{nf.format(l.n)}</span>
                    </li>
                  ))}
                </ul>
              )}
            </div>
            <div className="card">
              <h2>{PLATFORM_LABEL.x} spend this month</h2>
              <p className="big">${Number(settings.x_spend_month_usd).toFixed(2)}</p>
              <p className="muted small">of ${Number(settings.x_monthly_limit_usd).toFixed(2)} limit</p>
            </div>
          </div>
        </div>
      )}
    </section>
  );
}

function BarChart({ values, labels }: { values: number[]; labels: string[] }) {
  const W = 700;
  const H = 220;
  const top = 24;
  const bottom = 28;
  const max = Math.max(1, ...values);
  const slot = W / values.length;
  const barW = Math.min(56, slot * 0.6);
  const total = values.reduce((a, b) => a + b, 0);
  return (
    <svg
      className="chart"
      viewBox={`0 0 ${W} ${H}`}
      role="img"
      aria-label={`Views per day: ${values.map((v, i) => `${labels[i]} ${v}`).join(', ')}`}
    >
      <line x1="0" x2={W} y1={H - bottom} y2={H - bottom} className="chart-axis" />
      {values.map((v, i) => {
        const h = ((H - top - bottom) * v) / max;
        const x = i * slot + (slot - barW) / 2;
        const y = H - bottom - h;
        return (
          <g key={i}>
            <rect x={x} y={y} width={barW} height={Math.max(h, v > 0 ? 2 : 0)} rx="4" className="chart-bar" />
            <text x={x + barW / 2} y={y - 6} textAnchor="middle" className="chart-value">
              {v > 0 ? nf.format(v) : ''}
            </text>
            <text x={x + barW / 2} y={H - 8} textAnchor="middle" className="chart-label">
              {labels[i]}
            </text>
          </g>
        );
      })}
      {total === 0 && (
        <text x={W / 2} y={H / 2} textAnchor="middle" className="chart-label">
          No views recorded
        </text>
      )}
    </svg>
  );
}
