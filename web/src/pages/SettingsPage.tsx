import { useState } from 'react';
import { useApp } from '../AppContext';
import { Empty, ErrorNote, PlatformBadge, Switch, errMsg } from '../components';
import { PLATFORM_LABEL } from '../lib/caption';
import { updateAccount, updateSettings } from '../lib/queries';
import { PLATFORMS, type AgentPower, type Settings } from '../lib/types';

function money(v: number | string): string {
  const n = Number(v);
  return Number.isFinite(n) ? `$${n.toFixed(2)}` : String(v);
}

export default function SettingsPage() {
  const { settings, accounts, tz, reload, email } = useApp();
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  async function run(fn: () => Promise<void>) {
    setBusy(true);
    setError(null);
    try {
      await fn();
      await reload();
    } catch (e) {
      setError(errMsg(e));
    } finally {
      setBusy(false);
    }
  }

  const set = (patch: Partial<Pick<Settings, 'paused' | 'platform_enabled' | 'agent_enabled'>>) =>
    run(() => updateSettings(patch));

  const spend = Number(settings.x_spend_month_usd);
  const limit = Number(settings.x_monthly_limit_usd);

  return (
    <section className="settings">
      <h1>Settings</h1>
      <ErrorNote error={error} />

      <div className="card stack">
        <h2>Posting</h2>
        <Switch
          checked={!settings.paused}
          disabled={busy}
          onChange={(on) => void set({ paused: !on })}
          label={settings.paused ? 'Paused' : 'Running'}
          hint={settings.paused ? 'Nothing posts until you resume.' : 'Due posts go out on time.'}
        />
        <Switch
          checked={settings.agent_enabled}
          disabled={busy}
          onChange={(on) => void set({ agent_enabled: on })}
          label="Built-in agent"
          hint={settings.agent_enabled ? 'On' : 'Off'}
        />
      </div>

      <div className="card stack">
        <h2>Platforms</h2>
        {PLATFORMS.map((p) => (
          <Switch
            key={p}
            checked={settings.platform_enabled?.[p] === true}
            disabled={busy}
            onChange={(on) => void set({ platform_enabled: { ...settings.platform_enabled, [p]: on } })}
            label={PLATFORM_LABEL[p]}
          />
        ))}
      </div>

      <div className="card stack">
        <h2>Accounts</h2>
        {accounts.length === 0 && <Empty>No accounts connected yet.</Empty>}
        {accounts.map((a) => (
          <div key={a.id} className="row spread wrap account-row">
            <span className="row">
              <PlatformBadge platform={a.platform} />
              <span className="handle">@{a.handle}</span>
            </span>
            <span className="row wrap">
              <label className="row small">
                Agent posts
                <select
                  value={a.agent_power}
                  disabled={busy}
                  onChange={(e) => void run(() => updateAccount(a.id, { agent_power: e.target.value as AgentPower }))}
                >
                  <option value="drafts">Wait for my OK</option>
                  <option value="queue">Go straight to the queue</option>
                </select>
              </label>
              <Switch
                checked={a.enabled}
                disabled={busy}
                onChange={(on) => void run(() => updateAccount(a.id, { enabled: on }))}
                label={a.enabled ? 'On' : 'Off'}
              />
            </span>
          </div>
        ))}
      </div>

      <div className="card">
        <h2>Details</h2>
        <dl className="facts">
          <dt>Time zone</dt>
          <dd>{tz}</dd>
          <dt>Usual posting time</dt>
          <dd>{(settings.fallback_time ?? '').slice(0, 5)}</dd>
          <dt>X spend this month</dt>
          <dd>
            {money(spend)} of {money(limit)}
            {limit > 0 && spend >= limit && <span className="warn"> · limit reached, X posts are held</span>}
          </dd>
          <dt>Signed in as</dt>
          <dd>{email}</dd>
        </dl>
      </div>
    </section>
  );
}
