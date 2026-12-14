"""Security hardening and regression tests for deploy/self-host/backup.sh."""

import hashlib
import io
import json
import os
import stat
import subprocess
import tarfile
import tempfile
import textwrap
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
BACKUP_SCRIPT = ROOT / "deploy/self-host/backup.sh"
SHELLCHECK = ROOT / ".venv/bin/shellcheck"


def _write_executable(path: Path, content: str) -> None:
    path.write_text(content, encoding="utf-8")
    path.chmod(0o755)


def _build_photos_tar_gz() -> bytes:
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz") as archive:
        payload = b"sample-photo-bytes\n"
        info = tarfile.TarInfo(name="django-campus/example.txt")
        info.size = len(payload)
        archive.addfile(info, io.BytesIO(payload))
    return buf.getvalue()


class BackupHardeningStaticTest(unittest.TestCase):
    def test_bash_syntax_and_shellcheck_pass_cleanly(self):
        syntax = subprocess.run(
            ["bash", "-n", str(BACKUP_SCRIPT)],
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(syntax.returncode, 0, syntax.stderr)

        self.assertTrue(SHELLCHECK.exists(), f"Missing shellcheck binary at {SHELLCHECK}")
        lint = subprocess.run(
            [str(SHELLCHECK), str(BACKUP_SCRIPT)],
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(lint.returncode, 0, lint.stdout + lint.stderr)
        self.assertEqual(lint.stdout.strip(), "")
        self.assertEqual(lint.stderr.strip(), "")

    def test_static_anti_regression_permissions_and_stdin_restore(self):
        script = BACKUP_SCRIPT.read_text(encoding="utf-8")

        self.assertNotIn("chmod 644", script)
        self.assertNotIn("chmod 755", script)
        self.assertIn("umask 077", script)
        self.assertIn('chmod 700 "$WORK"', script)
        self.assertIn('chmod 600 "$WORK/$folder-db.dump"', script)
        self.assertIn(
            'sudo -u postgres pg_restore --no-owner --exit-on-error -Fc -d "$scratch" < "$WORK/$folder-db.dump"',
            script,
        )
        self.assertIn("# shellcheck source=/dev/null", script)
        self.assertIn("# shellcheck disable=SC2024", script)
        self.assertIn('--exclude="$PHOTOS_DIR/square-video-incoming"', script)


class BackupHardeningRuntimeTest(unittest.TestCase):
    def _prepare_stub_env(
        self,
        tmp_path: Path,
        *,
        folder: str = "20261214-000000",
        dump_bytes: bytes = b"PGDMP\x01\x0e\x00test-custom-dump-payload\x00\xff",
        list_xml: str = "",
    ) -> tuple[dict[str, str], Path]:
        bin_dir = tmp_path / "bin"
        bin_dir.mkdir()
        state_dir = tmp_path / "state"
        state_dir.mkdir()
        fixtures_dir = tmp_path / "fixtures"
        fixtures_dir.mkdir()
        work_root = tmp_path / "tmp"
        work_root.mkdir()

        photos_bytes = _build_photos_tar_gz()
        dump_name = f"{folder}-db.dump"
        photos_name = f"{folder}-photos.tar.gz"
        sums_content = (
            f"{hashlib.sha256(dump_bytes).hexdigest()}  {dump_name}\n"
            f"{hashlib.sha256(photos_bytes).hexdigest()}  {photos_name}\n"
        ).encode("utf-8")

        (fixtures_dir / "db.dump").write_bytes(dump_bytes)
        (fixtures_dir / "photos.tar.gz").write_bytes(photos_bytes)
        (fixtures_dir / "SHA256SUMS").write_bytes(sums_content)
        (fixtures_dir / "list.xml").write_text(list_xml, encoding="utf-8")

        python_bin = os.path.realpath(os.sys.executable)

        _write_executable(
            bin_dir / "id",
            textwrap.dedent(
                """\
                #!/bin/bash
                if [ "${1:-}" = "-u" ]; then
                  echo 0
                  exit 0
                fi
                exec /usr/bin/id "$@"
                """
            ),
        )

        _write_executable(
            bin_dir / "install",
            textwrap.dedent(
                """\
                #!/bin/bash
                exit 0
                """
            ),
        )

        _write_executable(
            bin_dir / "curl",
            textwrap.dedent(
                f"""\
                #!{python_bin}
                import json
                import os
                import shutil
                import sys
                from pathlib import Path

                args = sys.argv[1:]
                url = args[-1]
                fixtures = Path(os.environ["STUB_FIXTURES_DIR"])
                state = Path(os.environ["STUB_STATE_DIR"])

                if "169.254.169.254" in url:
                    sys.stdout.write(json.dumps({{"access_token": "stub-token-for-test"}}))
                    sys.exit(0)

                if "comp=list" in url:
                    sys.stdout.write((fixtures / "list.xml").read_text(encoding="utf-8"))
                    sys.exit(0)

                if "-o" in args:
                    out_path = Path(args[args.index("-o") + 1])
                    if url.endswith("/db.dump"):
                        shutil.copyfile(fixtures / "db.dump", out_path)
                        (state / "dump_path.txt").write_text(str(out_path), encoding="utf-8")
                    elif url.endswith("/photos.tar.gz"):
                        shutil.copyfile(fixtures / "photos.tar.gz", out_path)
                    elif url.endswith("/SHA256SUMS"):
                        shutil.copyfile(fixtures / "SHA256SUMS", out_path)
                    else:
                        sys.stdout.write("404")
                        sys.exit(0)
                    sys.stdout.write("200")
                    sys.exit(0)

                sys.exit(1)
                """
            ),
        )

        _write_executable(
            bin_dir / "sha256sum",
            textwrap.dedent(
                f"""\
                #!{python_bin}
                import hashlib
                import sys
                from pathlib import Path

                args = sys.argv[1:]
                if "-c" not in args:
                    sys.exit(1)
                sums_file = Path(args[args.index("-c") + 1])
                for line in sums_file.read_text(encoding="utf-8").splitlines():
                    if not line.strip():
                        continue
                    expected, filename = line.split(None, 1)
                    actual = hashlib.sha256(Path(filename).read_bytes()).hexdigest()
                    if actual != expected:
                        sys.stderr.write(f"checksum mismatch: {{filename}}\\n")
                        sys.exit(1)
                sys.exit(0)
                """
            ),
        )

        _write_executable(
            bin_dir / "sudo",
            textwrap.dedent(
                """\
                #!/bin/bash
                set -euo pipefail
                if [ "${1:-}" = "-u" ]; then
                  shift 2
                fi
                exec "$@"
                """
            ),
        )

        _write_executable(
            bin_dir / "dropdb",
            textwrap.dedent(
                """\
                #!/bin/bash
                printf '%s\n' "$*" >> "$STUB_STATE_DIR/dropdb.log"
                exit 0
                """
            ),
        )

        _write_executable(
            bin_dir / "createdb",
            textwrap.dedent(
                """\
                #!/bin/bash
                printf '%s\n' "$*" >> "$STUB_STATE_DIR/createdb.log"
                exit 0
                """
            ),
        )

        _write_executable(
            bin_dir / "psql",
            textwrap.dedent(
                """\
                #!/bin/bash
                echo "12"
                exit 0
                """
            ),
        )

        _write_executable(
            bin_dir / "pg_restore",
            textwrap.dedent(
                f"""\
                #!{python_bin}
                import json
                import os
                import stat
                import sys
                from pathlib import Path

                state = Path(os.environ["STUB_STATE_DIR"])
                dump_path = Path((state / "dump_path.txt").read_text(encoding="utf-8").strip())
                work_dir = dump_path.parent
                auth_path = work_dir / "auth"

                stdin_bytes = sys.stdin.buffer.read()
                (state / "pg_restore_stdin.bin").write_bytes(stdin_bytes)

                record = {{
                    "argv": sys.argv[1:],
                    "work_dir": str(work_dir),
                    "dump_path": str(dump_path),
                    "work_mode": stat.S_IMODE(work_dir.stat().st_mode),
                    "dump_mode": stat.S_IMODE(dump_path.stat().st_mode),
                    "auth_mode": stat.S_IMODE(auth_path.stat().st_mode) if auth_path.exists() else None,
                }}
                (state / "pg_restore.json").write_text(json.dumps(record), encoding="utf-8")
                sys.exit(0)
                """
            ),
        )

        env = {
            "PATH": f"{bin_dir}:/usr/bin:/bin",
            "HOME": str(tmp_path),
            "TMPDIR": str(work_root),
            "SAMEWAVE_BACKUP_ACCOUNT": "examplebackupacct",
            "STUB_FIXTURES_DIR": str(fixtures_dir),
            "STUB_STATE_DIR": str(state_dir),
        }
        return env, state_dir

    def test_restore_test_enforces_strict_permissions_streams_stdin_and_cleans_up(self):
        dump_bytes = b"PGDMP\x01\x0e\x00samewave-restore-stream-test\x00\x01\x02"
        folder = "20261214-000000"

        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            env, state_dir = self._prepare_stub_env(
                tmp_path,
                folder=folder,
                dump_bytes=dump_bytes,
            )

            result = subprocess.run(
                ["bash", str(BACKUP_SCRIPT), "restore-test", folder],
                env=env,
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(
                result.returncode,
                0,
                f"stdout:\n{result.stdout}\nstderr:\n{result.stderr}",
            )

            record_file = state_dir / "pg_restore.json"
            self.assertTrue(record_file.exists(), "pg_restore was not invoked")
            record = json.loads(record_file.read_text(encoding="utf-8"))

            self.assertEqual(record["work_mode"], 0o700)
            self.assertEqual(record["dump_mode"], 0o600)
            self.assertNotEqual(record["dump_mode"], 0o644)
            self.assertEqual(record["auth_mode"], 0o600)

            argv = record["argv"]
            self.assertIn("-Fc", argv)
            self.assertNotIn(record["dump_path"], argv)
            for arg in argv:
                self.assertNotIn(".dump", arg)

            captured_stdin = (state_dir / "pg_restore_stdin.bin").read_bytes()
            self.assertEqual(captured_stdin, dump_bytes)

            # Verify EXIT trap cleaned up $WORK after restore-test completed.
            self.assertFalse(Path(record["work_dir"]).exists())

    def test_restore_test_rejects_invalid_and_empty_folder_names(self):
        invalid_folders = [
            "../20261214-000000",
            "20261214-000000;id",
            "not-a-date",
            "",
        ]
        for bad_folder in invalid_folders:
            with self.subTest(folder=bad_folder):
                with tempfile.TemporaryDirectory() as tmp:
                    tmp_path = Path(tmp)
                    env, state_dir = self._prepare_stub_env(tmp_path, list_xml="")
                    cmd = ["bash", str(BACKUP_SCRIPT), "restore-test"]
                    if bad_folder:
                        cmd.append(bad_folder)

                    result = subprocess.run(
                        cmd,
                        env=env,
                        capture_output=True,
                        text=True,
                        check=False,
                    )
                    self.assertNotEqual(result.returncode, 0)
                    self.assertIn("No backup folder found in Blob.", result.stdout + result.stderr)
                    self.assertFalse((state_dir / "pg_restore.json").exists())
                    self.assertEqual(list((tmp_path / "tmp").iterdir()), [])


if __name__ == "__main__":
    unittest.main()
