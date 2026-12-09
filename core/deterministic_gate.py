import os
import shutil
import subprocess
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

from core.config import VENV_PYTHON, ensure_inside_sandbox
from core.language_runner import LanguageRunner
from core.memory_manager import WorkspaceManager
from core.tools import RESERVED_PROJECT_DIRS


@dataclass
class GateResult:
    passed: bool
    rolled_back: bool
    summary: str
    details: list[str] = field(default_factory=list)


class DeterministicGate:
    """Snapshots project code files, runs multi-language verification checks, and rolls back broken fixes."""

    def __init__(self, workspace_manager: Optional[WorkspaceManager] = None) -> None:
        self.wm = workspace_manager or WorkspaceManager()

    def _get_snapshot_dir(self, project_id: str) -> Path:
        proj_dir = self.wm.get_project_dir(project_id)
        return ensure_inside_sandbox(proj_dir / ".snapshot_project")

    def _iter_code_dirs(self, proj_dir: Path) -> list[Path]:
        dirs: list[Path] = []
        for entry in sorted(proj_dir.iterdir()):
            if entry.is_dir() and entry.name not in RESERVED_PROJECT_DIRS:
                dirs.append(entry)
        return dirs

    def create_snapshot(self, project_id: str) -> Path:
        """Backup project code directories (src/, tests/, utils/, etc.) before a self-healing pass."""
        proj_dir = self.wm.get_project_dir(project_id)
        snap_dir = self._get_snapshot_dir(project_id)
        if snap_dir.exists():
            shutil.rmtree(snap_dir)
        snap_dir.mkdir(parents=True, exist_ok=True)
        for code_dir in self._iter_code_dirs(proj_dir):
            shutil.copytree(code_dir, snap_dir / code_dir.name)
        return snap_dir

    def restore_snapshot(self, project_id: str) -> bool:
        """Restore project code directories from .snapshot_project/ when verification fails."""
        proj_dir = self.wm.get_project_dir(project_id)
        snap_dir = self._get_snapshot_dir(project_id)
        if not snap_dir.exists():
            return False
        for code_dir in self._iter_code_dirs(proj_dir):
            shutil.rmtree(code_dir)
        for snap_sub in snap_dir.iterdir():
            if snap_sub.is_dir():
                shutil.copytree(snap_sub, proj_dir / snap_sub.name)
        shutil.rmtree(snap_dir)
        return True

    def clear_snapshot(self, project_id: str) -> None:
        snap_dir = self._get_snapshot_dir(project_id)
        if snap_dir.exists():
            shutil.rmtree(snap_dir)

    def _collect_verifiable_files(self, proj_dir: Path) -> list[Path]:
        files: list[Path] = []
        for code_dir in self._iter_code_dirs(proj_dir):
            for path in sorted(code_dir.rglob("*")):
                if path.is_file() and LanguageRunner.is_supported_code_file(path):
                    if "__pycache__" not in path.parts:
                        files.append(path)
        return files

    def verify_and_gate(self, project_id: str, timeout_sec: int = 15) -> GateResult:
        """Run multi-language syntax/compile + runtime execution + pytest checks."""
        proj_dir = self.wm.get_project_dir(project_id)
        src_dir = self.wm.get_src_dir(project_id)
        tests_dir = ensure_inside_sandbox(proj_dir / "tests")
        code_files = self._collect_verifiable_files(proj_dir)

        details: list[str] = []
        if not code_files:
            rolled = self.restore_snapshot(project_id)
            return GateResult(
                passed=False,
                rolled_back=rolled,
                summary="GATE FAILED: No supported source/test files found in project sandbox.",
                details=["No .py, .java, .c, .cpp, .js, .ts, .go, or .rs files found."],
            )

        for code_file in code_files:
            rel = code_file.relative_to(proj_dir).as_posix()
            # Check 1: Language-specific Syntax / Compilation Verification
            compile_obs = LanguageRunner.validate_syntax_or_compile(code_file, proj_dir)
            if compile_obs.status == "ERROR":
                rolled = self.restore_snapshot(project_id)
                details.append(f"[FAIL] Syntax/compile check failed on {rel}: {compile_obs.stderr}")
                return GateResult(
                    passed=False,
                    rolled_back=rolled,
                    summary=f"GATE FAILED (Syntax/Compile Error in {rel}) -> Rolled back to snapshot.",
                    details=details,
                )
            details.append(f"[PASS] Syntax/compile check ({rel}): {compile_obs.stdout}")

            # Check 2: Runtime Execution (skip pytest-style test_*.py here; handled in Check 3)
            is_pytest_file = code_file.parent == tests_dir and code_file.name.startswith("test_") and code_file.suffix == ".py"
            if not is_pytest_file:
                run_obs = LanguageRunner.execute_file(code_file, proj_dir, timeout_sec=timeout_sec)
                if run_obs.status == "ERROR":
                    rolled = self.restore_snapshot(project_id)
                    err_msg = (run_obs.stderr or run_obs.stdout).strip()
                    details.append(
                        f"[FAIL] Runtime execution failed on {rel} (exit_code={run_obs.exit_code}): {err_msg}"
                    )
                    return GateResult(
                        passed=False,
                        rolled_back=rolled,
                        summary=f"GATE FAILED (Runtime Error in {rel}) -> Rolled back to snapshot.",
                        details=details,
                    )
                preview = (run_obs.stdout or "OK").splitlines()[0][:120]
                details.append(f"[PASS] Execution check ({rel}, exit_code=0): {preview}")

        # Check 3: Optional pytest suite if tests/ contains test_*.py files
        test_files = list(tests_dir.glob("test_*.py"))
        if test_files:
            env = os.environ.copy()
            env["PYTHONPATH"] = str(src_dir)
            env["PYTHONDONTWRITEBYTECODE"] = "1"
            proc = subprocess.run(
                [VENV_PYTHON, "-m", "pytest", str(tests_dir)],
                cwd=str(proj_dir),
                env=env,
                capture_output=True,
                text=True,
                timeout=timeout_sec,
            )
            if proc.returncode != 0:
                rolled = self.restore_snapshot(project_id)
                details.append(f"[FAIL] Pytest regression suite failed:\n{proc.stdout}\n{proc.stderr}")
                return GateResult(
                    passed=False,
                    rolled_back=rolled,
                    summary="GATE FAILED (Pytest suite failed) -> Rolled back to snapshot.",
                    details=details,
                )
            details.append("[PASS] Pytest suite passed.")

        self.clear_snapshot(project_id)
        return GateResult(
            passed=True,
            rolled_back=False,
            summary="GATE PASSED: All multi-language syntax/compile and runtime checks succeeded.",
            details=details,
        )