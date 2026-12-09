import os
import time
from pathlib import Path
from typing import Any, Optional

from core.config import ensure_inside_sandbox
from core.language_runner import LanguageRunner, truncate_lines
from core.schemas import Observation

RESERVED_PROJECT_DIRS = {"traces", "reviews", "feedback", ".snapshot_src", ".snapshot_project", ".build", "__pycache__"}


class ToolRegistry:
    """Sandboxed multi-language atomic tools scoped strictly to sandbox/workspaces/<project_id>/."""

    def __init__(self, project_dir: Path, default_prompt: str = "") -> None:
        self.project_dir = ensure_inside_sandbox(project_dir)
        self.src_dir = ensure_inside_sandbox(self.project_dir / "src")
        self.tests_dir = ensure_inside_sandbox(self.project_dir / "tests")
        self.src_dir.mkdir(parents=True, exist_ok=True)
        self.tests_dir.mkdir(parents=True, exist_ok=True)
        self.default_prompt = default_prompt

    def _resolve_safe_src_path(
        self,
        filepath: Optional[str] = None,
        auto_create_name: bool = False,
        code_content: str = "",
    ) -> Path:
        """Resolve a relative filepath inside the project sandbox (supporting nested subdirs)."""
        cleaned = (filepath or "").strip().replace("\\", "/").lstrip("./")
        if not cleaned:
            if not auto_create_name:
                raise ValueError("Missing 'filepath' argument.")
            lang = LanguageRunner.detect_language_from_prompt(self.default_prompt)
            cleaned = LanguageRunner.generate_default_filename(self.default_prompt, self.src_dir, language=lang)

        # Strip accidental duplicate 'src/' prefix
        while cleaned.startswith("src/"):
            cleaned = cleaned[len("src/"):]

        top_segment = cleaned.split("/", 1)[0]
        if top_segment in RESERVED_PROJECT_DIRS:
            raise PermissionError(f"Path '{filepath}' targets reserved metadata directory '{top_segment}'.")

        if cleaned.startswith("tests/") or top_segment in ("utils", "lib", "app", "include", "models"):
            target = (self.project_dir / cleaned).resolve()
        else:
            target = (self.src_dir / cleaned).resolve()

        resolved = ensure_inside_sandbox(target)
        if not resolved.is_relative_to(self.project_dir):
            raise PermissionError(f"Path '{filepath}' escapes project directory '{self.project_dir}'!")

        if resolved.suffix.lower() == ".java" and code_content:
            resolved = ensure_inside_sandbox(LanguageRunner.resolve_java_target_path(resolved, code_content))
        return resolved

    def _iter_project_code_files(self) -> list[Path]:
        files: list[Path] = []
        for path in sorted(self.project_dir.rglob("*")):
            if not path.is_file():
                continue
            rel_parts = path.relative_to(self.project_dir).parts
            if any(part in RESERVED_PROJECT_DIRS for part in rel_parts):
                continue
            if path.name == "metadata.json":
                continue
            files.append(path)
        return files

    def generate_default_filename(self, prompt: str, language: Optional[str] = None) -> str:
        """Deterministically generate a clean language-appropriate filename when none is provided."""
        return LanguageRunner.generate_default_filename(prompt, self.src_dir, language=language)

    @staticmethod
    def get_tools_prompt() -> str:
        return (
            "AVAILABLE ATOMIC TOOLS (All scoped strictly inside the current project sandbox):\n"
            "1. write_code_file(filepath: optional str, code_content: str)\n"
            "   - Creates or updates a file in ANY requested language (e.g., Factorial.java, main.cpp, app.js, utils/helper.py, tests/TestMain.java).\n"
            "   - Automatically creates parent directories and validates syntax/compilation (javac, gcc/g++, node --check, python AST).\n"
            "2. patch_code_file(filepath: str, search_block: str, replace_block: str)\n"
            "   - Replaces exact search_block with replace_block in an existing file and validates syntax/compilation.\n"
            "3. read_code_file(filepath: str, start_line: int = 1, end_line: int = 100)\n"
            "   - Reads line-numbered source code from any file in the project.\n"
            "4. inspect_ast_symbols(filepath: str)\n"
            "   - Extracts classes, functions, and methods from Python (AST) or Java/C/C++/JS/Go/Rust files.\n"
            "5. run_terminal_test(command_or_filepath: str, timeout_sec: int = 15)\n"
            "   - Compiles (if compiled language) and executes the target file or test suite in its native runtime (java/javac, gcc, g++, node, python/pytest, go, rustc).\n"
            "6. list_project_files()\n"
            "   - Lists all existing source and test files in the current project workspace.\n"
            "7. finish_task()\n"
            "   - Call ONLY when workflow_state == 'FINISH' and code has been verified via run_terminal_test."
        )

    def execute_tool(self, tool_name: str, arguments: dict[str, Any]) -> Observation:
        start_ns = time.perf_counter_ns()
        try:
            if tool_name == "write_code_file":
                obs = self.write_code_file(
                    filepath=arguments.get("filepath"),
                    code_content=arguments.get("code_content", ""),
                )
            elif tool_name == "patch_code_file":
                obs = self.patch_code_file(
                    filepath=arguments.get("filepath", ""),
                    search_block=arguments.get("search_block", ""),
                    replace_block=arguments.get("replace_block", ""),
                )
            elif tool_name == "read_code_file":
                obs = self.read_code_file(
                    filepath=arguments.get("filepath", ""),
                    start_line=int(arguments.get("start_line", 1)),
                    end_line=int(arguments.get("end_line", 100)),
                )
            elif tool_name == "inspect_ast_symbols":
                obs = self.inspect_ast_symbols(filepath=arguments.get("filepath", ""))
            elif tool_name == "run_terminal_test":
                obs = self.run_terminal_test(
                    command_or_filepath=arguments.get("command_or_filepath")
                    or arguments.get("filepath", ""),
                    timeout_sec=int(arguments.get("timeout_sec", 15)),
                )
            elif tool_name == "list_project_files":
                obs = self.list_project_files()
            elif tool_name in ("finish_task", "none", ""):
                obs = Observation(status="SUCCESS", stdout="Task marked complete.", exit_code=0)
            else:
                obs = Observation(
                    status="ERROR",
                    stderr=(
                        f"Unknown tool '{tool_name}'. Valid tools: write_code_file, patch_code_file, "
                        "read_code_file, inspect_ast_symbols, run_terminal_test, list_project_files, finish_task."
                    ),
                    exit_code=1,
                )
        except Exception as exc:
            obs = Observation(status="ERROR", stderr=f"{type(exc).__name__}: {exc}", exit_code=1)

        elapsed_ms = int((time.perf_counter_ns() - start_ns) / 1_000_000)
        obs.duration_ms = max(obs.duration_ms, elapsed_ms)
        return obs

    def list_project_files(self) -> Observation:
        files = self._iter_project_code_files()
        if not files:
            return Observation(status="SUCCESS", stdout="Project workspace has no code files yet.", exit_code=0)
        rels = [f.relative_to(self.project_dir).as_posix() for f in files]
        return Observation(status="SUCCESS", stdout="\n".join(rels), exit_code=0)

    def write_code_file(self, filepath: Optional[str], code_content: str) -> Observation:
        if not code_content or not code_content.strip():
            return Observation(status="ERROR", stderr="code_content cannot be empty.", exit_code=1)

        target = self._resolve_safe_src_path(filepath, auto_create_name=True, code_content=code_content)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(code_content, encoding="utf-8")

        check_obs = LanguageRunner.validate_syntax_or_compile(target, self.project_dir)
        if check_obs.status == "ERROR":
            return check_obs

        rel_name = target.relative_to(self.project_dir).as_posix()
        return Observation(
            status="SUCCESS",
            stdout=f"Successfully wrote {rel_name} ({len(code_content.splitlines())} lines). {check_obs.stdout}",
            exit_code=0,
        )

    def patch_code_file(self, filepath: str, search_block: str, replace_block: str) -> Observation:
        target = self._resolve_safe_src_path(filepath, auto_create_name=False)
        if not target.exists():
            return Observation(status="ERROR", stderr=f"File '{filepath}' does not exist in sandbox.", exit_code=1)

        original = target.read_text(encoding="utf-8")
        if not search_block or search_block not in original:
            return Observation(
                status="ERROR",
                stderr="search_block not found verbatim in file. Call read_code_file first to inspect exact lines.",
                exit_code=1,
            )

        patched = original.replace(search_block, replace_block, 1)
        target.write_text(patched, encoding="utf-8")

        check_obs = LanguageRunner.validate_syntax_or_compile(target, self.project_dir)
        if check_obs.status == "ERROR":
            target.write_text(original, encoding="utf-8")  # Rollback broken edit immediately
            return Observation(
                status="ERROR",
                stderr=f"Patch failed syntax/compile check and was rolled back:\n{check_obs.stderr}",
                exit_code=check_obs.exit_code,
            )

        rel_name = target.relative_to(self.project_dir).as_posix()
        return Observation(
            status="SUCCESS",
            stdout=f"Successfully patched {rel_name}. {check_obs.stdout}",
            exit_code=0,
        )

    def read_code_file(self, filepath: str, start_line: int = 1, end_line: int = 100) -> Observation:
        target = self._resolve_safe_src_path(filepath, auto_create_name=False)
        if not target.exists():
            return Observation(status="ERROR", stderr=f"File '{filepath}' does not exist in sandbox.", exit_code=1)

        lines = target.read_text(encoding="utf-8").splitlines()
        start_idx = max(0, start_line - 1)
        end_idx = min(len(lines), max(start_line, end_line))
        numbered = [f"{i + 1:4d} | {lines[i]}" for i in range(start_idx, end_idx)]
        return Observation(
            status="SUCCESS",
            stdout=truncate_lines("\n".join(numbered), max_lines=100),
            exit_code=0,
        )

    def inspect_ast_symbols(self, filepath: str) -> Observation:
        target = self._resolve_safe_src_path(filepath, auto_create_name=False)
        return LanguageRunner.inspect_symbols(target)

    def _find_target_from_command(self, cleaned: str) -> Optional[Path]:
        if not cleaned:
            code_files = [p for p in self._iter_project_code_files() if LanguageRunner.is_supported_code_file(p)]
            if not code_files:
                return None
            return sorted(code_files, key=lambda p: p.stat().st_mtime, reverse=True)[0]

        parts = cleaned.split()
        # Handle invocations like "python foo.py", "node app.js", "java Factorial", "javac Factorial.java", "gcc main.c"
        candidate_arg = cleaned
        if parts[0] in ("python", "python3", "node", "java", "javac", "gcc", "g++", "rustc") and len(parts) > 1:
            non_flag_args = [p for p in parts[1:] if not p.startswith("-")]
            if non_flag_args:
                candidate_arg = non_flag_args[-1]
        elif parts[0] == "go" and len(parts) > 2 and parts[1] in ("run", "test"):
            candidate_arg = parts[-1]

        # Try exact path resolution first
        try:
            resolved = self._resolve_safe_src_path(candidate_arg, auto_create_name=False)
            if resolved.exists():
                return resolved
        except Exception:
            pass

        # Fallback: match by filename or Java class stem (e.g., "java Factorial" -> Factorial.java)
        for path in self._iter_project_code_files():
            if path.name == candidate_arg or path.stem == candidate_arg:
                return path
        return None

    def run_terminal_test(self, command_or_filepath: str, timeout_sec: int = 15) -> Observation:
        import subprocess
        from core.config import VENV_PYTHON

        cleaned = (command_or_filepath or "").strip()
        if cleaned.startswith("pytest"):
            env = os.environ.copy()
            env["PYTHONPATH"] = str(self.src_dir)
            env["PYTHONDONTWRITEBYTECODE"] = "1"
            proc = subprocess.run(
                [VENV_PYTHON, "-m", "pytest", str(self.project_dir)],
                cwd=str(self.project_dir),
                env=env,
                capture_output=True,
                text=True,
                timeout=min(max(timeout_sec, 1), 30),
            )
            status = "SUCCESS" if proc.returncode == 0 else "ERROR"
            return Observation(
                status=status,
                stdout=truncate_lines(proc.stdout.strip()),
                stderr=truncate_lines(proc.stderr.strip()),
                exit_code=proc.returncode,
            )

        target_script = self._find_target_from_command(cleaned)
        if target_script is None or not target_script.exists():
            return Observation(
                status="ERROR",
                stderr=f"Cannot execute '{cleaned}': matching source/test file was not found in project sandbox.",
                exit_code=1,
            )

        return LanguageRunner.execute_file(target_script, self.project_dir, timeout_sec=timeout_sec)