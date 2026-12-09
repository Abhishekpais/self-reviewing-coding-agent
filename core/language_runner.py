import ast
import os
import py_compile
import re
import shutil
import subprocess
from pathlib import Path
from typing import Optional

from core.config import VENV_PYTHON
from core.schemas import Observation

EXTENSION_TO_LANGUAGE: dict[str, str] = {
    ".py": "python",
    ".java": "java",
    ".c": "c",
    ".cpp": "cpp",
    ".cc": "cpp",
    ".cxx": "cpp",
    ".js": "javascript",
    ".mjs": "javascript",
    ".cjs": "javascript",
    ".ts": "typescript",
    ".go": "go",
    ".rs": "rust",
}

LANGUAGE_TO_EXTENSION: dict[str, str] = {
    "python": ".py",
    "java": ".java",
    "c": ".c",
    "cpp": ".cpp",
    "javascript": ".js",
    "typescript": ".ts",
    "go": ".go",
    "rust": ".rs",
}

SUPPORTED_CODE_EXTENSIONS: tuple[str, ...] = tuple(EXTENSION_TO_LANGUAGE.keys())

_LANGUAGE_PATTERNS: list[tuple[str, str]] = [
    ("javascript", r"\b(javascript|node\.?js|ecmascript)\b"),
    ("typescript", r"\b(typescript)\b"),
    ("cpp", r"(?:c\+\+|cpp|\bcpp\b)"),
    ("java", r"\bjava\b"),
    ("rust", r"\brust\b"),
    ("go", r"\b(golang|go\s+language|in\s+go)\b"),
    ("c", r"\b(?:in\s+c|c\s+language|c\s+program|c\s+code|\.c\b)\b"),
    ("python", r"\b(python|pytest)\b"),
]

_PUBLIC_JAVA_TYPE_RE = re.compile(
    r"\bpublic\s+(?:final\s+|abstract\s+)?(?:class|interface|enum|record)\s+([A-Za-z_][A-Za-z0-9_]*)"
)
_ANY_JAVA_TYPE_RE = re.compile(
    r"\b(?:class|interface|enum|record)\s+([A-Za-z_][A-Za-z0-9_]*)"
)
_JAVA_PACKAGE_RE = re.compile(r"^\s*package\s+([A-Za-z_][A-Za-z0-9_.]*)\s*;", re.MULTILINE)
_JAVA_MAIN_RE = re.compile(r"\bpublic\s+static\s+void\s+main\s*\(")
_C_MAIN_RE = re.compile(r"\bint\s+main\s*\(")


def truncate_lines(text: str, max_lines: int = 100) -> str:
    """Cap tool output at 100 lines (SWE-agent ACI pattern) to protect LLM context."""
    lines = text.splitlines()
    if len(lines) <= max_lines:
        return text
    kept = "\n".join(lines[:max_lines])
    return f"{kept}\n... [TRUNCATED {len(lines) - max_lines} ADDITIONAL LINES]"


class LanguageRunner:
    """Multi-language detection, compilation/syntax validation, symbol inspection, and execution."""

    @staticmethod
    def detect_language_from_path(path: Path) -> str:
        return EXTENSION_TO_LANGUAGE.get(path.suffix.lower(), "unknown")

    @staticmethod
    def detect_language_from_prompt(prompt: str, default: str = "python") -> str:
        lower = (prompt or "").lower()
        # Check explicit file extensions first (e.g., Factorial.java, main.cpp)
        for ext, lang in EXTENSION_TO_LANGUAGE.items():
            if re.search(rf"\b[A-Za-z0-9_-]+{re.escape(ext)}\b", lower):
                return lang
        for lang, pattern in _LANGUAGE_PATTERNS:
            if re.search(pattern, lower):
                return lang
        return default

    @staticmethod
    def is_supported_code_file(path: Path) -> bool:
        return path.suffix.lower() in EXTENSION_TO_LANGUAGE

    @staticmethod
    def resolve_java_target_path(target: Path, code_content: str) -> Path:
        """Align a .java filename with its declared public class name so javac succeeds."""
        if target.suffix.lower() != ".java":
            return target
        match = _PUBLIC_JAVA_TYPE_RE.search(code_content)
        if match:
            class_name = match.group(1)
            if target.stem != class_name:
                return target.with_name(f"{class_name}.java")
        return target

    @staticmethod
    def generate_default_filename(
        prompt: str,
        target_dir: Path,
        language: Optional[str] = None,
    ) -> str:
        """Generate a clean language-appropriate filename when none was provided."""
        lang = language or LanguageRunner.detect_language_from_prompt(prompt)
        ext = LANGUAGE_TO_EXTENSION.get(lang, ".py")
        stop_words = {
            "write", "create", "build", "make", "a", "an", "the", "python",
            "java", "c", "cpp", "javascript", "node", "go", "rust",
            "program", "script", "code", "to", "for", "in", "using", "calculate",
        }
        words = [w for w in re.findall(r"[a-zA-Z0-9]+", (prompt or "").lower()) if w not in stop_words]

        if lang == "java":
            pascal = "".join(w.capitalize() for w in words[:2]) or "Solution"
            if pascal[0].isdigit():
                pascal = f"Task{pascal}"
            candidate = f"{pascal}{ext}"
            if not (target_dir / candidate).exists():
                return candidate
            idx = 2
            while (target_dir / f"{pascal}{idx}{ext}").exists():
                idx += 1
            return f"{pascal}{idx}{ext}"

        slug = "_".join(words[:3]) if words else "solution"
        existing = list(target_dir.glob(f"task_{slug}_*{ext}"))
        return f"task_{slug}_{len(existing) + 1:02d}{ext}"

    @staticmethod
    def check_toolchain(language: str) -> tuple[bool, str]:
        """Verify required compiler/runtime binaries are installed on PATH."""
        required_bins: dict[str, tuple[str, ...]] = {
            "python": (),
            "java": ("javac", "java"),
            "c": ("gcc",),
            "cpp": ("g++",),
            "javascript": ("node",),
            "typescript": ("node",),
            "go": ("go",),
            "rust": ("rustc",),
        }
        if language not in required_bins:
            return False, f"Unsupported language '{language}' for execution."

        if language == "python":
            return True, VENV_PYTHON

        missing = [tool for tool in required_bins[language] if shutil.which(tool) is None]
        if missing:
            missing_str = ", ".join(missing)
            return (
                False,
                f"Missing required compiler/runtime on PATH for {language}: {missing_str}. "
                f"Install {missing_str} and add it to PATH to compile/run {language} code.",
            )
        return True, ", ".join(shutil.which(t) or t for t in required_bins[language])

    @staticmethod
    def _build_env(src_dir: Path) -> dict[str, str]:
        env = os.environ.copy()
        env["PYTHONPATH"] = str(src_dir)
        env["PYTHONDONTWRITEBYTECODE"] = "1"
        return env

    @staticmethod
    def _collect_java_sources(target: Path, project_dir: Path) -> list[Path]:
        sources: list[Path] = []
        for folder in (project_dir / "src", project_dir / "tests"):
            if folder.exists():
                sources.extend(sorted(folder.rglob("*.java")))
        if target not in sources and target.exists():
            sources.append(target)
        # Deduplicate while preserving order
        seen: set[Path] = set()
        unique: list[Path] = []
        for s in sources:
            resolved = s.resolve()
            if resolved not in seen:
                seen.add(resolved)
                unique.append(s)
        return unique

    @staticmethod
    def _extract_java_fqcn(target: Path, source: str) -> str:
        pkg_match = _JAVA_PACKAGE_RE.search(source)
        pub_match = _PUBLIC_JAVA_TYPE_RE.search(source)
        any_match = _ANY_JAVA_TYPE_RE.search(source)
        cls_name = (pub_match or any_match).group(1) if (pub_match or any_match) else target.stem
        if pkg_match:
            return f"{pkg_match.group(1)}.{cls_name}"
        return cls_name

    @classmethod
    def validate_syntax_or_compile(cls, target: Path, project_dir: Path) -> Observation:
        """Validate syntax or compile the target file in its native language."""
        lang = cls.detect_language_from_path(target)
        ok, tool_info = cls.check_toolchain(lang)
        if not ok:
            return Observation(status="ERROR", stderr=tool_info, exit_code=127)

        src_dir = project_dir / "src"
        env = cls._build_env(src_dir)
        build_dir = project_dir / ".build" / lang
        build_dir.mkdir(parents=True, exist_ok=True)

        if lang == "python":
            try:
                source = target.read_text(encoding="utf-8")
                ast.parse(source, filename=target.name)
                py_compile.compile(str(target), doraise=True)
                return Observation(
                    status="SUCCESS",
                    stdout=f"Verified Python syntax & AST for {target.relative_to(project_dir)}.",
                    exit_code=0,
                )
            except (SyntaxError, py_compile.PyCompileError) as err:
                return Observation(status="ERROR", stderr=truncate_lines(str(err)), exit_code=1)

        if lang == "java":
            java_files = cls._collect_java_sources(target, project_dir)
            cmd = ["javac", "-d", str(build_dir), *[str(p) for p in java_files]]
            try:
                proc = subprocess.run(cmd, cwd=str(project_dir), env=env, capture_output=True, text=True, timeout=25)
            except subprocess.TimeoutExpired:
                return Observation(status="ERROR", stderr="javac compilation timed out after 25s.", exit_code=124)
            if proc.returncode != 0:
                return Observation(
                    status="ERROR",
                    stdout=f"Wrote {target.name}, but javac compilation FAILED.",
                    stderr=truncate_lines((proc.stderr or proc.stdout).strip()),
                    exit_code=proc.returncode,
                )
            return Observation(
                status="SUCCESS",
                stdout=f"Compiled {target.relative_to(project_dir)} cleanly with javac.",
                exit_code=0,
            )

        if lang in ("c", "cpp"):
            compiler = "gcc" if lang == "c" else "g++"
            source = target.read_text(encoding="utf-8")
            has_main = bool(_C_MAIN_RE.search(source))
            if has_main:
                exe_ext = ".exe" if os.name == "nt" else ""
                out_bin = build_dir / f"{target.stem}{exe_ext}"
                cmd = [compiler, "-Wall", "-Wextra", str(target), "-o", str(out_bin)]
            else:
                out_obj = build_dir / f"{target.stem}.o"
                cmd = [compiler, "-Wall", "-Wextra", "-c", str(target), "-o", str(out_obj)]
            proc = subprocess.run(cmd, cwd=str(target.parent), env=env, capture_output=True, text=True, timeout=25)
            if proc.returncode != 0:
                return Observation(
                    status="ERROR",
                    stdout=f"Wrote {target.name}, but {compiler} compilation FAILED.",
                    stderr=truncate_lines((proc.stderr or proc.stdout).strip()),
                    exit_code=proc.returncode,
                )
            return Observation(
                status="SUCCESS",
                stdout=f"Compiled {target.relative_to(project_dir)} cleanly with {compiler}.",
                exit_code=0,
            )

        if lang == "javascript":
            proc = subprocess.run(
                ["node", "--check", str(target)],
                cwd=str(target.parent),
                env=env,
                capture_output=True,
                text=True,
                timeout=15,
            )
            if proc.returncode != 0:
                return Observation(
                    status="ERROR",
                    stdout=f"Wrote {target.name}, but node syntax check FAILED.",
                    stderr=truncate_lines((proc.stderr or proc.stdout).strip()),
                    exit_code=proc.returncode,
                )
            return Observation(
                status="SUCCESS",
                stdout=f"Verified JavaScript syntax for {target.relative_to(project_dir)} with node --check.",
                exit_code=0,
            )

        if lang == "go":
            proc = subprocess.run(
                ["go", "vet", str(target)],
                cwd=str(target.parent),
                env=env,
                capture_output=True,
                text=True,
                timeout=25,
            )
            if proc.returncode != 0:
                return Observation(
                    status="ERROR",
                    stderr=truncate_lines((proc.stderr or proc.stdout).strip()),
                    exit_code=proc.returncode,
                )
            return Observation(status="SUCCESS", stdout=f"Verified Go code with go vet.", exit_code=0)

        if lang == "rust":
            exe_ext = ".exe" if os.name == "nt" else ""
            out_bin = build_dir / f"{target.stem}{exe_ext}"
            proc = subprocess.run(
                ["rustc", str(target), "-o", str(out_bin)],
                cwd=str(target.parent),
                env=env,
                capture_output=True,
                text=True,
                timeout=30,
            )
            if proc.returncode != 0:
                return Observation(
                    status="ERROR",
                    stderr=truncate_lines((proc.stderr or proc.stdout).strip()),
                    exit_code=proc.returncode,
                )
            return Observation(status="SUCCESS", stdout=f"Compiled Rust code with rustc.", exit_code=0)

        return Observation(
            status="SUCCESS",
            stdout=f"Saved {target.relative_to(project_dir)} (no native compiler registered for '{target.suffix}').",
            exit_code=0,
        )

    @classmethod
    def execute_file(cls, target: Path, project_dir: Path, timeout_sec: int = 15) -> Observation:
        """Compile (if needed) and execute the target file in its native language runtime."""
        if not target.exists():
            return Observation(status="ERROR", stderr=f"File '{target}' does not exist.", exit_code=1)

        lang = cls.detect_language_from_path(target)
        ok, tool_info = cls.check_toolchain(lang)
        if not ok:
            return Observation(status="ERROR", stderr=tool_info, exit_code=127)

        src_dir = project_dir / "src"
        env = cls._build_env(src_dir)
        build_dir = project_dir / ".build" / lang
        build_dir.mkdir(parents=True, exist_ok=True)
        bounded_timeout = min(max(timeout_sec, 1), 30)

        try:
            if lang == "python":
                cmd = [VENV_PYTHON, str(target)]
                cwd = str(target.parent)
            elif lang == "java":
                compile_obs = cls.validate_syntax_or_compile(target, project_dir)
                if compile_obs.status == "ERROR":
                    return compile_obs
                source = target.read_text(encoding="utf-8")
                if not _JAVA_MAIN_RE.search(source):
                    return Observation(
                        status="SUCCESS",
                        stdout=f"Compiled {target.name} cleanly (library/helper class with no main() entrypoint).",
                        exit_code=0,
                    )
                fqcn = cls._extract_java_fqcn(target, source)
                cmd = ["java", "-ea", "-cp", str(build_dir), fqcn]
                cwd = str(project_dir)
            elif lang in ("c", "cpp"):
                compile_obs = cls.validate_syntax_or_compile(target, project_dir)
                if compile_obs.status == "ERROR":
                    return compile_obs
                source = target.read_text(encoding="utf-8")
                if not _C_MAIN_RE.search(source):
                    return Observation(
                        status="SUCCESS",
                        stdout=f"Compiled {target.name} cleanly (helper module with no main() entrypoint).",
                        exit_code=0,
                    )
                exe_ext = ".exe" if os.name == "nt" else ""
                out_bin = build_dir / f"{target.stem}{exe_ext}"
                cmd = [str(out_bin)]
                cwd = str(target.parent)
            elif lang == "javascript":
                cmd = ["node", str(target)]
                cwd = str(target.parent)
            elif lang == "typescript":
                ts_node = shutil.which("ts-node")
                if ts_node:
                    cmd = [ts_node, str(target)]
                else:
                    return Observation(
                        status="ERROR",
                        stderr="TypeScript execution requires ts-node on PATH.",
                        exit_code=127,
                    )
                cwd = str(target.parent)
            elif lang == "go":
                cmd = ["go", "run", str(target)]
                cwd = str(target.parent)
            elif lang == "rust":
                compile_obs = cls.validate_syntax_or_compile(target, project_dir)
                if compile_obs.status == "ERROR":
                    return compile_obs
                exe_ext = ".exe" if os.name == "nt" else ""
                cmd = [str(build_dir / f"{target.stem}{exe_ext}")]
                cwd = str(target.parent)
            else:
                return Observation(
                    status="ERROR",
                    stderr=f"No execution runner configured for file '{target.name}'.",
                    exit_code=1,
                )

            proc = subprocess.run(
                cmd,
                cwd=cwd,
                env=env,
                capture_output=True,
                text=True,
                timeout=bounded_timeout,
            )
            status = "SUCCESS" if proc.returncode == 0 else "ERROR"
            return Observation(
                status=status,
                stdout=truncate_lines(proc.stdout.strip()),
                stderr=truncate_lines(proc.stderr.strip()),
                exit_code=proc.returncode,
            )
        except subprocess.TimeoutExpired:
            return Observation(
                status="ERROR",
                stderr=f"Execution timed out after {bounded_timeout}s inside sandbox (possible infinite loop).",
                exit_code=124,
            )

    @classmethod
    def inspect_symbols(cls, target: Path) -> Observation:
        """Extract classes/functions/methods for Python (AST) and other languages (structural scan)."""
        if not target.exists():
            return Observation(status="ERROR", stderr=f"File '{target}' does not exist.", exit_code=1)

        source = target.read_text(encoding="utf-8")
        lang = cls.detect_language_from_path(target)
        if lang == "python":
            try:
                tree = ast.parse(source, filename=target.name)
            except SyntaxError as exc:
                return Observation(status="ERROR", stderr=f"SyntaxError: {exc}", exit_code=1)
            symbols: list[str] = []
            for node in ast.walk(tree):
                if isinstance(node, ast.ClassDef):
                    symbols.append(f"Class '{node.name}' (lines {node.lineno}-{getattr(node, 'end_lineno', node.lineno)})")
                elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    args = [a.arg for a in node.args.args]
                    symbols.append(
                        f"Function '{node.name}({', '.join(args)})' (lines {node.lineno}-{getattr(node, 'end_lineno', node.lineno)})"
                    )
            summary = "\n".join(symbols) if symbols else "No top-level classes or functions defined."
            return Observation(status="SUCCESS", stdout=truncate_lines(summary), exit_code=0)

        # Generic structural symbol scanner for Java, C/C++, JS/TS, Go, Rust
        patterns = [
            ("Class/Type", re.compile(r"^\s*(?:public\s+|private\s+|protected\s+|export\s+)?(?:abstract\s+|final\s+)?(?:class|interface|enum|record|struct|type)\s+([A-Za-z_][A-Za-z0-9_]*)")),
            ("Function/Method", re.compile(r"^\s*(?:export\s+)?(?:async\s+)?(?:function\s+([A-Za-z_][A-Za-z0-9_]*)\s*\(|func\s+(?:\([^)]+\)\s*)?([A-Za-z_][A-Za-z0-9_]*)\s*\(|fn\s+([A-Za-z_][A-Za-z0-9_]*)\s*\(|(?:public|private|protected|static|final|inline|virtual|const|\s)+[A-Za-z0-9_<>\[\]*&:]+\s+([A-Za-z_][A-Za-z0-9_]*)\s*\([^;]*\)\s*\{?)")),
        ]
        found: list[str] = []
        for lineno, line in enumerate(source.splitlines(), start=1):
            for kind, pat in patterns:
                m = pat.search(line)
                if m:
                    name = next((g for g in m.groups() if g), None)
                    if name and name not in ("if", "for", "while", "switch", "catch"):
                        found.append(f"{kind} '{name}' (line {lineno})")
                        break
        summary = "\n".join(found) if found else f"No top-level symbols detected in {target.name} ({lang})."
        return Observation(status="SUCCESS", stdout=truncate_lines(summary), exit_code=0)
