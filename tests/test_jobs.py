import pytest

from dotpost import jobs


def test_publish_due_refuses_without_settings(monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    for name in ("SUPABASE_URL", "SUPABASE_SERVICE_KEY", "TOKEN_KEY"):
        monkeypatch.delenv(name, raising=False)
    with pytest.raises(SystemExit) as err:
        jobs.main(["publish-due"])
    assert "SUPABASE_URL" in str(err.value)


def test_publish_due_runs_publisher(monkeypatch, tmp_path, capsys):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("SUPABASE_URL", "https://example.supabase.co")
    monkeypatch.setenv("SUPABASE_SERVICE_KEY", "service")
    monkeypatch.setenv("TOKEN_KEY", jobs.TokenCipher.generate_key())
    calls = {}

    def fake_publish_due(store, cipher, notifier):
        calls["store"] = store
        return [{"target": "t1", "status": "published"}]

    monkeypatch.setattr(jobs, "publish_due", fake_publish_due)
    assert jobs.main(["publish-due"]) == 0
    assert calls["store"].__class__.__name__ == "SupabaseStore"
    assert '"handled": 1' in capsys.readouterr().out
