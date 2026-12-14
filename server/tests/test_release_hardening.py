"""Boundary and security hardening tests for deploy/self-host/release.sh."""
import json
import os
import shlex
import shutil
import stat
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
RELEASE_SH = ROOT / 'deploy' / 'self-host' / 'release.sh'
SHELLCHECK = ROOT / '.venv' / 'bin' / 'shellcheck'


class ReleaseScriptHardeningTest(unittest.TestCase):
    def _run_release_fn(self, bash_snippet, env_overrides=None):
        env = os.environ.copy()
        if env_overrides:
            env.update(env_overrides)
        cmd = [
            'bash',
            '-c',
            f'source {shlex.quote(str(RELEASE_SH))}; {bash_snippet}',
        ]
        return subprocess.run(cmd, capture_output=True, text=True, env=env, timeout=15)

    def test_syntax_and_shellcheck_pass_without_warnings(self):
        syntax = subprocess.run(['bash', '-n', str(RELEASE_SH)], capture_output=True, text=True, timeout=15)
        self.assertEqual(syntax.returncode, 0, syntax.stderr)
        self.assertEqual(syntax.stdout.strip(), '')
        self.assertEqual(syntax.stderr.strip(), '')

        sc_bin = str(SHELLCHECK) if SHELLCHECK.exists() else shutil.which('shellcheck')
        self.assertIsNotNone(sc_bin, 'shellcheck binary must be available in .venv/bin/shellcheck')
        check = subprocess.run([sc_bin, str(RELEASE_SH)], capture_output=True, text=True, timeout=15)
        self.assertEqual(check.returncode, 0, check.stdout + check.stderr)
        self.assertEqual(check.stdout.strip(), '')
        self.assertEqual(check.stderr.strip(), '')

    def test_static_anti_regression_no_shell_sourcing_or_sed_domain(self):
        text = RELEASE_SH.read_text(encoding='utf-8')
        self.assertNotIn('set -a', text)
        self.assertNotIn('. "$0"', text)
        self.assertNotIn('. "$ENV_FILE"', text)
        self.assertNotIn('source "$ENV_FILE"', text)
        self.assertNotIn("sed -n 's/^DJANGO_ALLOWED_HOSTS=", text)
        self.assertIn('systemctl restart samewave-video', text)
        self.assertIn('samewave-video service is missing', text)

    def test_list_does_not_require_env_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            releases_dir = Path(tmp) / 'releases'
            releases_dir.mkdir()
            (releases_dir / '20261214-010000-abcdef1').mkdir()
            (releases_dir / '20261214-020000-1234567').mkdir()
            current_link = Path(tmp) / 'current'
            current_link.symlink_to(releases_dir / '20261214-020000-1234567')

            missing_env = str(Path(tmp) / 'does-not-exist.env')
            proc = self._run_release_fn(
                f'RELEASES={shlex.quote(str(releases_dir))}; '
                f'CURRENT={shlex.quote(str(current_link))}; '
                'ls -1 "$RELEASES" >/dev/null; '
                'live_release',
                env_overrides={'SAMEWAVE_ENV_FILE': missing_env},
            )
            self.assertEqual(proc.returncode, 0, proc.stderr)
            self.assertEqual(proc.stdout.strip(), '20261214-020000-1234567')

            # Also verify invoking release.sh list as a standalone script with stubbed id/find
            # does not touch or require ENV_FILE.
            stub_bin = Path(tmp) / 'bin'
            stub_bin.mkdir()
            (stub_bin / 'id').write_text('#!/bin/sh\necho 0\n', encoding='utf-8')
            (stub_bin / 'id').chmod(0o755)
            (stub_bin / 'find').write_text('#!/bin/sh\necho 20261214-020000-1234567\n', encoding='utf-8')
            (stub_bin / 'find').chmod(0o755)
            env = os.environ.copy()
            env['PATH'] = f"{stub_bin}:{env.get('PATH', '')}"
            env['SAMEWAVE_ENV_FILE'] = missing_env
            direct = subprocess.run(
                ['bash', str(RELEASE_SH), 'list'],
                capture_output=True,
                text=True,
                env=env,
                timeout=15,
            )
            self.assertEqual(direct.returncode, 0, direct.stderr)
            self.assertIn('20261214-020000-1234567', direct.stdout)

    def test_read_domain_valid_cases(self):
        cases = [
            (
                'double_quoted_multi_domain',
                '# comment\n; semicolon comment\n\nDJANGO_ALLOWED_HOSTS="  campus.example.test , www.example.test "\n',
                'campus.example.test',
            ),
            (
                'single_quoted_with_export_and_whitespace',
                "  export   DJANGO_ALLOWED_HOSTS = '  wave-1.example.test , other.example.test  '  \n",
                'wave-1.example.test',
            ),
            (
                'duplicate_keys_last_wins',
                'DJANGO_ALLOWED_HOSTS=old.example.test\n'
                '# DJANGO_ALLOWED_HOSTS=commented.example.test\n'
                'DJANGO_ALLOWED_HOSTS=new.example.test,backup.example.test\n',
                'new.example.test',
            ),
        ]
        with tempfile.TemporaryDirectory() as tmp:
            for name, content, expected in cases:
                with self.subTest(case=name):
                    env_file = Path(tmp) / f'{name}.env'
                    env_file.write_bytes(content.encode('utf-8'))
                    proc = self._run_release_fn(
                        'read_domain',
                        env_overrides={'SAMEWAVE_ENV_FILE': str(env_file)},
                    )
                    self.assertEqual(proc.returncode, 0, proc.stderr)
                    self.assertEqual(proc.stdout.strip(), expected)

    def test_read_domain_rejects_invalid_and_injection_without_leaking_secrets(self):
        secret_canary = 'TOP_SECRET_CANARY_VALUE_98765'
        with tempfile.TemporaryDirectory() as tmp:
            marker = Path(tmp) / 'injected-marker'
            bad_cases = [
                ('missing_key', f'DJANGO_SECRET_KEY={secret_canary}\n'.encode('utf-8')),
                ('empty_value', f'DJANGO_SECRET_KEY={secret_canary}\nDJANGO_ALLOWED_HOSTS=\n'.encode('utf-8')),
                ('empty_quoted', f'DJANGO_SECRET_KEY={secret_canary}\nDJANGO_ALLOWED_HOSTS="   "\n'.encode('utf-8')),
                ('wildcard', f'DJANGO_SECRET_KEY={secret_canary}\nDJANGO_ALLOWED_HOSTS=*\n'.encode('utf-8')),
                ('leading_dot', f'DJANGO_SECRET_KEY={secret_canary}\nDJANGO_ALLOWED_HOSTS=.example.org\n'.encode('utf-8')),
                ('space_in_host', f'DJANGO_SECRET_KEY={secret_canary}\nDJANGO_ALLOWED_HOSTS=bad host.example.test\n'.encode('utf-8')),
                ('crlf_value', f'DJANGO_SECRET_KEY={secret_canary}\nDJANGO_ALLOWED_HOSTS=campus.example.test\r\n'.encode('utf-8')),
                ('control_char', f'DJANGO_SECRET_KEY={secret_canary}\nDJANGO_ALLOWED_HOSTS=campus.example.test\x07\n'.encode('utf-8')),
                (
                    'command_substitution_payload',
                    f'DJANGO_SECRET_KEY={secret_canary}\nDJANGO_ALLOWED_HOSTS=$(touch {marker})\n'.encode('utf-8'),
                ),
            ]
            for name, raw_bytes in bad_cases:
                with self.subTest(case=name):
                    env_file = Path(tmp) / f'{name}.env'
                    env_file.write_bytes(raw_bytes)
                    proc = self._run_release_fn(
                        'read_domain',
                        env_overrides={'SAMEWAVE_ENV_FILE': str(env_file)},
                    )
                    self.assertNotEqual(proc.returncode, 0, f'{name} should have failed')
                    combined = proc.stdout + proc.stderr
                    self.assertNotIn(secret_canary, combined)
                    self.assertNotIn(str(marker), combined)
                    self.assertFalse(marker.exists(), 'command substitution must never execute')

            # Missing file
            missing = Path(tmp) / 'no-such.env'
            proc = self._run_release_fn(
                'read_domain',
                env_overrides={'SAMEWAVE_ENV_FILE': str(missing)},
            )
            self.assertNotEqual(proc.returncode, 0)

    def test_run_with_env_loads_literal_secrets_without_shell_eval(self):
        with tempfile.TemporaryDirectory() as tmp:
            workdir = Path(tmp) / 'app'
            workdir.mkdir()
            marker = Path(tmp) / 'pwned'
            secret_val = f's3cr3t$(touch {marker})&*!;`touch {marker}`==$PATH'
            env_file = Path(tmp) / 'prod.env'
            env_file.write_text(
                '\n'.join([
                    '# header comment',
                    '; semicolon comment',
                    '',
                    f'DJANGO_SECRET_KEY={secret_val}',
                    'export FERNET_KEY=abc123def456==',
                    'SMTP_FROM="SameWave Campus <noreply@example.test>"',
                    'QUOTED_HASH="hello # not a comment"',
                    r'QUOTED_ESCAPES="quote:\" slash:\\ dollar:\$ tick:\` line:\nend"',
                    r"SINGLE_LITERAL='keep\"slash\\dollar$PATH$(id)\n'",
                ]) + '\n',
                encoding='utf-8',
            )

            dump_py = (
                'import json, os; '
                'print(json.dumps({'
                '"cwd": os.getcwd(), '
                '"DJANGO_SECRET_KEY": os.environ["DJANGO_SECRET_KEY"], '
                '"FERNET_KEY": os.environ["FERNET_KEY"], '
                '"SMTP_FROM": os.environ["SMTP_FROM"], '
                '"QUOTED_HASH": os.environ["QUOTED_HASH"], '
                '"QUOTED_ESCAPES": os.environ["QUOTED_ESCAPES"], '
                '"SINGLE_LITERAL": os.environ["SINGLE_LITERAL"]'
                '}))'
            )
            proc = self._run_release_fn(
                f'run_with_env {shlex.quote(str(env_file))} {shlex.quote(str(workdir))} '
                f'{shlex.quote(sys.executable)} -c {shlex.quote(dump_py)}'
            )
            self.assertEqual(proc.returncode, 0, proc.stderr)
            self.assertFalse(marker.exists(), 'shell metacharacters in env file must never execute')

            payload = json.loads(proc.stdout)
            self.assertEqual(os.path.realpath(payload['cwd']), os.path.realpath(str(workdir)))
            self.assertEqual(payload['DJANGO_SECRET_KEY'], secret_val)
            self.assertEqual(payload['FERNET_KEY'], 'abc123def456==')
            self.assertEqual(payload['SMTP_FROM'], 'SameWave Campus <noreply@example.test>')
            self.assertEqual(payload['QUOTED_HASH'], 'hello # not a comment')
            self.assertEqual(payload['QUOTED_ESCAPES'], 'quote:" slash:\\ dollar:$ tick:` line:\nend')
            self.assertEqual(payload['SINGLE_LITERAL'], r'keep\"slash\\dollar$PATH$(id)\n')

    def test_run_with_env_rejects_invalid_keys_without_leaking_values(self):
        secret_canary = 'NEVER_PRINT_THIS_SECRET_4242'
        with tempfile.TemporaryDirectory() as tmp:
            bad_cases = [
                ('leading_digit', f'123INVALID={secret_canary}\n', 'line 1'),
                ('hyphen_in_name', f'\nBAD-NAME={secret_canary}\n', 'line 2'),
                ('missing_equals', f'# ok\nNO_EQUALS_{secret_canary}\n', 'line 2'),
            ]
            for name, content, expected_line in bad_cases:
                with self.subTest(case=name):
                    env_file = Path(tmp) / f'{name}.env'
                    env_file.write_text(content, encoding='utf-8')
                    proc = self._run_release_fn(
                        f'run_with_env {shlex.quote(str(env_file))} {shlex.quote(tmp)} '
                        f'{shlex.quote(sys.executable)} -c "print(1)"'
                    )
                    self.assertNotEqual(proc.returncode, 0)
                    combined = proc.stdout + proc.stderr
                    self.assertIn(expected_line, combined)
                    self.assertNotIn(secret_canary, combined)

    def _exercise_concurrent_lock(self, env_overrides):
        with tempfile.TemporaryDirectory() as tmp:
            lock_file = Path(tmp) / 'locks' / 'release.lock'
            ready_file = Path(tmp) / 'ready'
            release_trigger = Path(tmp) / 'go'

            base_env = os.environ.copy()
            base_env.update(env_overrides)
            base_env['SAMEWAVE_LOCK_FILE'] = str(lock_file)

            holder_script = (
                f'source {shlex.quote(str(RELEASE_SH))}; '
                'acquire_lock; '
                f'touch {shlex.quote(str(ready_file))}; '
                f'while [ ! -f {shlex.quote(str(release_trigger))} ]; do sleep 0.05; done'
            )
            contender_script = (
                f'source {shlex.quote(str(RELEASE_SH))}; '
                'acquire_lock; '
                'echo ACQUIRED'
            )

            holder = subprocess.Popen(
                ['bash', '-c', holder_script],
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                env=base_env,
            )
            try:
                deadline = time.monotonic() + 10.0
                while not ready_file.exists():
                    if holder.poll() is not None:
                        out, err = holder.communicate(timeout=5)
                        self.fail(f'holder exited early ({holder.returncode}): {out}{err}')
                    if time.monotonic() > deadline:
                        self.fail('timed out waiting for lock holder to acquire lock')
                    time.sleep(0.05)

                mode = stat.S_IMODE(lock_file.stat().st_mode)
                self.assertEqual(mode, 0o600, f'expected 0o600 lock file, got {oct(mode)}')

                second = subprocess.run(
                    ['bash', '-c', contender_script],
                    capture_output=True,
                    text=True,
                    env=base_env,
                    timeout=10,
                )
                self.assertNotEqual(second.returncode, 0, 'second contender must fail while lock is held')
                self.assertIn('Another release or rollback is already running.', second.stdout + second.stderr)
                self.assertNotIn('ACQUIRED', second.stdout)
            finally:
                release_trigger.write_text('done', encoding='utf-8')
                holder.communicate(timeout=10)

            self.assertEqual(holder.returncode, 0)

            third = subprocess.run(
                ['bash', '-c', contender_script],
                capture_output=True,
                text=True,
                env=base_env,
                timeout=10,
            )
            self.assertEqual(third.returncode, 0, third.stderr)
            self.assertIn('ACQUIRED', third.stdout)

    def test_acquire_lock_concurrent_python_fallback_path(self):
        # Hide any system flock binary by constructing a minimal PATH without flock.
        with tempfile.TemporaryDirectory() as bin_dir:
            bin_path = Path(bin_dir)
            for tool in ('bash', 'mkdir', 'dirname', 'chmod', 'touch', 'sleep', 'python3'):
                resolved = shutil.which(tool)
                self.assertIsNotNone(resolved, f'required tool {tool} missing from PATH')
                (bin_path / tool).symlink_to(resolved)
            self._exercise_concurrent_lock({'PATH': str(bin_path)})

    def test_acquire_lock_concurrent_flock_binary_path(self):
        # Use system flock if present; otherwise provide a faithful fcntl.flock shim on PATH
        # so the `command -v flock` branch in acquire_lock() is always exercised.
        with tempfile.TemporaryDirectory() as bin_dir:
            bin_path = Path(bin_dir)
            if shutil.which('flock') is None:
                flock_shim = bin_path / 'flock'
                flock_shim.write_text(
                    f'#!{sys.executable}\n'
                    'import fcntl, sys\n'
                    'if len(sys.argv) != 3 or sys.argv[1] != "-n":\n'
                    '    sys.exit(2)\n'
                    'fd = int(sys.argv[2])\n'
                    'try:\n'
                    '    fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)\n'
                    'except OSError:\n'
                    '    sys.exit(1)\n',
                    encoding='utf-8',
                )
                flock_shim.chmod(0o755)
                env_path = f"{bin_path}:{os.environ.get('PATH', '')}"
            else:
                env_path = os.environ.get('PATH', '')
            self._exercise_concurrent_lock({'PATH': env_path})


if __name__ == '__main__':
    unittest.main()
