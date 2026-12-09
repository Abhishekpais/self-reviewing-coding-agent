import os
from typing import Optional
from rich.console import Console
from rich.panel import Panel
from rich.prompt import Confirm, Prompt
from rich.table import Table
import typer
from core.llm_client import get_active_provider, set_active_provider

from core.coding_agent import CodingAgent
from core.config import SANDBOX_ROOT, VENV_PYTHON
from core.deterministic_gate import DeterministicGate
from core.memory_manager import WorkspaceManager
from core.reviewer_agent import ReviewerAgent
from core.schemas import ReviewReport, ReviewerFeedbackItem, RuleScope, TraceSpan

app = typer.Typer(help="Self-Healing Coding Agent CLI (Multi-Language TAR Evaluation & Deterministic Gating)")
console = Console()


def _print_trace_table(project_id: str, trace_id: str, spans: list[TraceSpan]) -> None:
    table = Table(title=f"TAR Trajectory | Project: {project_id} | Trace: {trace_id}", show_lines=True)
    table.add_column("Span", style="cyan", no_wrap=True)
    table.add_column("State", style="magenta", no_wrap=True)
    table.add_column("Tool Selected", style="yellow", no_wrap=True)
    table.add_column("Thought", style="white")
    table.add_column("Observation", style="green")

    for s in spans:
        status_tag = "[bold green]SUCCESS[/bold green]" if s.observation.status == "SUCCESS" else "[bold red]ERROR[/bold red]"
        out_preview = (s.observation.stdout or s.observation.stderr or "").strip()
        if len(out_preview) > 140:
            out_preview = out_preview[:140] + "..."
        table.add_row(
            s.span_id,
            s.workflow_state,
            s.tool_selected,
            s.thought,
            f"{status_tag} (exit={s.observation.exit_code})\n{out_preview}",
        )
    console.print(table)


def _print_project_files(wm: WorkspaceManager, project_id: str) -> None:
    proj_dir = wm.get_project_dir(project_id)
    files = wm.list_project_files(project_id)
    if not files:
        console.print("[dim]No files in project workspace yet.[/dim]")
        return
    lines = [f"• {f.relative_to(proj_dir).as_posix()} ({f.stat().st_size} bytes)" for f in files]
    console.print(Panel("\n".join(lines), title=f"Workspace Files ({project_id})", border_style="blue"))


def _print_review_report(report: ReviewReport) -> None:
    gate_badge = "[bold green]PASSES CONFIDENCE GATE[/bold green]" if report.passes_confidence_threshold else "[bold yellow]LOW CONFIDENCE[/bold yellow]"
    header = (
        f"[bold cyan]Project:[/bold cyan] {report.project_id} | "
        f"[bold cyan]Trace:[/bold cyan] {report.trace_id} | "
        f"[bold cyan]Review ID:[/bold cyan] {report.review_id}\n"
        f"[bold]Overall Process Score:[/bold] {report.overall_process_score:.2f} / 1.00 | "
        f"[bold]Confidence Score:[/bold] {report.confidence_score:.2f} ({gate_badge})"
    )
    console.print(Panel(header, title="Reviewer AI Trajectory Evaluation", border_style="cyan"))

    if report.mistakes_found:
        m_table = Table(title="Detected Trajectory & Code Mistakes", show_lines=True)
        m_table.add_column("Span", style="cyan", no_wrap=True)
        m_table.add_column("Category", style="yellow")
        m_table.add_column("Anti-Pattern", style="magenta")
        m_table.add_column("Severity", style="red", no_wrap=True)
        m_table.add_column("Description", style="white")
        for m in report.mistakes_found:
            m_table.add_row(m.span_id, m.category, m.anti_pattern_code, m.severity, m.description)
        console.print(m_table)
    else:
        console.print("[bold green]No trajectory or code mistakes flagged![/bold green]")

    console.print(
        Panel(
            report.recommended_correction_prompt,
            title="Recommended Correction Prompt for Coding Agent",
            border_style="yellow",
        )
    )


def _prompt_rule_scope(allow_skip: bool = False) -> Optional[RuleScope]:
    """Prompt user for UNIVERSAL vs TASK_SPECIFIC vs Auto-classify."""
    if allow_skip:
        raw = Prompt.ask(
            "Save rule scope ([U] Universal / [T] Task-Specific / [A] Auto-classify / [N] Skip)",
            choices=["U", "u", "T", "t", "A", "a", "N", "n"],
            default="A",
        ).upper()
        if raw == "N":
            return None
    else:
        raw = Prompt.ask(
            "Rule scope ([U] Universal for ALL tasks / [T] Task-Specific for this project / [A] Auto-classify)",
            choices=["U", "u", "T", "t", "A", "a"],
            default="A",
        ).upper()

    if raw == "U":
        return "UNIVERSAL"
    if raw == "T":
        return "TASK_SPECIFIC"
    return None


def _execute_gated_self_healing(
    wm: WorkspaceManager,
    project_id: str,
    correction_prompt: Optional[str] = None,
    user_edit_instructions: Optional[str] = None,
    target_filename: Optional[str] = None,
) -> tuple[str, list[TraceSpan], bool]:
    gate = DeterministicGate(workspace_manager=wm)
    console.print("\n[bold cyan]1. Creating deterministic snapshot of project workspace...[/bold cyan]")
    gate.create_snapshot(project_id)

    console.print("[bold cyan]2. Running Target Coding Agent on revision/correction...[/bold cyan]")
    coder = CodingAgent(workspace_manager=wm)
    if user_edit_instructions is not None:
        _, new_trace_id, new_spans = coder.revise_with_user_review(
            project_id=project_id,
            user_edit_instructions=user_edit_instructions,
            default_filename=target_filename or None,
        )
    else:
        _, new_trace_id, new_spans = coder.run_coding_task(
            user_prompt=correction_prompt or "",
            project_id=project_id,
            default_filename=target_filename or None,
        )
    _print_trace_table(project_id, new_trace_id, new_spans)
    _print_project_files(wm, project_id)

    console.print("[bold cyan]3. Running Multi-Language Deterministic Gate (syntax/compile + runtime checks)...[/bold cyan]")
    result = gate.verify_and_gate(project_id)
    style = "green" if result.passed else "red"
    console.print(
        Panel(
            "\n".join([f"[bold]{result.summary}[/bold]"] + result.details),
            title="Deterministic Gate Verdict",
            border_style=style,
        )
    )
    return new_trace_id, new_spans, result.passed


def _interactive_hitl_loop(wm: WorkspaceManager, report: ReviewReport) -> None:
    current_report = report
    while True:
        console.print(
            "\n[bold]Human-in-the-Loop (HITL) Review & Revision Menu:[/bold]\n"
            "  [bold green][A][/bold green] Approve & Auto-Heal (Send Reviewer correction to Coding Agent via Deterministic Gate)\n"
            "  [bold cyan][E][/bold cyan] Edit / Revise Agent Response Based on Your Review (Modify code/language & re-test)\n"
            "  [bold yellow][M][/bold yellow] Teach Reviewer AI Meta-Feedback (Save Universal or Task-Specific rule)\n"
            "  [bold red][R][/bold red] Reject Review as False Positive (Log scoped suppression rule)\n"
            "  [bold white][S][/bold white] Accept Current Output & Exit"
        )
        choice = Prompt.ask(
            "Select action",
            choices=["A", "a", "E", "e", "M", "m", "R", "r", "S", "s"],
            default="S" if not current_report.mistakes_found else "A",
        ).upper()

        if choice == "A":
            new_trace_id, _, _ = _execute_gated_self_healing(
                wm,
                current_report.project_id,
                correction_prompt=current_report.recommended_correction_prompt,
            )
            if Confirm.ask("Run Reviewer AI again on the updated trace?", default=False):
                reviewer = ReviewerAgent(workspace_manager=wm)
                current_report = reviewer.evaluate_latest_trace(
                    project_id=current_report.project_id,
                    trace_id=new_trace_id,
                )
                _print_review_report(current_report)
                continue
            break

        elif choice == "E":
            user_edit = Prompt.ask("Enter your review / edit instructions for the Coding Agent")
            target_file = Prompt.ask(
                "Target filename/path inside project (optional, e.g. Factorial.java or utils/helper.py)",
                default="",
            ).strip()

            save_choice = Prompt.ask(
                "Persist this feedback to Two-Tier Memory? ([U] Universal / [T] Task-Specific / [A] Auto-classify / [N] Don't save)",
                choices=["U", "u", "T", "t", "A", "a", "N", "n"],
                default="A",
            ).upper()
            if save_choice != "N":
                scope_override: Optional[RuleScope] = (
                    "UNIVERSAL" if save_choice == "U" else ("TASK_SPECIFIC" if save_choice == "T" else None)
                )
                saved_rule = wm.add_learned_rule(
                    rule_text=user_edit,
                    source_project_id=current_report.project_id,
                    scope=scope_override,
                    source_trace_id=current_report.trace_id,
                    source_type="user_edit",
                    confidence=0.95,
                )
                if saved_rule:
                    console.print(
                        f"[bold green]Learned [{saved_rule.scope}] rule ({saved_rule.rule_id}):[/bold green] "
                        f"{saved_rule.rule_text}\n[dim]Rationale: {saved_rule.rationale}[/dim]"
                    )

            new_trace_id, _, _ = _execute_gated_self_healing(
                wm,
                current_report.project_id,
                user_edit_instructions=user_edit,
                target_filename=target_file or None,
            )
            if Confirm.ask("Re-evaluate the revised response with Reviewer AI?", default=True):
                reviewer = ReviewerAgent(workspace_manager=wm)
                current_report = reviewer.evaluate_latest_trace(
                    project_id=current_report.project_id,
                    trace_id=new_trace_id,
                )
                _print_review_report(current_report)
                continue
            if not Confirm.ask("Make another edit?", default=False):
                break

        elif choice == "M":
            wrong_claim = Prompt.ask("What did the Reviewer AI get wrong in this review?")
            user_fix = Prompt.ask("What is your corrected assessment / rule?")
            rule = Prompt.ask(
                "State a concise rule the AI must follow on future runs",
                default=user_fix,
            )
            scope = _prompt_rule_scope(allow_skip=False)
            lessons = wm.load_reviewer_lessons(current_report.project_id)
            item = ReviewerFeedbackItem(
                feedback_id=f"fb_{len(lessons) + 1:03d}",
                project_id=current_report.project_id,
                trace_id=current_report.trace_id,
                reviewer_original_claim=wrong_claim,
                user_correction=user_fix,
                reviewer_self_healing_rule=rule,
                scope=scope,
            )
            saved_path = wm.append_reviewer_feedback(item)
            console.print(f"[bold green]Saved [{item.scope}] rule to:[/bold green] {saved_path}")

            if Confirm.ask("Apply a revision to the Coding Agent right now based on this rule?", default=True):
                new_trace_id, _, _ = _execute_gated_self_healing(
                    wm,
                    current_report.project_id,
                    user_edit_instructions=user_fix,
                )
                if Confirm.ask("Re-evaluate the revised trace with Reviewer AI?", default=False):
                    reviewer = ReviewerAgent(workspace_manager=wm)
                    current_report = reviewer.evaluate_latest_trace(
                        project_id=current_report.project_id,
                        trace_id=new_trace_id,
                    )
                    _print_review_report(current_report)
                    continue
            if not Confirm.ask("Continue reviewing?", default=False):
                break

        elif choice == "R":
            reason = Prompt.ask("Briefly state why this review is a false positive so the Reviewer learns")
            scope = _prompt_rule_scope(allow_skip=False)
            lessons = wm.load_reviewer_lessons(current_report.project_id)
            item = ReviewerFeedbackItem(
                feedback_id=f"fb_{len(lessons) + 1:03d}",
                project_id=current_report.project_id,
                trace_id=current_report.trace_id,
                reviewer_original_claim=current_report.recommended_correction_prompt,
                user_correction=f"Rejected as false positive: {reason}",
                reviewer_self_healing_rule=f"NEVER flag as an error when: {reason}",
                scope=scope,
            )
            saved_path = wm.append_reviewer_feedback(item)
            console.print(f"[bold green]Logged [{item.scope}] suppression rule to:[/bold green] {saved_path}")
            break
        else:
            console.print("[dim]Accepted current output and exited.[/dim]")
            break


def _resolve_ongoing_project(wm: WorkspaceManager, project: Optional[str]) -> str:
    if project:
        return project
    projects = wm.list_projects()
    if not projects:
        raise typer.BadParameter("No existing projects found in sandbox/workspaces/. Run `code` or `heal` first.")

    table = Table(title="Ongoing Sandbox Projects", show_lines=True)
    table.add_column("#", style="cyan", no_wrap=True)
    table.add_column("Project ID", style="green")
    table.add_column("Files", style="yellow", no_wrap=True)
    table.add_column("Initial Prompt", style="white")
    for idx, p in enumerate(projects[:10], start=1):
        table.add_row(str(idx), p["project_id"], str(p["file_count"]), (p["initial_prompt"] or "")[:70])
    console.print(table)

    sel = Prompt.ask("Select project number", default="1")
    chosen_idx = max(1, min(len(projects[:10]), int(sel))) - 1
    return projects[chosen_idx]["project_id"]


@app.command()
def code(
    prompt: str = typer.Argument(..., help="Natural language coding task for the Target Coding Agent."),
    project: Optional[str] = typer.Option(None, "--project", "-p", help="Ongoing project_id in sandbox/workspaces/."),
    file: Optional[str] = typer.Option(None, "--file", "-f", help="Optional target filepath inside project (e.g., Factorial.java, utils/helper.py)."),
    max_steps: int = typer.Option(6, "--max-steps", help="Maximum TAR steps."),
    provider: Optional[str] = typer.Option(None, "--provider", help="LLM backend: 'gemma' or 'gemini'."),
) -> None:
    """Run the Target Coding Agent inside the sandbox (new or ongoing project) and record its TAR trajectory."""
    wm = WorkspaceManager()
    select_model_provider(provider)
    coder = CodingAgent(workspace_manager=wm)
    mode_note = f"Continuing project: {project}" if project else "Creating new isolated project"
    console.print(
        Panel(
            f"[bold]Task:[/bold] {prompt}\n[dim]{mode_note} | Sandbox: {SANDBOX_ROOT} | Python: {VENV_PYTHON}[/dim]",
            title="Target Coding Agent",
            border_style="green",
        )
    )
    project_id, trace_id, spans = coder.run_coding_task(
        user_prompt=prompt,
        project_id=project,
        default_filename=file,
        max_steps=max_steps,
    )
    _print_trace_table(project_id, trace_id, spans)
    _print_project_files(wm, project_id)


@app.command("add-file")
def add_file(
    prompt: str = typer.Argument(..., help="What code & tests to write inside the new file."),
    project: Optional[str] = typer.Option(None, "--project", "-p", help="Ongoing project_id (interactive picker if omitted)."),
    file: Optional[str] = typer.Option(None, "--file", "-f", help="Relative path for the new file (e.g., utils/MathHelper.java, tests/test_math.py)."),
    max_steps: int = typer.Option(6, "--max-steps", help="Maximum TAR steps."),
    provider: Optional[str] = typer.Option(None, "--provider", help="LLM backend: 'gemma' or 'gemini'."),
) -> None:
    """Create a brand-new file inside an ongoing project, write code & tests, and verify without overwriting older files."""
    wm = WorkspaceManager()
    target_project = _resolve_ongoing_project(wm, project)
    target_file = file or Prompt.ask("New relative filepath inside project (e.g., utils/Helper.java or tests/test_new.py)")
    select_model_provider(provider)

    full_prompt = (
        f"Create a NEW file at '{target_file}' inside this ongoing project '{target_project}' "
        f"(do NOT overwrite or delete existing project files unless explicitly needed for imports/wiring).\n"
        f"Task for '{target_file}': {prompt}\n"
        "Write complete runnable/testable code and verify it with `run_terminal_test`."
    )
    gate = DeterministicGate(workspace_manager=wm)
    gate.create_snapshot(target_project)

    coder = CodingAgent(workspace_manager=wm)
    _, trace_id, spans = coder.run_coding_task(
        user_prompt=full_prompt,
        project_id=target_project,
        default_filename=target_file,
        max_steps=max_steps,
    )
    _print_trace_table(target_project, trace_id, spans)
    _print_project_files(wm, target_project)

    result = gate.verify_and_gate(target_project)
    style = "green" if result.passed else "red"
    console.print(Panel("\n".join([f"[bold]{result.summary}[/bold]"] + result.details), title="Deterministic Gate Verdict", border_style=style))


@app.command()
def review(
    project: Optional[str] = typer.Option(None, "--project", "-p", help="Project ID to review (defaults to active session)."),
    trace: Optional[str] = typer.Option(None, "--trace", "-t", help="Trace ID to review (defaults to latest trace)."),
    provider: Optional[str] = typer.Option(None, "--provider", help="LLM backend: 'gemma' or 'gemini'."),
) -> None:
    """Evaluate the latest TAR trajectory with Reviewer AI and launch the interactive HITL Edit/Heal loop."""
    wm = WorkspaceManager()
    select_model_provider(provider)
    reviewer = ReviewerAgent(workspace_manager=wm)
    report = reviewer.evaluate_latest_trace(project_id=project, trace_id=trace)
    _print_project_files(wm, report.project_id)
    _print_review_report(report)
    _interactive_hitl_loop(wm, report)


def select_model_provider(provider: Optional[str] = None) -> str:
    """Select active LLM provider via --provider flag or an interactive 2-option selector."""
    gemini_model = os.getenv("GEMINI_MODEL", "gemini-3.1-flash-lite")
    if provider:
        set_active_provider(provider)
        active = get_active_provider()
        label = f"Gemini Flash ({gemini_model})" if active == "gemini" else "Gemma (Ollama)"
        console.print(f"[bold cyan]Active Model:[/bold cyan] {label}\n")
        return active

    default_choice = "2" if get_active_provider() == "gemini" else "1"
    console.print(
        Panel(
            "[bold cyan]Select LLM Model for this Run[/bold cyan]\n\n"
            "  [bold green][1][/bold green] Gemma (Ollama via Colab)\n"
            f"  [bold yellow][2][/bold yellow] Gemini Flash ({gemini_model} API)",
            title="Model Selection",
            border_style="cyan",
        )
    )
    choice = Prompt.ask("Choose model", choices=["1", "2"], default=default_choice)

    if choice == "2":
        set_active_provider("gemini")
        console.print(f"[bold yellow]Active Model:[/bold yellow] Gemini Flash ({gemini_model} API)\n")
        return "gemini"

    set_active_provider("gemma")
    console.print("[bold green]Active Model:[/bold green] Gemma (Ollama)\n")
    return "gemma"


@app.command()
def heal(
    prompt: str = typer.Argument(..., help="Natural language coding task for closed-loop Code -> Review -> Self-Heal."),
    project: Optional[str] = typer.Option(None, "--project", "-p", help="Optional ongoing project_id."),
    file: Optional[str] = typer.Option(None, "--file", "-f", help="Optional target filepath inside project (e.g., Factorial.java, main.py)."),
    provider: Optional[str] = typer.Option(None, "--provider", help="LLM backend: 'gemma' or 'gemini'."),
) -> None:
    """Run the complete closed-loop pipeline: Code -> Trace -> Review -> Interactive Edit/Heal Gate."""
    wm = WorkspaceManager()
    select_model_provider(provider)
    coder = CodingAgent(workspace_manager=wm)
    console.print(Panel(f"[bold]Closed-Loop Self-Healing Task:[/bold] {prompt}", border_style="magenta"))

    project_id, trace_id, spans = coder.run_coding_task(
        user_prompt=prompt,
        project_id=project,
        default_filename=file,
    )
    _print_trace_table(project_id, trace_id, spans)
    _print_project_files(wm, project_id)

    reviewer = ReviewerAgent(workspace_manager=wm)
    report = reviewer.evaluate_latest_trace(project_id=project_id, trace_id=trace_id)
    _print_review_report(report)
    _interactive_hitl_loop(wm, report)


@app.command()
def rules(
    project: Optional[str] = typer.Option(None, "--project", "-p", help="Filter Task-Specific rules to a project_id (defaults to active project)."),
) -> None:
    """Inspect active Universal vs. Task-Specific learned rules in Two-Tier Persistent Memory."""
    wm = WorkspaceManager()
    session = wm.get_active_session()
    target_project = project or session.get("active_project_id")
    universal, task_specific = wm.get_applicable_rules(project_id=target_project)
    all_task = [r for r in wm.get_all_rules() if r.scope == "TASK_SPECIFIC"]

    u_table = Table(title="Universal Rules (Applied to ALL Projects & Tasks)", show_lines=True)
    u_table.add_column("ID", style="cyan", no_wrap=True)
    u_table.add_column("Conf", style="green", no_wrap=True)
    u_table.add_column("Source Project", style="magenta")
    u_table.add_column("Rule", style="white")
    u_table.add_column("Rationale", style="dim")
    for r in universal:
        u_table.add_row(r.rule_id, f"{r.confidence:.2f}", r.source_project_id, r.rule_text, r.rationale)
    console.print(u_table if universal else "[dim]No Universal rules recorded yet.[/dim]")

    shown_task = task_specific if project else all_task
    t_title = f"Task-Specific Rules (Project: {project})" if project else f"Task-Specific Rules (Isolated Per Project | Active: {target_project})"
    t_table = Table(title=t_title, show_lines=True)
    t_table.add_column("ID", style="cyan", no_wrap=True)
    t_table.add_column("Conf", style="green", no_wrap=True)
    t_table.add_column("Scoped Project", style="yellow")
    t_table.add_column("Rule", style="white")
    t_table.add_column("Rationale", style="dim")
    for r in shown_task:
        t_table.add_row(r.rule_id, f"{r.confidence:.2f}", r.source_project_id, r.rule_text, r.rationale)
    console.print(t_table if shown_task else "[dim]No Task-Specific rules recorded.[/dim]")


@app.command()
def projects() -> None:
    """List all ongoing/saved projects in sandbox/workspaces/."""
    wm = WorkspaceManager()
    items = wm.list_projects()
    if not items:
        console.print("[dim]No projects in sandbox/workspaces/ yet.[/dim]")
        return
    table = Table(title="Sandbox Projects", show_lines=True)
    table.add_column("Project ID", style="green")
    table.add_column("Files", style="yellow", no_wrap=True)
    table.add_column("Traces", style="cyan", no_wrap=True)
    table.add_column("Initial Prompt", style="white")
    for p in items:
        table.add_row(p["project_id"], str(p["file_count"]), str(p["trace_count"]), (p["initial_prompt"] or "")[:80])
    console.print(table)


@app.command()
def status() -> None:
    """Display active sandbox session, projects, and two-tier learned rules summary."""
    wm = WorkspaceManager()
    session = wm.get_active_session()
    active_proj = session.get("active_project_id")
    universal, task_specific = wm.get_applicable_rules(project_id=active_proj)
    console.print(
        Panel(
            f"[bold cyan]Sandbox Root:[/bold cyan] {SANDBOX_ROOT}\n"
            f"[bold cyan]Active .venv Python:[/bold cyan] {VENV_PYTHON}\n"
            f"[bold cyan]Active Project ID:[/bold cyan] {active_proj}\n"
            f"[bold cyan]Latest Trace ID:[/bold cyan] {session.get('latest_trace_id')}\n"
            f"[bold cyan]Universal Rules:[/bold cyan] {len(universal)}\n"
            f"[bold cyan]Task-Specific Rules (Active Project):[/bold cyan] {len(task_specific)}",
            title="Self-Healing Coding Agent Status",
            border_style="green",
        )
    )


if __name__ == "__main__":
    app()