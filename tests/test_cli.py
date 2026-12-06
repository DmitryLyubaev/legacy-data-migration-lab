from pathlib import Path
import subprocess
import sys

import psycopg

from migration_lab.database import isolated_schema


ROOT = Path(__file__).resolve().parents[1]


def run_cli(*args):
    return subprocess.run(
        [sys.executable, "-m", "migration_lab", *args],
        cwd=ROOT,
        capture_output=True,
        encoding="utf-8",
        check=False,
    )


def test_dry_run_needs_no_working_database(demo_files, monkeypatch):
    monkeypatch.setenv("DATABASE_URL", "postgresql://127.0.0.1:1/unused")
    result = run_cli("dry-run", str(demo_files))
    assert result.returncode == 0, result.stderr
    assert "Would import" in result.stdout
    assert "19 source rows: 10 accepted, 9 rejected" in result.stdout
    assert "payments.csv:8" in result.stdout
    assert "unparseable amount 'oops'" in result.stdout


def test_cli_flow_and_dry_run_preserve_tables(pg_url, demo_files, monkeypatch):
    with psycopg.connect(pg_url, autocommit=True) as connection:
        with isolated_schema(connection) as schema:
            monkeypatch.setenv(
                "DATABASE_URL",
                psycopg.conninfo.make_conninfo(pg_url, options=f"-csearch_path={schema}"),
            )
            initial = run_cli("reconcile", str(demo_files))
            assert initial.returncode == 1, initial.stdout
            assert "MISMATCH" in initial.stdout

            for inserted in ("10 inserted, 0 already present", "0 inserted, 10 already present"):
                result = run_cli("import", str(demo_files))
                assert result.returncode == 0, result.stderr
                assert inserted in result.stdout
                assert "payments.csv:8" in result.stdout

            report = run_cli("reconcile", str(demo_files))
            assert report.returncode == 0, report.stdout
            assert "PASS" in report.stdout

            before = connection.execute("SELECT * FROM payments ORDER BY payment_id").fetchall()
            assert run_cli("dry-run", str(demo_files)).returncode == 0
            assert connection.execute("SELECT * FROM payments ORDER BY payment_id").fetchall() == before
            assert run_cli("reconcile", str(demo_files)).stdout == report.stdout

            connection.execute("UPDATE payments SET amount = 26.00 WHERE payment_id = 'P001'")
            mismatch = run_cli("reconcile", str(demo_files))
            assert mismatch.returncode == 1
            assert "75.00" in mismatch.stdout and "74.00" in mismatch.stdout


def test_demo_uses_and_removes_its_own_schema(pg_url):
    with psycopg.connect(pg_url, autocommit=True) as connection:
        schemas = "SELECT nspname FROM pg_namespace WHERE nspname LIKE 'lab\\_%' ORDER BY 1"
        before = connection.execute(schemas).fetchall()
        result = run_cli("demo")
        assert result.returncode == 0, result.stderr
        assert "Dry run left destination tables untouched." in result.stdout
        assert "0 inserted, 10 already present" in result.stdout
        assert "PASS" in result.stdout
        assert "MISMATCH" in result.stdout
        assert "75.00" in result.stdout and "74.00" in result.stdout
        assert "Deliberate change rolled back." in result.stdout
        assert connection.execute(schemas).fetchall() == before
