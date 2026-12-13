"""PEx subprocess execution foundation."""

from dataclasses import dataclass
from pathlib import Path
import subprocess


@dataclass
class CommandResult:
    command: list[str]
    returncode: int
    stdout: str
    stderr: str


def run_command(
    command: list[str],
    cwd: Path,
    timeout: int | None = None
) -> CommandResult:

    if not command:
        raise ValueError("Empty command rejected.")

    result = subprocess.run(
        command,
        cwd=cwd,
        text=True,
        capture_output=True,
        timeout=timeout,
        check=False,
    )

    return CommandResult(
        command=command,
        returncode=result.returncode,
        stdout=result.stdout,
        stderr=result.stderr,
    )
