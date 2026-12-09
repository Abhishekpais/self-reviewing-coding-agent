import json
import re
from datetime import datetime
from pathlib import Path
from typing import Optional

from core.config import SANDBOX_ROOT, ensure_inside_sandbox
from core.schemas import (
    LearnedRule,
    ReviewReport,
    ReviewerFeedbackItem,
    RuleScope,
    TraceSpan,
    utc_now_iso,
)
from core.tools import RESERVED_PROJECT_DIRS

_STOPWORDS = {
    "a", "an", "the", "is", "are", "to", "in", "on", "of", "for", "and", "or",
    "that", "this", "it", "be", "with", "as", "by", "at", "from", "when",
}

_TASK_SPECIFIC_PHRASES = (
    "in this project",
    "for this project",
    "in this task",
    "for this task",
    "this time",
    "this repo",
    "this app",
    "this workspace",
    "mongodb",
    "postgres",
    "postgresql",
    "mysql",
    "sqlite",
    "redis",
    "dynamodb",
    "firebase",
    "react",
    "angular",
    "vue",
    "django",
    "flask",
    "fastapi",
    "spring boot",
    "express",
)

_UNIVERSAL_PHRASES = (
    "user specified language",
    "user-specified language",
    "requested language",
    "specified language",
    "explicitly requested",
    "programming language",
    "which language",
    "run_terminal_test",
    "workflow_state",
    "false positive",
    "always",
    "never",
    "verify",
    "compile",
    "syntax",
    "edge case",
    "assert",
)


class WorkspaceManager:
    """Manages isolated per-project sandboxes and two-tier persistent Reviewer/Agent memory."""

    def __init__(self, sandbox_root: Path = SANDBOX_ROOT, auto_sync: bool = True) -> None:
        self.sandbox_root = ensure_inside_sandbox(sandbox_root)
        self.sandbox_root.mkdir(parents=True, exist_ok=True)
        self.session_file = ensure_inside_sandbox(self.sandbox_root / "active_session.json")
        self.memory_file = ensure_inside_sandbox(self.sandbox_root / "memory_rules.json")
        if auto_sync:
            self.sync_history_to_memory()

    @staticmethod
    def _slugify(text: str, max_len: int = 28) -> str:
        slug = re.sub(r"[^a-zA-Z0-9]+", "_", text.strip().lower()).strip("_")
        return (slug[:max_len].rstrip("_")) or "task"

    @staticmethod
    def _normalize_tokens(text: str) -> set[str]:
        tokens = re.findall(r"[a-z0-9]+", (text or "").lower())
        return {t for t in tokens if t not in _STOPWORDS}

    @classmethod
    def _is_duplicate_rule(cls, candidate_text: str, existing_text: str) -> bool:
        norm_a = " ".join(sorted(cls._normalize_tokens(candidate_text)))
        norm_b = " ".join(sorted(cls._normalize_tokens(existing_text)))
        if not norm_a or not norm_b:
            return False
        if norm_a == norm_b:
            return True
        tokens_a = cls._normalize_tokens(candidate_text)
        tokens_b = cls._normalize_tokens(existing_text)
        union = tokens_a | tokens_b
        if not union:
            return False
        return (len(tokens_a & tokens_b) / len(union)) >= 0.78

    @staticmethod
    def classify_rule_scope(rule_text: str, context_text: str = "") -> tuple[RuleScope, str]:
        """Classify a learned rule into UNIVERSAL (all tasks) or TASK_SPECIFIC (current project only)."""
        combined = f"{rule_text} {context_text}".lower()

        matched_task = [kw for kw in _TASK_SPECIFIC_PHRASES if kw in combined]
        if matched_task:
            return (
                "TASK_SPECIFIC",
                f"Scoped to this project because it specifies task/stack constraint ({', '.join(matched_task[:2])}).",
            )

        # Narrow single-language pin without general 'user-specified/requested language' phrasing
        if (
            re.search(r"\bonly\s+(?:write|use)\s+in\s+(?:java|python|c\+\+|cpp|c|javascript|go|rust)\b", combined)
            and "user" not in combined
            and "requested" not in combined
            and "specified" not in combined
        ):
            return (
                "TASK_SPECIFIC",
                "Scoped to this project because it pins a single concrete language rather than a general user-intent rule.",
            )

        matched_univ = [kw for kw in _UNIVERSAL_PHRASES if kw in combined]
        if matched_univ:
            return (
                "UNIVERSAL",
                f"Applies across all projects as a general engineering/workflow rule ({', '.join(matched_univ[:2])}).",
            )

        # Default conservative: general behavioral guidance is UNIVERSAL; concrete file/function/variable edits are TASK_SPECIFIC
        if re.search(r"\b(function|method|class|variable|signature|return|file|endpoint|database|use\s+[a-z0-9_]+)\b", combined):
            return (
                "TASK_SPECIFIC",
                "Scoped to this project because it references a project-specific implementation detail.",
            )
        return (
            "UNIVERSAL",
            "Classified as a general behavioral rule applicable to future tasks.",
        )

    def _load_memory_store(self) -> dict:
        if not self.memory_file.exists():
            return {"version": 1, "ingested_sources": [], "rules": []}
        try:
            data = json.loads(self.memory_file.read_text(encoding="utf-8"))
            if not isinstance(data, dict):
                return {"version": 1, "ingested_sources": [], "rules": []}
            data.setdefault("version", 1)
            data.setdefault("ingested_sources", [])
            data.setdefault("rules", [])
            return data
        except Exception:
            return {"version": 1, "ingested_sources": [], "rules": []}

    def _save_memory_store(self, store: dict) -> None:
        self.memory_file.write_text(json.dumps(store, indent=2), encoding="utf-8")

    def add_learned_rule(
        self,
        rule_text: str,
        source_project_id: str,
        scope: Optional[RuleScope] = None,
        rationale: Optional[str] = None,
        source_trace_id: str = "",
        source_type: str = "user_feedback",
        confidence: float = 0.9,
        context_text: str = "",
    ) -> Optional[LearnedRule]:
        """Validate, deduplicate, classify, and persist a learned rule into memory_rules.json."""
        cleaned = (rule_text or "").strip()
        if len(cleaned) < 8 or confidence < 0.70:
            return None

        resolved_scope, auto_rationale = (
            (scope, rationale or f"Explicitly classified as {scope}.")
            if scope in ("UNIVERSAL", "TASK_SPECIFIC")
            else self.classify_rule_scope(cleaned, context_text=context_text)
        )
        final_rationale = (rationale or auto_rationale).strip()

        store = self._load_memory_store()
        existing_rules = [LearnedRule.model_validate(r) for r in store.get("rules", [])]

        for idx, existing in enumerate(existing_rules):
            if not existing.active or existing.scope != resolved_scope:
                continue
            if resolved_scope == "TASK_SPECIFIC" and existing.source_project_id != source_project_id:
                continue
            if self._is_duplicate_rule(cleaned, existing.rule_text):
                existing.confidence = max(existing.confidence, confidence)
                existing.updated_at = utc_now_iso()
                store["rules"][idx] = existing.model_dump()
                self._save_memory_store(store)
                return existing

        rule = LearnedRule(
            rule_id=f"rule_{len(existing_rules) + 1:04d}",
            scope=resolved_scope,
            rule_text=cleaned,
            rationale=final_rationale,
            source_project_id=source_project_id,
            source_trace_id=source_trace_id,
            source_type=source_type,  # type: ignore[arg-type]
            confidence=round(confidence, 2),
        )
        store["rules"].append(rule.model_dump())
        self._save_memory_store(store)
        return rule

    def sync_history_to_memory(self) -> int:
        """Retroactively ingest historical feedback and high-confidence reviews across all projects."""
        store = self._load_memory_store()
        ingested: set[str] = set(store.get("ingested_sources", []))
        added_count = 0

        # 1. Ingest all historical reviewer_lessons.jsonl chronologically by project folder
        for fb_file in sorted(self.sandbox_root.glob("proj_*/feedback/reviewer_lessons.jsonl")):
            ensure_inside_sandbox(fb_file)
            for line in fb_file.read_text(encoding="utf-8").splitlines():
                if not line.strip():
                    continue
                try:
                    item = ReviewerFeedbackItem.model_validate_json(line)
                except Exception:
                    continue
                source_key = f"fb:{item.project_id}:{item.trace_id}:{item.feedback_id}"
                if source_key in ingested:
                    continue
                rule = self.add_learned_rule(
                    rule_text=item.reviewer_self_healing_rule,
                    source_project_id=item.project_id,
                    scope=item.scope,
                    rationale=item.rationale,
                    source_trace_id=item.trace_id,
                    source_type="user_feedback",
                    confidence=0.95,
                    context_text=f"{item.reviewer_original_claim} {item.user_correction}",
                )
                ingested.add(source_key)
                if rule is not None:
                    added_count += 1

        # 2. Distill high-confidence universal lessons from historical review reports
        for rev_file in sorted(self.sandbox_root.glob("proj_*/reviews/review_*.json")):
            ensure_inside_sandbox(rev_file)
            try:
                report = ReviewReport.model_validate_json(rev_file.read_text(encoding="utf-8"))
            except Exception:
                continue
            source_key = f"rev:{report.project_id}:{report.trace_id}:{report.review_id}"
            if source_key in ingested:
                continue
            ingested.add(source_key)
            if not report.passes_confidence_threshold:
                continue
            for mistake in report.mistakes_found:
                desc_lower = mistake.description.lower()
                if mistake.severity in ("CRITICAL", "HIGH"):
                    if "requested" in desc_lower and ("java" in desc_lower or "language" in desc_lower):
                        res = self.add_learned_rule(
                            rule_text="Always strictly write code in the programming language explicitly requested by the user.",
                            source_project_id=report.project_id,
                            scope="UNIVERSAL",
                            rationale="Distilled from historical high-confidence review where requested language was ignored.",
                            source_trace_id=report.trace_id,
                            source_type="review_history",
                            confidence=report.confidence_score,
                        )
                        if res is not None:
                            added_count += 1
                    elif mistake.anti_pattern_code == "SKIPPED_EXECUTION_VERIFICATION":
                        res = self.add_learned_rule(
                            rule_text="Always execute run_terminal_test after writing or modifying code before transitioning to FINISH.",
                            source_project_id=report.project_id,
                            scope="UNIVERSAL",
                            rationale="Distilled from historical review catching skipped test verification.",
                            source_trace_id=report.trace_id,
                            source_type="review_history",
                            confidence=report.confidence_score,
                        )
                        if res is not None:
                            added_count += 1

        # Re-read store because add_learned_rule updates rules on disk
        latest_store = self._load_memory_store()
        latest_store["ingested_sources"] = sorted(ingested)
        self._save_memory_store(latest_store)
        return added_count

    def get_all_rules(self) -> list[LearnedRule]:
        store = self._load_memory_store()
        return [LearnedRule.model_validate(r) for r in store.get("rules", []) if r.get("active", True)]

    def get_applicable_rules(
        self,
        project_id: Optional[str] = None,
    ) -> tuple[list[LearnedRule], list[LearnedRule]]:
        """Return (universal_rules, task_specific_rules_for_project_id_only)."""
        all_rules = self.get_all_rules()
        universal = [r for r in all_rules if r.scope == "UNIVERSAL"]
        task_specific = [
            r for r in all_rules if r.scope == "TASK_SPECIFIC" and project_id and r.source_project_id == project_id
        ]
        return universal, task_specific

    def create_or_load_project(self, name_or_prompt: str, project_id: Optional[str] = None) -> str:
        if not project_id:
            date_prefix = datetime.now().strftime("%Y%m%d_%H%M%S")
            project_id = f"proj_{date_prefix}_{self._slugify(name_or_prompt)}"

        proj_dir = self.get_project_dir(project_id)
        for subfolder in ("src", "tests", "traces", "reviews", "feedback"):
            ensure_inside_sandbox(proj_dir / subfolder).mkdir(parents=True, exist_ok=True)

        meta_file = ensure_inside_sandbox(proj_dir / "metadata.json")
        if not meta_file.exists():
            meta = {
                "project_id": project_id,
                "created_at": utc_now_iso(),
                "initial_prompt": name_or_prompt,
                "traces": [],
            }
            meta_file.write_text(json.dumps(meta, indent=2), encoding="utf-8")

        self.set_active_session(project_id=project_id)
        return project_id

    def get_project_metadata(self, project_id: str) -> dict:
        meta_file = ensure_inside_sandbox(self.get_project_dir(project_id) / "metadata.json")
        if not meta_file.exists():
            return {"project_id": project_id, "initial_prompt": ""}
        return json.loads(meta_file.read_text(encoding="utf-8"))

    def list_projects(self) -> list[dict]:
        """List all ongoing/completed sandbox projects sorted newest first."""
        projects: list[dict] = []
        for proj_dir in sorted(self.sandbox_root.glob("proj_*"), reverse=True):
            if not proj_dir.is_dir():
                continue
            ensure_inside_sandbox(proj_dir)
            meta = self.get_project_metadata(proj_dir.name)
            files = self.list_project_files(proj_dir.name)
            traces = sorted((proj_dir / "traces").glob("trace_*.jsonl")) if (proj_dir / "traces").exists() else []
            projects.append(
                {
                    "project_id": proj_dir.name,
                    "created_at": meta.get("created_at", ""),
                    "initial_prompt": meta.get("initial_prompt", ""),
                    "file_count": len(files),
                    "trace_count": len(traces),
                }
            )
        return projects

    def list_project_files(self, project_id: str) -> list[Path]:
        """List all non-metadata files inside a project workspace."""
        proj_dir = self.get_project_dir(project_id)
        if not proj_dir.exists():
            return []
        files: list[Path] = []
        for path in sorted(proj_dir.rglob("*")):
            if not path.is_file():
                continue
            rel_parts = path.relative_to(proj_dir).parts
            if any(part in RESERVED_PROJECT_DIRS for part in rel_parts):
                continue
            if path.name == "metadata.json":
                continue
            files.append(path)
        return files

    def get_project_dir(self, project_id: str) -> Path:
        safe_id = re.sub(r"[^a-zA-Z0-9_\-]", "_", project_id)
        return ensure_inside_sandbox(self.sandbox_root / safe_id)

    def get_src_dir(self, project_id: str) -> Path:
        src_dir = ensure_inside_sandbox(self.get_project_dir(project_id) / "src")
        src_dir.mkdir(parents=True, exist_ok=True)
        return src_dir

    def set_active_session(self, project_id: str, latest_trace_id: Optional[str] = None) -> None:
        current = self.get_active_session()
        if latest_trace_id is None and current.get("active_project_id") == project_id:
            latest_trace_id = current.get("latest_trace_id")
        payload = {
            "active_project_id": project_id,
            "latest_trace_id": latest_trace_id,
            "updated_at": utc_now_iso(),
        }
        self.session_file.write_text(json.dumps(payload, indent=2), encoding="utf-8")

    def get_active_session(self) -> dict[str, Optional[str]]:
        if not self.session_file.exists():
            return {"active_project_id": None, "latest_trace_id": None}
        return json.loads(self.session_file.read_text(encoding="utf-8"))

    def start_new_trace(self, project_id: str) -> str:
        traces_dir = ensure_inside_sandbox(self.get_project_dir(project_id) / "traces")
        existing = sorted(traces_dir.glob("trace_*.jsonl"))
        trace_id = f"trace_{len(existing) + 1:03d}"
        trace_path = ensure_inside_sandbox(traces_dir / f"{trace_id}.jsonl")
        trace_path.touch(exist_ok=True)
        self.set_active_session(project_id=project_id, latest_trace_id=trace_id)
        return trace_id

    def append_span(self, span: TraceSpan) -> Path:
        traces_dir = ensure_inside_sandbox(self.get_project_dir(span.project_id) / "traces")
        trace_file = ensure_inside_sandbox(traces_dir / f"{span.trace_id}.jsonl")
        with trace_file.open("a", encoding="utf-8") as f:
            f.write(span.model_dump_json() + "\n")
        self.set_active_session(project_id=span.project_id, latest_trace_id=span.trace_id)
        return trace_file

    def load_trace(self, project_id: Optional[str] = None, trace_id: Optional[str] = None) -> list[TraceSpan]:
        session = self.get_active_session()
        project_id = project_id or session.get("active_project_id")
        trace_id = trace_id or session.get("latest_trace_id")
        if not project_id or not trace_id:
            raise ValueError("No active project_id or trace_id found in sandbox/workspaces/active_session.json.")

        trace_file = ensure_inside_sandbox(self.get_project_dir(project_id) / "traces" / f"{trace_id}.jsonl")
        if not trace_file.exists():
            raise FileNotFoundError(f"Trace file not found: {trace_file}")

        spans: list[TraceSpan] = []
        for line in trace_file.read_text(encoding="utf-8").splitlines():
            if line.strip():
                spans.append(TraceSpan.model_validate_json(line))
        return spans

    def save_review(self, review: ReviewReport) -> Path:
        reviews_dir = ensure_inside_sandbox(self.get_project_dir(review.project_id) / "reviews")
        review_file = ensure_inside_sandbox(reviews_dir / f"review_{review.trace_id}.json")
        review_file.write_text(review.model_dump_json(indent=2), encoding="utf-8")
        return review_file

    def append_reviewer_feedback(self, item: ReviewerFeedbackItem) -> Path:
        feedback_dir = ensure_inside_sandbox(self.get_project_dir(item.project_id) / "feedback")
        feedback_dir.mkdir(parents=True, exist_ok=True)
        feedback_file = ensure_inside_sandbox(feedback_dir / "reviewer_lessons.jsonl")

        resolved_scope, auto_rationale = (
            (item.scope, item.rationale or f"Explicitly classified as {item.scope}.")
            if item.scope in ("UNIVERSAL", "TASK_SPECIFIC")
            else self.classify_rule_scope(
                item.reviewer_self_healing_rule,
                context_text=f"{item.reviewer_original_claim} {item.user_correction}",
            )
        )
        item.scope = resolved_scope
        item.rationale = item.rationale or auto_rationale

        with feedback_file.open("a", encoding="utf-8") as f:
            f.write(item.model_dump_json() + "\n")

        store = self._load_memory_store()
        source_key = f"fb:{item.project_id}:{item.trace_id}:{item.feedback_id}"
        ingested = set(store.get("ingested_sources", []))
        ingested.add(source_key)
        store["ingested_sources"] = sorted(ingested)
        self._save_memory_store(store)

        self.add_learned_rule(
            rule_text=item.reviewer_self_healing_rule,
            source_project_id=item.project_id,
            scope=resolved_scope,
            rationale=item.rationale,
            source_trace_id=item.trace_id,
            source_type="user_feedback",
            confidence=0.95,
            context_text=f"{item.reviewer_original_claim} {item.user_correction}",
        )
        return feedback_file

    def load_reviewer_lessons(self, project_id: Optional[str] = None) -> list[ReviewerFeedbackItem]:
        """Return scoped feedback items (all UNIVERSAL + matching project_id TASK_SPECIFIC)."""
        universal, task_specific = self.get_applicable_rules(project_id=project_id)
        items: list[ReviewerFeedbackItem] = []
        for idx, r in enumerate(universal + task_specific, start=1):
            items.append(
                ReviewerFeedbackItem(
                    feedback_id=r.rule_id or f"fb_{idx:03d}",
                    project_id=r.source_project_id,
                    trace_id=r.source_trace_id,
                    timestamp=r.created_at,
                    reviewer_original_claim="",
                    user_correction=r.rationale,
                    reviewer_self_healing_rule=r.rule_text,
                    scope=r.scope,
                    rationale=r.rationale,
                )
            )
        return items