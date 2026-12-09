from typing import Literal, Optional
from pydantic import BaseModel, Field

from core.llm_client import OllamaColabClient
from core.memory_manager import WorkspaceManager
from core.schemas import Observation, TraceSpan
from core.tools import ToolRegistry


class ToolArgumentsSchema(BaseModel):
    """Explicit tool arguments schema so structured JSON decoding never drops fields."""
    filepath: Optional[str] = Field(
        default=None,
        description=(
            "Target relative filepath inside the project sandbox in the requested language "
            "(e.g., 'Factorial.java', 'main.cpp', 'app.js', 'utils/helper.py', 'tests/TestMain.java'). "
            "Leave null to auto-generate."
        ),
    )
    code_content: Optional[str] = Field(
        default=None,
        description="Complete valid source code in the user-requested language when calling write_code_file.",
    )
    search_block: Optional[str] = Field(
        default=None,
        description="Exact lines to search for when calling patch_code_file.",
    )
    replace_block: Optional[str] = Field(
        default=None,
        description="Replacement lines when calling patch_code_file.",
    )
    command_or_filepath: Optional[str] = Field(
        default=None,
        description=(
            "Target filename/path (e.g., 'Factorial.java', 'main.cpp', 'app.js', 'solution.py') "
            "or 'pytest' when calling run_terminal_test."
        ),
    )
    start_line: Optional[int] = Field(default=1, description="Start line for read_code_file.")
    end_line: Optional[int] = Field(default=100, description="End line for read_code_file.")


class AgentStepResponse(BaseModel):
    workflow_state: Literal["PLAN", "WRITE", "EXECUTE", "VERIFY", "FINISH"]
    thought: str = Field(
        description="Clear reasoning explaining why you chose this workflow_state and tool."
    )
    tool_selected: Literal[
        "write_code_file",
        "patch_code_file",
        "read_code_file",
        "inspect_ast_symbols",
        "run_terminal_test",
        "list_project_files",
        "finish_task",
    ]
    tool_arguments: ToolArgumentsSchema = Field(default_factory=ToolArgumentsSchema)
    final_summary: Optional[str] = Field(
        default=None,
        description="Populate when workflow_state is FINISH to summarize the verified solution.",
    )


CODING_AGENT_SYSTEM_PROMPT = """You are an autonomous Multi-Language Software Engineering Coding Agent running inside an isolated project sandbox.
You solve coding tasks step-by-step using a strict Thought-Action-Result (TAR) loop.

{tools_prompt}

{memory_rules_block}

MANDATORY WORKFLOW RULES:
1. STRICT LANGUAGE ADHERENCE: Always write code in the EXACT programming language requested by the user (Python, Java, C, C++, JavaScript, Go, Rust, etc.). NEVER substitute Python when another language is requested—this sandbox natively compiles and executes multiple languages (`javac`/`java`, `gcc`, `g++`, `node`, `python`, `go`, `rustc`).
2. LANGUAGE-SPECIFIC CONVENTIONS:
   - Java: Ensure the filename matches the `public class` name (e.g., `public class Factorial` -> `Factorial.java`) and include `public static void main(String[] args)` with verification output/checks.
   - C/C++: Include `int main(void)` or `int main()` with `assert`/verification output.
   - JavaScript: Write runnable Node.js code with `assert` / `console.log` checks.
   - Python: Include `if __name__ == "__main__":` with `print(...)` and `assert` statements.
3. ONGOING PROJECTS & NEW FILES: Preserve existing project files unless asked to modify them. You may create new files in nested paths (e.g., `utils/Helper.java`, `tests/test_app.py`) when requested.
4. STATE PROGRESSION: Follow `PLAN -> WRITE -> EXECUTE -> VERIFY -> FINISH`. Use `workflow_state = "WRITE"` when calling `write_code_file` or `patch_code_file`.
5. MANDATORY TEST VERIFICATION: After calling `write_code_file` or `patch_code_file`, you MUST call `run_terminal_test` in the next step to compile/execute the file and verify `exit_code == 0` before transitioning to `FINISH`.
6. SELF-CORRECTION ON ERROR: If `run_terminal_test` or `write_code_file` returns an `ERROR`, inspect and fix the code using `write_code_file` or `patch_code_file`, then re-run `run_terminal_test`.
7. COMPLETION: Only set `workflow_state = "FINISH"` and `tool_selected = "finish_task"` AFTER `run_terminal_test` succeeds with `exit_code == 0`.
"""


class CodingAgent:
    """Target Coding Agent that executes multi-language tasks in the sandbox and logs TAR trace spans."""

    def __init__(
        self,
        workspace_manager: Optional[WorkspaceManager] = None,
        llm_client: Optional[OllamaColabClient] = None,
    ) -> None:
        self.wm = workspace_manager or WorkspaceManager()
        self.llm = llm_client or OllamaColabClient()

    def _get_existing_sandbox_context(self, project_id: str) -> str:
        """Include all existing project files across src/, tests/, and subdirs."""
        proj_dir = self.wm.get_project_dir(project_id)
        files = self.wm.list_project_files(project_id)
        if not files:
            return "Project sandbox is currently empty (no source or test files created yet)."

        snippets: list[str] = ["EXISTING FILES IN PROJECT WORKSPACE:"]
        for f in files:
            rel = f.relative_to(proj_dir).as_posix()
            try:
                content = f.read_text(encoding="utf-8")
            except UnicodeDecodeError:
                content = "<binary file>"
            if len(content) > 4000:
                content = content[:4000] + "\n... [TRUNCATED]"
            snippets.append(f"--- {rel} ---\n{content}\n-------------------")
        return "\n".join(snippets)

    def _build_memory_rules_block(self, project_id: str) -> str:
        universal, task_specific = self.wm.get_applicable_rules(project_id=project_id)
        if not universal and not task_specific:
            return "ACTIVE PERSISTENT RULES:\n- Follow user instructions strictly."

        lines = ["ACTIVE PERSISTENT RULES (HIGH PRIORITY):"]
        if universal:
            lines.append("Universal Rules (apply to ALL tasks):")
            for idx, r in enumerate(universal[-10:], start=1):
                lines.append(f"  U{idx}. {r.rule_text}")
        if task_specific:
            lines.append(f"Task-Specific Rules (apply ONLY to project '{project_id}'):")
            for idx, r in enumerate(task_specific[-10:], start=1):
                lines.append(f"  T{idx}. {r.rule_text}")
        return "\n".join(lines)

    def run_coding_task(
        self,
        user_prompt: str,
        project_id: Optional[str] = None,
        default_filename: Optional[str] = None,
        max_steps: int = 6,
    ) -> tuple[str, str, list[TraceSpan]]:
        """Execute a coding task, new-file task, or review revision and return (project_id, trace_id, spans)."""
        project_id = self.wm.create_or_load_project(user_prompt, project_id=project_id)
        trace_id = self.wm.start_new_trace(project_id)
        project_dir = self.wm.get_project_dir(project_id)
        tools = ToolRegistry(project_dir=project_dir, default_prompt=user_prompt)

        system_prompt = CODING_AGENT_SYSTEM_PROMPT.format(
            tools_prompt=tools.get_tools_prompt(),
            memory_rules_block=self._build_memory_rules_block(project_id),
        )

        history_lines: list[str] = []
        recorded_spans: list[TraceSpan] = []

        for step_idx in range(1, max_steps + 1):
            sandbox_context = self._get_existing_sandbox_context(project_id)
            history_block = (
                "\n".join(history_lines)
                if history_lines
                else "No steps executed yet. Start by writing or inspecting code."
            )
            file_hint = (
                f"\nPreferred target filepath: {default_filename}"
                if default_filename
                else "\nChoose a clean filename with the exact extension matching the requested language (e.g., Factorial.java, main.c, app.js, solution.py), or leave `filepath` null to auto-generate."
            )

            step_user_prompt = (
                f"TASK / INSTRUCTION:\n{user_prompt}{file_hint}\n\n"
                f"{sandbox_context}\n\n"
                f"TRAJECTORY HISTORY (Current Trace {trace_id}, Step {step_idx} of {max_steps}):\n"
                f"{history_block}\n\n"
                "Respond with your next structured JSON action."
            )

            step_resp = self.llm.chat_structured(
                system_prompt=system_prompt,
                user_prompt=step_user_prompt,
                response_model=AgentStepResponse,
                temperature=0.2,
            )

            args_dict = step_resp.tool_arguments.model_dump(exclude_none=True)
            if default_filename and step_resp.tool_selected == "write_code_file" and not args_dict.get("filepath"):
                args_dict["filepath"] = default_filename

            if step_resp.workflow_state == "FINISH" or step_resp.tool_selected == "finish_task":
                obs = Observation(
                    status="SUCCESS",
                    stdout=step_resp.final_summary or "Agent finished task.",
                    exit_code=0,
                    duration_ms=0,
                )
            else:
                obs = tools.execute_tool(step_resp.tool_selected, args_dict)

            span = TraceSpan(
                project_id=project_id,
                trace_id=trace_id,
                span_id=f"span_{step_idx:02d}",
                step_index=step_idx,
                workflow_state=step_resp.workflow_state,
                thought=step_resp.thought,
                tool_selected=step_resp.tool_selected,
                tool_arguments=args_dict,
                observation=obs,
            )
            self.wm.append_span(span)
            recorded_spans.append(span)

            history_lines.append(
                f"[Step {step_idx} | State={span.workflow_state} | Tool={span.tool_selected}({args_dict})]\n"
                f"  Thought: {span.thought}\n"
                f"  Observation ({obs.status}, exit_code={obs.exit_code}):\n"
                f"  STDOUT: {obs.stdout}\n"
                f"  STDERR: {obs.stderr}"
            )

            if step_resp.workflow_state == "FINISH" or step_resp.tool_selected == "finish_task":
                break

        return project_id, trace_id, recorded_spans

    def revise_with_user_review(
        self,
        project_id: str,
        user_edit_instructions: str,
        default_filename: Optional[str] = None,
        max_steps: int = 6,
    ) -> tuple[str, str, list[TraceSpan]]:
        """Re-run CodingAgent with original task + current files + explicit user review edits at highest priority."""
        meta = self.wm.get_project_metadata(project_id)
        original_prompt = meta.get("initial_prompt", "").strip()
        revision_prompt = (
            "HIGHEST PRIORITY — USER REVIEW / EDIT INSTRUCTIONS:\n"
            f"{user_edit_instructions.strip()}\n\n"
            "ORIGINAL PROJECT TASK:\n"
            f"{original_prompt or '(See existing project files)'}\n\n"
            "REVISION REQUIREMENTS:\n"
            "- Apply the user's review/edit instructions strictly (including switching programming language or creating/renaming files if requested).\n"
            "- Keep unrelated existing project files intact unless the user requested replacing them.\n"
            "- Compile and run tests via `run_terminal_test` on the revised file(s) before finishing."
        )
        return self.run_coding_task(
            user_prompt=revision_prompt,
            project_id=project_id,
            default_filename=default_filename,
            max_steps=max_steps,
        )