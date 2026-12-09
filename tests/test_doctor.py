from brain import doctor


def test_classify_blocked_missing_error_ok():
    assert doctor.classify("", 0)[0] == "ok"
    blocked = "ImportError: DLL load failed while importing _uuid_utils: An Application Control policy has blocked this file."
    assert doctor.classify(blocked, 1)[0] == "blocked"
    assert doctor.classify("ModuleNotFoundError: No module named 'orjson'", 1)[0] == "missing"
    status, detail = doctor.classify("Traceback\nValueError: boom", 1)
    assert status == "error" and "boom" in detail


def test_native_packages_load_here():
    # on a healthy install every compiled package imports; this also catches a package missing from pyproject
    bad = {m: doctor.try_import(doctor.sys.executable, m) for m in doctor.NATIVE if doctor.try_import(doctor.sys.executable, m)[0] == "blocked"}
    assert bad == {}


def test_report_names_every_blocked_package(monkeypatch):
    def fake(py, module, cwd=doctor.ROOT):
        return ("blocked", "Windows Application Control blocked this file") if module in ("uuid_utils", "rpds") else ("ok", "")
    monkeypatch.setattr(doctor, "try_import", fake)
    checks = doctor.check_native("py")
    names = {c.name for c in checks if c.status == "fail"}
    assert names == {"package uuid_utils", "package rpds"}
    text = doctor.render(checks)
    assert "--repair" in text and "2 problem" in text


def test_repair_takes_newest_older_version_that_loads(monkeypatch):
    installed = []
    monkeypatch.setattr(doctor, "dist_versions", lambda py, dist, limit=8: ["0.18.0", "0.17.0", "0.16.0"])

    class R:
        returncode = 0
    monkeypatch.setattr(doctor.subprocess, "run", lambda cmd, **k: installed.append(cmd[-1]) or R())
    monkeypatch.setattr(doctor, "try_import", lambda py, m, cwd=doctor.ROOT: ("ok", "") if len(installed) >= 2 else ("blocked", ""))
    fixed = doctor.repair("py", ["uuid_utils"], log=lambda *_: None)
    assert installed == ["uuid-utils==0.17.0", "uuid-utils==0.16.0"] and fixed == ["uuid-utils==0.16.0"]


def test_keys_found_from_settings_file(tmp_path, monkeypatch):
    (tmp_path / "settings.json").write_text('{"keys": {"gemini": [{"id": "a"}], "groq": []}}')
    monkeypatch.setattr(doctor, "HOME", tmp_path)
    monkeypatch.setattr(doctor, "ROOT", tmp_path)
    c = doctor.check_settings()[0]
    assert c.status == "ok" and "gemini" in c.detail and "groq" not in c.detail


def test_doctor_runs_end_to_end(tmp_path, monkeypatch):
    monkeypatch.setattr(doctor, "HOME", tmp_path)
    monkeypatch.setattr(doctor, "check_network", lambda: [])
    out = []
    doctor.run(False, log=out.append)
    assert (tmp_path / "doctor.txt").exists()
    assert any("python" in line for line in "\n".join(out).splitlines())


def test_memory_check_reports_search_ok():
    c = doctor.check_memory()[0]
    assert c.name == "memory" and c.status in ("ok", "warn") and "SQLite" in c.detail


def test_repair_refuses_packages_that_cannot_be_swapped(monkeypatch):
    called = []
    monkeypatch.setattr(doctor.subprocess, "run", lambda *a, **k: called.append(a) or None)
    logs = []
    assert doctor.repair("py", ["pydantic_core"], log=logs.append) == [] and called == []
    assert "cannot be swapped" in logs[0]


def test_repair_only_accepts_a_version_the_app_still_imports(monkeypatch):
    monkeypatch.setattr(doctor, "dist_versions", lambda py, dist, limit=8: ["0.18.0", "0.17.0", "0.16.0"])
    installed = []

    class R:
        returncode = 0
    monkeypatch.setattr(doctor.subprocess, "run", lambda cmd, **k: installed.append(cmd[-1]) or R())

    def fake_import(py, module, cwd=doctor.ROOT):       # the .pyd loads in every version, but only 0.16 works with langchain
        if module == "uuid_utils":
            return "ok", ""
        return ("ok", "") if installed[-1].endswith("0.16.0") else ("error", "ImportError")
    monkeypatch.setattr(doctor, "try_import", fake_import)
    assert doctor.repair("py", ["uuid_utils"], log=lambda *_: None) == ["uuid-utils==0.16.0"]
