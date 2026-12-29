"""Windows-native shell contract tests (run on non-Windows via controlled mocks)."""

import base64
import sys
from unittest.mock import MagicMock, patch

import pytest

from tools.environments import local as local_module
from tools.environments.base import BaseEnvironment


def test_windows_shell_prefers_pwsh_and_never_bash(monkeypatch):
    monkeypatch.setattr(local_module, "_IS_WINDOWS", True)
    monkeypatch.setattr(local_module.shutil, "which", lambda name: r"C:\Program Files\PowerShell\7\pwsh.exe" if name == "pwsh" else None)
    assert local_module._find_shell().lower().endswith("pwsh.exe")


def test_windows_shell_falls_back_to_inbox_powershell(monkeypatch, tmp_path):
    monkeypatch.setattr(local_module, "_IS_WINDOWS", True)
    monkeypatch.setattr(local_module.shutil, "which", lambda _name: None)
    candidate = tmp_path / "powershell.exe"
    candidate.write_bytes(b"")
    monkeypatch.setenv("WINDIR", str(tmp_path))
    monkeypatch.setenv("ProgramFiles", str(tmp_path / "no-program-files"))
    # The resolver constructs System32/WindowsPowerShell/v1.0/powershell.exe.
    nested = tmp_path / "System32" / "WindowsPowerShell" / "v1.0"
    nested.mkdir(parents=True)
    candidate.rename(nested / "powershell.exe")
    assert local_module._find_windows_shell().endswith("powershell.exe")


def test_windows_workdir_accepts_drive_unc_and_spaces(monkeypatch):
    monkeypatch.setattr(local_module, "_IS_WINDOWS", True)
    from tools import terminal_tool
    monkeypatch.setattr(terminal_tool.platform, "system", lambda: "Windows")
    assert terminal_tool._validate_workdir(r"C:\Users\Test User\project") is None
    assert terminal_tool._validate_workdir(r"\\server\share\project folder") is None
    assert terminal_tool._validate_workdir(r"C:\Users\Test User\project; whoami")


class _PowerShellEnvironment(BaseEnvironment):
    shell_family = "powershell"

    def _run_bash(self, *args, **kwargs):
        raise AssertionError("not needed for wrapper tests")

    def cleanup(self):
        pass


def test_powershell_wrapper_persists_cwd_and_env_without_posix_commands(tmp_path):
    env = _PowerShellEnvironment(str(tmp_path), 30)
    env._snapshot_ready = True
    script = env._wrap_command("Set-Location 'next'; $env:SPARK_TEST='✓'; Write-Output 'λ'", str(tmp_path))
    assert "Set-Location -LiteralPath" in script
    assert "ConvertFrom-Json" in script
    assert "source " not in script
    assert "export " not in script
    assert "pwd" not in script
    assert env._cwd_marker in script
    env.cleanup()


def test_windows_command_launch_uses_encoded_utf16(monkeypatch, tmp_path):
    monkeypatch.setattr(local_module, "_IS_WINDOWS", True)
    monkeypatch.setattr(local_module, "_find_windows_shell", lambda: r"C:\Program Files\PowerShell\7\pwsh.exe")
    env = local_module.LocalEnvironment(cwd=str(tmp_path), timeout=10)
    # init_session is intentionally mocked out; inspect a direct launch.
    proc = MagicMock()
    proc.pid = 123
    with patch.object(local_module.subprocess, "Popen", return_value=proc) as popen:
        env._run_bash("Write-Output '✓'", timeout=10)
    args = popen.call_args.args[0]
    assert "-EncodedCommand" in args
    encoded = args[args.index("-EncodedCommand") + 1]
    assert base64.b64decode(encoded).decode("utf-16le") == "Write-Output '✓'"
    env.cleanup()


def test_powershell_5_clixml_progress_is_dropped_and_errors_kept():
    payload = (
        "#< CLIXML\r\nresult line\r\n"
        '<Objs Version="1.1.0.1" xmlns="http://schemas.microsoft.com/powershell/2004/04">'
        '<Obj S="progress" RefId="0"><TN RefId="0"><T>System.Management.Automation.PSCustomObject</T></TN>'
        "<MS><I64 N=\"SourceId\">1</I64><PR N=\"Record\"><AV>Preparing modules for first use.</AV></PR></MS></Obj>"
        '<S S="Error">Bad &amp; broken_x000D__x000A_</S></Objs>'
    )
    cleaned = local_module._strip_powershell_clixml(payload)
    assert "CLIXML" not in cleaned
    assert "Preparing modules" not in cleaned
    assert "result line" in cleaned
    assert "Bad & broken\n" in cleaned


def test_windows_system_env_vars_reach_tool_subprocesses(monkeypatch):
    from tools import env_passthrough

    monkeypatch.setattr(env_passthrough, "_IS_WINDOWS", True)
    env = env_passthrough.build_tool_subprocess_env(
        {"SystemRoot": r"C:\Windows", "USERPROFILE": r"C:\Users\me", "OPENAI_API_KEY": "sk-secret"},
        profile_home=False,
    )
    assert env["SystemRoot"] == r"C:\Windows"
    assert env["USERPROFILE"] == r"C:\Users\me"
    assert "OPENAI_API_KEY" not in env

    monkeypatch.setattr(env_passthrough, "_IS_WINDOWS", False)
    assert not env_passthrough.is_safe_subprocess_env_var("SystemRoot")


@pytest.mark.skipif(sys.platform != "win32", reason="requires a real Windows PowerShell")
@pytest.mark.parametrize("shell_name", ["pwsh", "powershell"])
def test_real_powershell_execution_contract(monkeypatch, tmp_path, shell_name):
    shell = local_module.shutil.which(shell_name)
    if not shell:
        pytest.skip(f"{shell_name} not installed")
    monkeypatch.setattr(local_module, "_find_windows_shell", lambda: shell)
    (tmp_path / "sub dir").mkdir()
    env = local_module.LocalEnvironment(cwd=str(tmp_path), timeout=30)
    try:
        assert env._snapshot_ready

        result = env.execute("Set-Location 'sub dir'; $env:SPARK_T='✓'; Write-Output 'λ'")
        assert result["returncode"] == 0
        assert result["output"].strip() == "λ"
        assert env.cwd == str(tmp_path / "sub dir")

        assert env.execute("$env:SPARK_T")["output"].strip() == "✓"
        assert env.execute("cmd /c exit 3")["returncode"] == 3

        failed = env.execute("Get-ChildItem missing-path; Write-Output after")
        assert failed["returncode"] == 1
        assert "missing-path" in failed["output"]
        assert "after" in failed["output"]
        assert "CLIXML" not in failed["output"]
        assert env._cwd_marker not in failed["output"]
    finally:
        env.cleanup()
