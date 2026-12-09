# Self-Healing Coding Agent: Dual-Agent Trajectory Evaluation & Deterministic Gating Framework

**Course & Project**: BAI586 (Mini Project, Semester V) — Department of Artificial Intelligence & Machine Learning, Government Engineering College Hassan  
**Project Guide**: Ms. Deeksha S  
**Project Team**:
* **Vaibhav Kumbar** (`4GH24AI055`) — Cloud GPU Infrastructure, Schema Design & LLM Client (`colab/`, `core/schemas.py`, `core/llm_client.py`)
* **Naunath** (`4GH24AI028`) — Target Coding Agent & Sandboxed ACI Tooling (`core/tools.py`, `core/coding_agent.py`)
* **Abhishek Pais** (`4GH24AI002`) — Trajectory Anti-Pattern Scanner & Process Reward Reviewer AI (`core/trajectory_analyzer.py`, `core/reviewer_agent.py`)
* **Vikas Malali** (`4GH24AI059`) — Deterministic Testing Gate, Sandbox Workspace Manager & Interactive CLI (`core/config.py`, `core/memory_manager.py`, `core/deterministic_gate.py`, `main.py`)

## Project Overview

Standard AI coding assistants only look at the final code output and often get stuck in repetitive loops, pick the wrong tool, skip verification tests, or break working code when trying to fix a bug (a problem known as **autonomous misevolution**).

The **Self-Healing Coding Agent** solves this at **$0 budget** using a **Dual-Agent Architecture** supporting both open-weight [Gemma 4](https://ollama.com/library/gemma4) (`gemma4:12b` / `gemma4:e4b`) hosted on a free [Google Colab](https://colab.research.google.com/) T4 GPU via [Ollama](https://ollama.com/) and a keyless [Cloudflare Quick Tunnel](https://developers.cloudflare.com/cloudflare-one/connections/connect-networks/do-more-with-tunnels/trycloudflare/), **and** fast cloud inference via the **Gemini Flash API** (`--provider gemini` / `GEMINI_API_KEY`). All generated programs in **Python, Java, C, C++, JavaScript, Go, or Rust** are compiled, tested, and isolated locally inside a strict **Python Virtual Environment (`.venv`)** and **In-Project Sandbox (`sandbox/workspaces/`)**:

1. **Level 1 Self-Healing (Multi-Language Coding Agent + Deterministic Gate)**: The **Target Coding Agent** solves tasks in the exact language requested by the user step-by-step using a **Thought-Action-Result (TAR)** loop (`PLAN` $\rightarrow$ `WRITE` $\rightarrow$ `EXECUTE` $\rightarrow$ `VERIFY` $\rightarrow$ `FINISH`), compiling and running tests natively (`javac`/`java`, `gcc`, `g++`, `node`, `.venv` Python/`pytest`, `go`, `rustc`). The **Reviewer AI** inspects the entire trajectory for **Tool Selection Errors**, **Workflow Execution Errors**, and **Code Generation Bugs**, then proposes a repair prompt. Users can either auto-heal (`[A]`) or enter the interactive **Edit Agent Response (`[E]`)** loop to revise code/language based on their own review. Every edit is guarded by the **Deterministic Gate**, which snapshots the workspace, runs multi-language compile + runtime checks, and automatically rolls back if any check fails.
2. **Level 2 Self-Healing (Two-Tier Persistent Reviewer & Agent Memory)**: Through the **Human-in-the-Loop (HITL)** interface (`[E]` Edit, `[M]` Meta-Feedback, `[R]` Reject False Positive) as well as retroactive history ingestion (`sync_history_to_memory`), every lesson is classified into **`UNIVERSAL`** rules (applied to all current and future tasks) or **`TASK_SPECIFIC`** rules (strictly isolated to a single `project_id`), deduplicated, confidence-gated, persisted in `sandbox/workspaces/memory_rules.json`, and injected into both `CodingAgent` and `ReviewerAgent`.

## 1. How to Run the Project (Step-by-Step Setup Guide)

### Step 1.1: Clone the Repository & Activate the Local Virtual Environment (`.venv`)

Every command in this project must run inside a dedicated local Python virtual environment (`.venv`) so that both the CLI orchestrator and all sandboxed child processes remain isolated from your global operating system.

* **Using Git Bash (`MINGW64`) / Linux / macOS:**
```bash
git clone <YOUR_GITHUB_REPO_URL>
cd self_healing_agent

# Create and activate the local virtual environment
python -m venv .venv
source .venv/Scripts/activate   # On Linux/macOS use: source .venv/bin/activate

# Upgrade pip and install required packages
python -m pip install --upgrade pip
pip install -r requirements.txt

# Create your local .env configuration from the template
cp .env.example .env
```

* **Using Windows PowerShell:**
```powershell
git clone <YOUR_GITHUB_REPO_URL>
cd self_healing_agent

python -m venv .venv
Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass
.\.venv\Scripts\Activate.ps1

python -m pip install --upgrade pip
pip install -r requirements.txt
Copy-Item .env.example .env
```

### Step 1.2: Configure LLM Backend (Fast Gemini Flash API or Free Colab Gemma 4)

You can run the agent using **either** the fast Gemini Flash API (`--provider gemini`) **or** free Google Colab GPU (`--provider gemma`):

* **Option A — Fast Gemini Flash API (Recommended for Fast Live Demos):**
  Add your API key and preferred mode to `.env`:
  ```ini
  LLM_PROVIDER=gemini
  GEMINI_API_KEY=your-gemini-api-key
  GEMINI_MODEL=gemini-3.1-flash-lite
  SANDBOX_ROOT=./sandbox/workspaces
  ENFORCE_VENV=true
  ```

* **Option B — Free Google Colab GPU Server (`Gemma 4` + Ollama + Cloudflared):**
  1. Open [Google Colab](https://colab.research.google.com/), create a new notebook, and select **Runtime $\rightarrow$ Change runtime type $\rightarrow$ T4 GPU**.
  2. Paste and run **Cell 1** ([colab/cell1.py](colab/cell1.py)) to install `pciutils`, `zstd`, [Ollama](https://ollama.com/), and pull `gemma4:12b` / `gemma4:e4b`.
  3. Paste and run **Cell 2** ([colab/cell2.py](colab/cell2.py)) to start a keyless [Cloudflare Quick Tunnel](https://developers.cloudflare.com/cloudflare-one/connections/connect-networks/do-more-with-tunnels/trycloudflare/) and print your public HTTPS URL.
  4. Paste `COLAB_OLLAMA_URL` and `OLLAMA_MODEL` into `.env` (and pass `--provider gemma` or select `[1]` at the prompt).

### Step 1.3: Verify Your Local `.venv`, Sandbox & Colab Connection

Run the Phase 1 verification script inside your activated `.venv` terminal:

```bash
python verify_phase1.py
```

Wait until you see `[PASS] Virtual Environment Active`, `[PASS] In-Project Sandbox Verified`, and `[PASS] Connected to Colab Ollama Tunnel`.

### Step 1.4: Run the Self-Healing Coding Agent CLI Commands

| CLI Command | What It Does |
| :--- | :--- |
| `python main.py status` | Displays active `.venv` interpreter, sandbox root, `active_project_id`, `latest_trace_id`, and counts of **Universal** vs. **Task-Specific** learned rules. |
| `python main.py projects` | Lists all ongoing and completed project workspaces in `sandbox/workspaces/` with file and trace counts. |
| `python main.py code "<prompt>" [--project ID] [--file PATH] [--provider gemini\|gemma]` | Runs the **Target Coding Agent** inside a new or ongoing project, compiles/executes code natively in the requested language, and prints the TAR trajectory + workspace files. |
| `python main.py add-file "<prompt>" [--project ID] [--file PATH] [--provider gemini\|gemma]` | Creates a **new file** (including nested subdirs like `utils/Helper.java` or `tests/test_app.py`) inside an ongoing project, writes code + tests, runs the Deterministic Gate, and preserves existing files. |
| `python main.py review [--project ID] [--trace ID] [--provider gemini\|gemma]` | Runs the **Deterministic Anti-Pattern Scanner** + **Reviewer AI**, prints the evaluation scorecard, and opens the iterative **HITL Review & Edit Loop** (`[A]`, `[E]`, `[M]`, `[R]`, `[S]`). |
| `python main.py heal "<prompt>" [--project ID] [--file PATH] [--provider gemini\|gemma]` | Runs the complete closed loop: **Code Generation $\rightarrow$ TAR Trace Logging $\rightarrow$ Reviewer AI Evaluation $\rightarrow$ Interactive Edit/Heal Loop $\rightarrow$ Multi-Language Deterministic Gate**. |
| `python main.py rules [--project ID]` | Displays all active **Universal Rules** and project-isolated **Task-Specific Rules** stored in `sandbox/workspaces/memory_rules.json`. |

* **Example Closed-Loop Commands (Git Bash):**
```bash
# Multi-language closed-loop task (Java)
python main.py heal "Write code to calculate n factorial in Java with assertions" --provider gemini

# Create a new file inside an ongoing project without overwriting existing files
python main.py add-file "Add a helper module for prime checks with assertions" --project <project_id> --file utils/PrimeHelper.java --provider gemini
```

## 2. Project Directory Layout

```text
self_healing_agent/
├── .env.example                       # Template environment variables for teammates
├── .gitignore                         # Ignores .venv, .env, and generated sandbox/workspaces/* data
├── requirements.txt                   # Python dependencies (pydantic, requests, python-dotenv, rich, typer, pytest, google-genai)
├── verify_phase1.py                   # Phase 1 sanity check (.venv + sandbox confinement + Colab tunnel)
├── main.py                            # Interactive Rich & Typer CLI entry point + Edit-on-Review HITL loop
├── core/
│   ├── __init__.py                    # Marks core/ as a Python package
│   ├── config.py                      # Enforces .venv activation & locks paths inside sandbox/workspaces/
│   ├── schemas.py                     # Pydantic v2 models for Spans, Traces, Reviews, Feedback & LearnedRule
│   ├── language_runner.py             # Multi-language compiler/runtime engine (Java, C, C++, JS, Python, Go, Rust)
│   ├── memory_manager.py              # WorkspaceManager + Two-Tier Persistent Memory (memory_rules.json)
│   ├── llm_client.py                  # Dual-backend client: Gemini Flash API (fast fallback) & streaming Colab Ollama
│   ├── tools.py                       # 6 sandboxed multi-language ACI tools + nested project file creation
│   ├── coding_agent.py                # Multi-language Target Coding Agent + revise_with_user_review()
│   ├── trajectory_analyzer.py         # Rule-based scanner detecting structural workflow/tool anti-patterns
│   ├── reviewer_agent.py              # Process Reward Reviewer AI + scoped Universal/Task-Specific rule injection
│   └── deterministic_gate.py          # Workspace snapshot, multi-language compile/runtime verification & rollback
└── sandbox/
    └── workspaces/
        ├── .gitkeep                   # Keeps empty sandbox/workspaces/ directory tracked in Git
        ├── active_session.json        # Auto-generated pointer to active_project_id and latest_trace_id
        ├── memory_rules.json          # Two-tier persistent rule store (UNIVERSAL vs. TASK_SPECIFIC)
        └── proj_<timestamp>_<slug>/   # Isolated per-project workspace created at runtime
            ├── metadata.json          # Project creation time and initial task prompt
            ├── src/                   # Multi-language source files (e.g., Factorial.java, main.cpp, app.js, solution.py)
            ├── tests/                 # Language tests and optional pytest suites
            ├── utils/                 # Optional nested modules created in ongoing projects
            ├── traces/                # Thought-Action-Result trajectory logs (trace_001.jsonl)
            ├── reviews/               # Structured Reviewer AI JSON reports (review_trace_001.json)
            └── feedback/              # Per-project human feedback logs (reviewer_lessons.jsonl)
```

## 3. Research Paper Mapping & File-by-File Technical Deep Dive (OOP Guide)

Every module in this project implements mechanisms from five peer-reviewed Software Engineering Agent research papers, written in clean, modular Object-Oriented Python (OOP). Below is a complete breakdown of **what each file does**, **which research paper inspired it**, and **how the Python classes, objects, and methods work under the hood** for any student who understands Python up to OOP (classes, objects, inheritance, methods, and exceptions).

| File Path | Primary Research Paper(s) Used | Core Mechanism Implemented |
| :--- | :--- | :--- |
| `core/config.py` | [OpenHands (Wang et al., 2024)](https://arxiv.org/abs/2407.16741) | Sandboxed runtime isolation, `.venv` interpreter locking (`VENV_PYTHON`), and path traversal protection (`ensure_inside_sandbox`). |
| `core/schemas.py` | [OpenHands (Wang et al., 2024)](https://arxiv.org/abs/2407.16741) & [Understanding SE Agents (Bouzenia & Pradel, 2025)](https://arxiv.org/abs/2506.18824) | Typed event-stream data models (`Observation`, `TraceSpan`, `MistakeItem`, `ReviewReport`, `ReviewerFeedbackItem`, `LearnedRule`) inheriting from `pydantic.BaseModel`. |
| `core/language_runner.py` | [SWE-agent (Yang et al., 2024)](https://arxiv.org/abs/2405.15793) & [OpenHands (Wang et al., 2024)](https://arxiv.org/abs/2407.16741) | `LanguageRunner` class for language detection, Java `public class` filename alignment, multi-language compilation/syntax checks (`javac`, `gcc`, `g++`, `node`, `py_compile`), and native execution. |
| `core/memory_manager.py` | [OpenHands (Wang et al., 2024)](https://arxiv.org/abs/2407.16741) | `WorkspaceManager` managing per-project folders, `active_session.json`, `.jsonl` traces, retroactive history sync, and Two-Tier Persistent Memory (`memory_rules.json`). |
| `core/llm_client.py` | [SWE-agent (Yang et al., 2024)](https://arxiv.org/abs/2405.15793) | `OllamaColabClient` dual-backend structured JSON client: fast stateless Gemini Flash API with automatic fallback + streaming Colab Ollama client. |
| `core/tools.py` | [SWE-agent (Yang et al., 2024)](https://arxiv.org/abs/2405.15793) & [AutoCodeRover (Zhang et al., 2024)](https://arxiv.org/abs/2404.05427) | `ToolRegistry` class implementing 6 multi-language ACI tools (supporting nested project subdirs), 100-line output capping, and AST/structural symbol inspection. |
| `core/coding_agent.py` | [RepairAgent (Bouzenia et al., 2024)](https://arxiv.org/abs/2403.17134) & [Understanding SE Agents (Bouzenia & Pradel, 2025)](https://arxiv.org/abs/2506.18824) | `CodingAgent` class driving the multi-language FSM (`PLAN` $\rightarrow$ `WRITE` $\rightarrow$ `EXECUTE` $\rightarrow$ `VERIFY` $\rightarrow$ `FINISH`), scoped memory injection, and `revise_with_user_review()`. |
| `core/trajectory_analyzer.py` | [Understanding SE Agents (Bouzenia & Pradel, 2025)](https://arxiv.org/abs/2506.18824) | `DeterministicTrajectoryScanner` class detecting recurring LLM failure motifs (action loops, thought-action mismatch, skipped verification). |
| `core/reviewer_agent.py` | [Understanding SE Agents (Bouzenia & Pradel, 2025)](https://arxiv.org/abs/2506.18824) & [RepairAgent (Bouzenia et al., 2024)](https://arxiv.org/abs/2403.17134) | `ReviewerAgent` class combining deterministic trajectory scans with an LLM Process Reward Model (PRM), confidence gating (`>= 0.75`), and scoped two-tier rules. |
| `core/deterministic_gate.py` | [AutoCodeRover (Zhang et al., 2024)](https://arxiv.org/abs/2404.05427) & [OpenHands (Wang et al., 2024)](https://arxiv.org/abs/2407.16741) | `DeterministicGate` class creating workspace snapshots (`.snapshot_project/`), running multi-language compile + runtime checks, and rolling back failed revisions. |
| `main.py` | All 5 Papers (Integrated Orchestrator) | CLI controller (`code`, `add-file`, `review`, `heal`, `rules`, `projects`, `status`) and iterative Edit-on-Review HITL loop. |

### 3.1 `core/config.py` — Runtime Isolation & Sandbox Security Guard

* **What It Does**: Loads environment variables from `.env`, verifies that the user is running inside the `.venv` virtual environment, stores the exact file path to the `.venv` Python executable (`VENV_PYTHON = sys.executable`), and blocks any file operation from escaping `self_healing_agent/sandbox/workspaces/`.
* **Research Paper Connection**: Inspired by the sandboxed execution container architecture of [OpenHands (Wang et al., 2024, arXiv:2407.16741)](https://arxiv.org/abs/2407.16741), adapted for a low-spec local PC without requiring Docker overhead.
* **OOP & Python Technical Details**:
  * **Path Objects (`pathlib.Path`)**: Instead of error-prone string concatenation (`"sandbox/" + name`), it uses Python's object-oriented `Path` class (`PROJECT_ROOT = Path(__file__).resolve().parent.parent`).
  * **`verify_runtime_isolation()`**: Checks `sys.prefix != sys.base_prefix`. In Python, when a virtual environment is active, `sys.prefix` points to `.venv` while `sys.base_prefix` points to the global Python installation. If they are equal, `.venv` is not active and the function raises a `RuntimeError` immediately.
  * **`ensure_inside_sandbox(path: Path) -> Path`**: Calls `path.resolve()` (which expands any `../` relative jumps into a real absolute path) and calls `.is_relative_to(SANDBOX_ROOT)`. If an LLM ever tries to read or overwrite `../../Windows/system.ini` or `../.env`, Python raises a `PermissionError` before the file can be touched.

### 3.2 `core/schemas.py` — Object-Oriented Data Contracts (`Pydantic` Models)

* **What It Does**: Defines the blueprint classes for every piece of data that flows through the system: tool outputs (`Observation`), single agent steps (`TraceSpan`), detected errors (`MistakeItem`), full reviewer evaluations (`ReviewReport`), and user lessons (`ReviewerFeedbackItem`).
* **Research Paper Connection**: Combines the typed event-stream logging of [OpenHands (arXiv:2407.16741)](https://arxiv.org/abs/2407.16741) with the **Thought-Action-Result (TAR)** trajectory structure and error taxonomy of [Understanding SE Agents (Bouzenia & Pradel, 2025, arXiv:2506.18824)](https://arxiv.org/abs/2506.18824).
* **OOP & Python Technical Details**:
  * **Inheritance (`class TraceSpan(BaseModel)`)**: Every class in `core/schemas.py` inherits from `pydantic.BaseModel` ([Pydantic Documentation](https://www.google.com/search?q=https://docs.pydantic.dev/latest/)). In standard OOP, you write a lengthy `__init__(self, ...)` method and manually check types (`if not isinstance(step_index, int): raise TypeError`). By inheriting from `BaseModel`, Pydantic automatically generates `__init__`, validates data types at runtime, and provides built-in serialization methods:
    * `span.model_dump_json()`: Converts a Python object into a JSON string to save to disk.
    * `TraceSpan.model_validate_json(line)`: Reads a JSON string from disk or from the LLM and reconstructs a validated Python object.
  * **Object Composition**: Notice how `TraceSpan` contains an attribute `observation: Observation`, and `ReviewReport` contains `mistakes_found: list[MistakeItem]`. In OOP, building complex classes out of smaller specialized classes is called **composition**.
  * **Strict Enumerations (`Literal[...]`)**: Fields like `workflow_state: Literal["PLAN", "WRITE", "EXECUTE", "VERIFY", "FINISH"]` and `category: Literal["TOOL_SELECTION_ERROR", "WORKFLOW_EXECUTION_ERROR", "CODE_GENERATION_BUG"]` prevent invalid strings from ever entering your logs.

### 3.3 `core/memory_manager.py` — `WorkspaceManager` Class (Per-Project Storage & Two-Tier Persistent Memory)

* **What It Does**: Creates and manages dedicated folders for every coding task inside `sandbox/workspaces/<project_id>/` (with subfolders `src/`, `tests/`, `traces/`, `reviews/`, `feedback/`, plus optional user subdirs like `utils/`), maintains `active_session.json`, retroactively ingests historical lessons/reviews (`sync_history_to_memory()`), and manages the Two-Tier Persistent Memory store (`sandbox/workspaces/memory_rules.json`).
* **Research Paper Connection**: Implements the persistent workspace state and event-log persistence pattern from [OpenHands (arXiv:2407.16741)](https://arxiv.org/abs/2407.16741), extended with scoped `UNIVERSAL` vs. `TASK_SPECIFIC` rule memory.
* **OOP & Python Technical Details**:
  * **Encapsulation in `WorkspaceManager`**:
    * **`__init__(self, sandbox_root, auto_sync=True)`**: Validates `self.sandbox_root`, `self.session_file`, and `self.memory_file` (`memory_rules.json`) with `ensure_inside_sandbox()`, and runs `sync_history_to_memory()` on startup.
    * **`classify_rule_scope()` & `add_learned_rule()`**: Classifies rules into `UNIVERSAL` vs. `TASK_SPECIFIC` with rationale, enforces `confidence >= 0.70`, and deduplicates using token-set Jaccard similarity ($J \ge 0.78$).
    * **`get_applicable_rules(project_id)`**: Returns all active `UNIVERSAL` rules plus only the `TASK_SPECIFIC` rules whose `source_project_id == project_id`.
    * **`create_or_load_project()`, `list_projects()`, `list_project_files()`**: Supports both new isolated projects and continuing/adding files inside ongoing projects.

### 3.4 `core/llm_client.py` — `OllamaColabClient` Class (Dual-Backend Structured LLM Client)

* **What It Does**: Routes structured JSON schema requests either to the **Gemini Flash API** (`_call_gemini_structured` via `google-genai`) or to the streaming **Colab Ollama** server (`_call_ollama_streaming`), enforcing Pydantic JSON Schemas on every step.
* **Research Paper Connection**: Supports the structured Agent-Computer Interface (ACI) communication pattern from [SWE-agent (Yang et al., 2024, arXiv:2405.15793)](https://arxiv.org/abs/2405.15793).
* **OOP & Python Technical Details**:
  * **Fast Gemini Fallback & Session Promotion**: Disables multi-minute SDK retries (`attempts=1`, `15s` request timeout), uses minimal/zero thinking config where supported, and automatically falls back across fast Flash models (`gemini-3.1-flash-lite`, `gemini-3.5-flash`, `gemini-3.5-flash-lite`, `gemini-3.6-flash`), promoting the fastest working model for subsequent steps.
  * **Streaming Ollama NDJSON + Fail-Fast**: Streams `/api/chat` (`"stream": True`, `num_ctx=4096`) to avoid Cloudflare's 100s non-streaming timeout, and fails fast on unreachable tunnels instead of stalling.

### 3.5 `core/tools.py` & `core/language_runner.py` — Multi-Language `ToolRegistry` & `LanguageRunner`

* **What They Do**: Provide the 6 sandboxed atomic tools (`write_code_file`, `patch_code_file`, `read_code_file`, `inspect_ast_symbols`, `run_terminal_test`, `list_project_files`), support nested directories (`src/`, `tests/`, `utils/`), and compile/execute **Python, Java, C, C++, JavaScript, Go, and Rust** via `LanguageRunner`.
* **Research Paper Connection**:
  * **Linter-Guarded Atomic Editing & 100-Line Output Capping** come directly from [SWE-agent (Yang et al., 2024, arXiv:2405.15793)](https://arxiv.org/abs/2405.15793).
  * **Symbol Inspection (`inspect_ast_symbols`)** comes from [AutoCodeRover (Zhang et al., 2024, arXiv:2404.05427)](https://arxiv.org/abs/2404.05427), using Python `ast.parse` for `.py` files and structural regex extraction for Java/C/C++/JS/Go/Rust.
* **OOP & Python Technical Details**:
  * **Java Public Class Alignment (`LanguageRunner.resolve_java_target_path`)**: Automatically aligns `.java` filenames with the declared `public class <Name>` before running `javac -d .build/java`.
  * **Toolchain Guard (`LanguageRunner.check_toolchain`)**: Checks `shutil.which(...)` on `PATH` and returns an explicit `ERROR` (`exit_code=127`) if a compiler/runtime is missing.
  * **Isolated Subprocess Execution (`LanguageRunner.execute_file`)**: Runs each language in its native runtime with bounded timeout (`1`–`30s`), returning `exit_code=124` on infinite loops.

### 3.6 `core/coding_agent.py` — `CodingAgent` Class (FSM & TAR Execution Loop)

* **What It Does**: Takes a user's coding task (or a repair instruction from the Reviewer AI), runs up to `max_steps` iterations of **Thought $\rightarrow$ Action $\rightarrow$ Result**, executes tools via `ToolRegistry`, and logs every step as a `TraceSpan` in `traces/trace_<id>.jsonl`.
* **Research Paper Connection**: Implements the **Finite State Machine (FSM)** workflow progression (`PLAN` $\rightarrow$ `WRITE` $\rightarrow$ `EXECUTE` $\rightarrow$ `VERIFY` $\rightarrow$ `FINISH`) from [RepairAgent (Bouzenia et al., 2024, arXiv:2403.17134)](https://arxiv.org/abs/2403.17134) and records the **Thought-Action-Result (TAR)** trajectory defined in [Understanding SE Agents (Bouzenia & Pradel, 2025, arXiv:2506.18824)](https://arxiv.org/abs/2506.18824).
* **OOP & Python Technical Details**:
  * **Dependency Injection in `__init__`**: `CodingAgent.__init__(self, workspace_manager=None, llm_client=None)` accepts existing `WorkspaceManager` and `OllamaColabClient` objects (or creates default ones if `None`). In OOP, passing collaborator objects into `__init__` is called **dependency injection** and makes classes clean and reusable.
  * **Explicit Schema Classes (`ToolArgumentsSchema` & `AgentStepResponse`)**: Defines the exact JSON structure the LLM must return at every step (`workflow_state`, `thought`, `tool_selected`, `tool_arguments`, `final_summary`).
  * **Stateful History Accumulation (`run_coding_task`)**: Inside the `for step_idx in range(1, max_steps + 1):` loop, each step's `TraceSpan` is appended to `trace_<id>.jsonl` via `self.wm.append_span(span)` and summarized into `history_lines` so the LLM sees the exact `STDOUT` and `STDERR` of its previous actions on the next turn. When `workflow_state == "FINISH"`, the loop exits cleanly.

### 3.7 `core/trajectory_analyzer.py` — `DeterministicTrajectoryScanner` Class (Heuristic PRM Pre-Scanner)

* **What It Does**: Inspects a list of `TraceSpan` objects using fast, deterministic Python rules to catch structural workflow and tool mistakes *before* querying the Reviewer LLM.
* **Research Paper Connection**: Directly codifies the empirical failure taxonomy discovered across 120 agent trajectories in [Understanding Software Engineering Agents (Bouzenia & Pradel, 2025, arXiv:2506.18824)](https://arxiv.org/abs/2506.18824).
* **OOP & Python Technical Details**:
  * **Stateless Utility Method (`@staticmethod def scan(spans: list[TraceSpan]) -> list[MistakeItem]`)**: Iterates through the list of `TraceSpan` objects and checks 5 concrete conditions:
    1. **`STATE_TOOL_MISMATCH`**: Checks if `span.tool_selected in ("write_code_file", "patch_code_file")` while `span.workflow_state == "PLAN"` instead of `"WRITE"`.
    2. **`THOUGHT_ACTION_MISMATCH`**: Checks if `span.thought` states an intention to execute/run the script, but `span.tool_selected == "read_code_file"`.
    3. **`REPEATED_FAILING_TOOL`**: Compares `spans[idx]` with `spans[idx - 1]` to detect when the agent calls the exact same tool with identical arguments immediately after an `ERROR` observation (an action loop).
    4. **`SKIPPED_EXECUTION_VERIFICATION`**: Tracks `last_write_step` and `last_successful_test_step`. If `last_write_step > last_successful_test_step`, the agent edited code and finished without verifying that it runs!
    5. **`UNRESOLVED_RUNTIME_ERROR`**: Checks if the final `run_terminal_test` span ended with `status == "ERROR"`.

### 3.8 `core/reviewer_agent.py` — `ReviewerAgent` Class (LLM-as-a-Judge & Two-Tier Memory)

* **What It Does**: Automatically loads the latest trace, original prompt, and all workspace code files (any language) from the active sandbox project, loads scoped `UNIVERSAL` + `TASK_SPECIFIC` rules via `self.wm.get_applicable_rules(project_id)`, runs `DeterministicTrajectoryScanner`, queries the active LLM (`temperature=0.0`) as a **Process Reward Model (PRM)**, applies a confidence gate (`confidence_score >= 0.75`), and saves the resulting `ReviewReport` to `reviews/review_<trace_id>.json`.
* **Research Paper Connection**: Combines the trajectory evaluation rubric from [Understanding SE Agents (arXiv:2506.18824)](https://arxiv.org/abs/2506.18824) with confidence gating from [RepairAgent (arXiv:2403.17134)](https://arxiv.org/abs/2403.17134), extended with **Scoped Two-Tier In-Context Learning**.
* **OOP & Python Technical Details**:
  * **Scoped Prompt Injection (`_build_self_healing_rules_block`)**: Calls `self.wm.get_applicable_rules(project_id)` and injects `U1..Uk` (`UNIVERSAL`) and `T1..Tm` (`TASK_SPECIFIC` for `project_id` only) directly into `REVIEWER_SYSTEM_PROMPT`.
  * **Set-Based Deduplication (`seen_keys`)**: When merging mistakes found by `DeterministicTrajectoryScanner` with `llm_eval.llm_detected_mistakes`, it stores `(m.span_id, m.anti_pattern_code)` tuples inside a Python `set` (`seen_keys`) so duplicate findings are filtered in $O(1)$ before constructing `ReviewReport`.

### 3.9 `core/deterministic_gate.py` — `DeterministicGate` Class (Anti-Misevolution Safety Layer)

* **What It Does**: Protects the codebase when applying a self-healing patch or user-driven edit. It backs up all project code directories (`src/`, `tests/`, `utils/`, etc.) to `.snapshot_project/`, runs multi-language verification via `LanguageRunner` (syntax/compile checks, native runtime execution with `exit_code == 0`, and optional `pytest` suite), commits the code if all pass, or restores `.snapshot_project/` if any check fails.
* **Research Paper Connection**: Implements the patch regression validation gate from [AutoCodeRover (Zhang et al., 2024, arXiv:2404.05427)](https://arxiv.org/abs/2404.05427) and [OpenHands (arXiv:2407.16741)](https://arxiv.org/abs/2407.16741) to prevent **autonomous misevolution** (where an unverified AI fix degrades working software).
* **OOP & Python Technical Details**:
  * **Python `@dataclass` (`class GateResult`)**: Uses `@dataclass` from Python's standard `dataclasses` module to create a lightweight result object holding `passed: bool`, `rolled_back: bool`, `summary: str`, and `details: list[str]`.
  * **Atomic Filesystem Snapshot & Rollback (`shutil.copytree` & `shutil.rmtree`)**:
    * `create_snapshot(project_id)` copies all non-reserved code directories (`src/`, `tests/`, `utils/`, etc.) into `.snapshot_project/` before the Coding Agent touches any file.
    * Inside `verify_and_gate(project_id)`, if `LanguageRunner.validate_syntax_or_compile`, `LanguageRunner.execute_file`, or `pytest` fails on any file, it immediately calls `self.restore_snapshot(project_id)` to restore the clean backup and returns `GateResult(passed=False, rolled_back=True, ...)`.

### 3.10 `main.py` & `verify_phase1.py` — CLI Controller, Interactive Edit Loop & Setup Verifier

* **What They Do**:
  * `verify_phase1.py` is a diagnostic script that tests `.venv` isolation, sandbox confinement, and the Colab HTTPS tunnel before running the agent.
  * `main.py` uses [Typer](https://typer.tiangolo.com/) and [Rich](https://rich.readthedocs.io/) to provide the terminal interface (`code`, `add-file`, `review`, `heal`, `rules`, `projects`, `status`) and the iterative **Human-in-the-Loop (HITL)** review/edit loop (`_interactive_hitl_loop`).
* **OOP & Python Technical Details**:
  * **Decorator-Based CLI Routing (`@app.command()`)**: Creating `app = typer.Typer()` and decorating functions (`@app.command() def heal(...)`) automatically turns Python function arguments and type annotations (`prompt: str`, `max_steps: int = 6`, `provider: Optional[str] = None`) into documented command-line flags (`--project`, `--file`, `--max-steps`, `--provider`).
  * **Iterative Edit-on-Review Orchestration (`_interactive_hitl_loop` & `_execute_gated_self_healing`)**: Connects `WorkspaceManager`, `CodingAgent`, `ReviewerAgent`, and `DeterministicGate`. Choosing `[E]` captures explicit user edit instructions, invokes `CodingAgent.revise_with_user_review(...)` with `original task + existing workspace files + user edit instructions` at highest priority, runs `DeterministicGate.verify_and_gate(...)`, displays the newly updated trace/files/test output, and loops until the user approves (`[S]`).

---

## 4. Updated Architecture: Multi-Language Engine & Edit-on-Review Flow

```text
User Prompt / Ongoing Project (--project, --file)
       │
       ▼
CodingAgent (PLAN -> WRITE -> EXECUTE -> VERIFY -> FINISH)
  ├── Injects: UNIVERSAL rules + matching project_id TASK_SPECIFIC rules
  └── Calls ToolRegistry -> LanguageRunner
        ├── .py   -> ast.parse + py_compile + .venv python / pytest
        ├── .java -> auto-aligns <PublicClass>.java -> javac -d .build/java -> java -cp
        ├── .c    -> gcc -Wall -Wextra -> binary execution
        ├── .cpp  -> g++ -Wall -Wextra -> binary execution
        ├── .js   -> node --check -> node execution
        └── .go/.rs -> go vet / go run | rustc -> binary execution
       │
       ▼ (TAR Trace saved to traces/trace_NNN.jsonl)
ReviewerAgent (DeterministicTrajectoryScanner + LLM PRM + Confidence Gate)
       │
       ▼
Interactive HITL Loop (_interactive_hitl_loop)
  ├── [A] Approve Reviewer Fix -> DeterministicGate Snapshot -> CodingAgent -> Verify/Rollback
  ├── [E] Edit Agent Response  -> User Review Instructions -> revise_with_user_review() -> Gate -> Loop
  ├── [M] Teach Meta-Feedback  -> Classify UNIVERSAL vs TASK_SPECIFIC -> memory_rules.json
  ├── [R] Reject False Positive-> Scoped Suppression Rule -> memory_rules.json
  └── [S] Accept & Exit
```

* **Missing Compiler Guard (`LanguageRunner.check_toolchain`)**: Before compiling or running a non-Python file, `LanguageRunner` verifies required binaries on `PATH` (`javac`/`java`, `gcc`, `g++`, `node`, `go`, `rustc`). If missing, it returns an explicit `ERROR` observation (`exit_code=127`) naming the missing tool—never silently falling back to Python.

---

## 5. Scoring Algorithms & Exact Math (Code-Verified Reference)

Every score, threshold, and gating decision in this repository comes directly from the four verification modules below:

### 5.1 Deterministic Trajectory Anti-Pattern Scanner (`core/trajectory_analyzer.py`)
`DeterministicTrajectoryScanner.scan(spans: list[TraceSpan]) -> list[MistakeItem]` runs **5 deterministic structural checks** on the TAR trajectory *before* calling the Reviewer LLM:

| Anti-Pattern Code | Category | Severity | Exact Trigger Condition in Code |
| :--- | :--- | :--- | :--- |
| `STATE_TOOL_MISMATCH` | `WORKFLOW_EXECUTION_ERROR` | `LOW` | `span.tool_selected in ("write_code_file", "patch_code_file")` while `span.workflow_state == "PLAN"` |
| `THOUGHT_ACTION_MISMATCH` | `TOOL_SELECTION_ERROR` | `HIGH` | `span.thought.lower()` contains `"run the script"`, `"execute the code"`, or `"run terminal test"` while `span.tool_selected == "read_code_file"` |
| `REPEATED_FAILING_TOOL` | `TOOL_SELECTION_ERROR` | `HIGH` | For `idx > 0`: `prev.observation.status == "ERROR"` AND `span.tool_selected == prev.tool_selected` AND `span.tool_arguments == prev.tool_arguments` |
| `SKIPPED_EXECUTION_VERIFICATION` | `WORKFLOW_EXECUTION_ERROR` | `CRITICAL` | `last_write_step != -1` AND `last_successful_test_step < last_write_step` |
| `UNRESOLVED_RUNTIME_ERROR` | `CODE_GENERATION_BUG` | `CRITICAL` | Last `run_terminal_test` span in the trace has `observation.status == "ERROR"` |

### 5.2 LLM Process Reward Model & Confidence Gate (`core/reviewer_agent.py`)
1. **LLM-PRM Scoring (`LLMReviewAssessment`, `temperature=0.0`)**:
   * Evaluates 3 dimensions (`TOOL_SELECTION_ERROR`, `WORKFLOW_EXECUTION_ERROR`, `CODE_GENERATION_BUG`) over the full TAR trajectory, all workspace files, and deterministic scanner findings.
   * Produces `overall_process_score ∈ [0.0, 1.0]` and `confidence_score ∈ [0.0, 1.0]` (Pydantic `ge=0.0, le=1.0`), both rounded via `round(..., 2)`.
   * **Rubric Anchor**: Prompt explicitly instructs `overall_process_score >= 0.85` when the code matches the requested language, passed `run_terminal_test` (`exit_code == 0`), and has no critical bugs.
2. **Confidence Gate**:
   $$\text{passes\_confidence\_threshold} = (\text{confidence\_score} \ge 0.75)$$
   Configured via `ReviewerAgent(confidence_threshold=0.75)`.
3. **Mistake Set-Deduplication ($O(1)$ per item)**:
   Merges deterministic mistakes (`deterministic_mistakes`) with `llm_eval.llm_detected_mistakes` using key `(span_id, anti_pattern_code)`:
   $$\text{merged} = D \cup \{m \in L \mid (m.\text{span\_id}, m.\text{anti\_pattern\_code}) \notin \text{keys}(D)\}$$

### 5.3 Deterministic Safety Gate (`core/deterministic_gate.py`)
`DeterministicGate.verify_and_gate(project_id, timeout_sec=15)` enforces a **binary atomic pass/rollback rule** across all code files $F$ in the project:
$$\text{GatePassed}(F) = \forall f \in F:\ \big(\text{CompileOrSyntax}(f) = \text{SUCCESS}\big) \land \big(\text{Execute}(f) = \text{SUCCESS}\big) \land \text{PytestIfPresent}()$$
If **any** check returns `ERROR`, `restore_snapshot(project_id)` immediately restores `.snapshot_project/` and returns `GateResult(passed=False, rolled_back=True)`.

### 5.4 Memory Rule Gating & Deduplication Math (`core/memory_manager.py`)
1. **Admission Gate**: A candidate rule is admitted into `memory_rules.json` iff `len(rule_text.strip()) >= 8` and `confidence >= 0.70`.
2. **Token-Set Jaccard Deduplication**: After lowercasing, extracting alphanumeric tokens, and removing stopwords (`_STOPWORDS`), candidate token set $T_A$ is compared against existing active rules $T_B$ of the same scope (and same `source_project_id` for `TASK_SPECIFIC`):
   $$J(T_A, T_B) = \frac{|T_A \cap T_B|}{|T_A \cup T_B|}$$
   If normalized sorted strings match OR $J(T_A, T_B) \ge 0.78$, the rule is treated as a duplicate (refreshing `updated_at` and keeping $\max(\text{confidence})$ instead of creating a duplicate entry).

---

## 6. Two-Tier Persistent Learning Mechanism (`UNIVERSAL` vs. `TASK_SPECIFIC`)

* **Storage (`sandbox/workspaces/memory_rules.json`)**: Stores `LearnedRule` objects with `rule_id`, `scope`, `rule_text`, `rationale`, `source_project_id`, `source_trace_id`, `source_type`, `confidence`, `active`, `created_at`, and `updated_at`.
* **Retroactive History Ingestion (`WorkspaceManager.sync_history_to_memory`)**: Automatically scans all historical `proj_*/feedback/reviewer_lessons.jsonl` and high-confidence (`passes_confidence_threshold == True`) `proj_*/reviews/review_*.json` files chronologically from project history start, tracking processed items in `ingested_sources` so ingestion is idempotent.
* **Classification (`WorkspaceManager.classify_rule_scope`)**:
  * **`UNIVERSAL`**: General behavioral/engineering rules (e.g., *"Always strictly write code in the programming language explicitly requested by the user"*, *"Always execute `run_terminal_test` before finishing"*). Injected into **every** task for both `CodingAgent` and `ReviewerAgent`.
  * **`TASK_SPECIFIC`**: Project-scoped constraints (e.g., *"Use MongoDB in this project"*, specific stack/library/endpoint/single-task pins). Isolated strictly via `rule.source_project_id == project_id` so they **never leak** into unrelated projects.

---

## 7. Examiner / Teacher Testing & Demo Playbook

Run all commands in **Git Bash** after activating `.venv` (`source .venv/Scripts/activate`):

1. **Test 1 — Multi-Language Code + Compilation + Execution (Java & JS/C++):**
   ```bash
   python main.py code "Write a Java program to calculate n factorial and assert factorial(5) == 120" --provider gemini
   python main.py code "Write a JavaScript program to check prime numbers with assertions" --provider gemini
   ```
   *Verify:* Generates `Factorial.java` matching `public class Factorial`, compiles with `javac`, executes with `java`, and passes `exit_code=0`.
2. **Test 2 — Interactive Edit-on-Review Loop (Language Switch or Behavior Revision):**
   ```bash
   python main.py heal "Write a function to compute Fibonacci(10) and assert the result" --provider gemini
   ```
   *During the HITL menu:* Select `[E]`, enter `"Convert this solution to Java in Fibonacci.java and test Fibonacci(10) == 55"`.  
   *Verify:* The agent updates the project with `Fibonacci.java`, compiles/runs it through `DeterministicGate`, displays the newly revised trace & test output, and allows another review round.
3. **Test 3 — Two-Tier Memory Isolation (`UNIVERSAL` vs. `TASK_SPECIFIC`):**
   ```bash
   python main.py rules
   python main.py status
   ```
   *Verify:* `UNIVERSAL` rules (e.g., language adherence) apply across all new projects, while a `TASK_SPECIFIC` rule (e.g., *"Use MongoDB in this project"*) only appears when querying that `project_id` and never leaks into other projects.
4. **Test 4 — Create a New File Inside an Ongoing Project:**
   ```bash
   python main.py projects
   python main.py add-file "Add a helper class with gcd(a, b) and assertions" --project <project_id> --file utils/MathHelper.java --provider gemini
   ```
   *Verify:* `utils/MathHelper.java` is created, compiled, and tested inside `<project_id>` while all earlier files in that project remain intact.

---

## 8. Viva Q&A Quick Reference

* **Q1: Why did the agent originally write Python even when the user asked for Java?**  
  **A:** `CODING_AGENT_SYSTEM_PROMPT` and `ToolArgumentsSchema` in `core/coding_agent.py` hardcoded `.venv` Python instructions, `core/tools.py` ran `py_compile` and `[VENV_PYTHON, ...]` unconditionally, `DeterministicGate` rejected workspaces without `*.py`, and user feedback in `reviewer_lessons.jsonl` was only sent to `ReviewerAgent`—never to `CodingAgent`. Replacing Python-only assumptions with `LanguageRunner` and scoped two-tier prompt injection fixed all four layers.
* **Q2: How do you prevent a self-healing edit from breaking working code (autonomous misevolution)?**  
  **A:** Before any repair or user edit runs, `DeterministicGate.create_snapshot()` backs up the project code tree to `.snapshot_project/`. After the edit, `verify_and_gate()` runs native syntax/compilation + runtime execution + optional `pytest`. Any failure triggers `restore_snapshot()` automatically.
* **Q3: How does the Reviewer AI improve without expensive GPU fine-tuning?**  
  **A:** Through **In-Context Two-Tier Memory (`memory_rules.json`)**: user edits (`[E]`), meta-feedback (`[M]`), false-positive rejections (`[R]`), and historical high-confidence reviews are classified into `UNIVERSAL` or `TASK_SPECIFIC` rules, gated (`confidence >= 0.70`, Jaccard `< 0.78`), and dynamically injected into `CodingAgent` and `ReviewerAgent` prompts.
* **Q4: Why separate `UNIVERSAL` and `TASK_SPECIFIC` rules?**  
  **A:** Without scoping, a project-specific constraint like *"Use MongoDB in this project"* would pollute unrelated tasks (e.g., a standalone Java algorithm). Separating scopes keeps general engineering habits global while isolating stack/domain constraints to `source_project_id`.
* **Q5: What happens if a requested language's compiler is not installed on the PC?**  
  **A:** `LanguageRunner.check_toolchain()` checks `shutil.which(...)` on `PATH` and returns an explicit `ERROR` (`exit_code=127`) naming the missing compiler/runtime (e.g., `rustc`, `go`), never crashing or silently substituting Python.
* **Q6: What are the current limitations of the system?**  
  **A:** Execution relies on locally installed compilers/runtimes (`PATH`), sandboxed programs run with a bounded subprocess timeout (default `15s`, max `30s`) rather than OS/Docker container virtualization, and Reviewer PRM scores (`overall_process_score`, `confidence_score`) come from LLM evaluation anchored by deterministic pre-scans rather than a trained reward-model checkpoint.

## 9. Academic Citations & References

1. **OpenHands (Sandboxed Event-Stream Architecture)**  
   Xingyao Wang, Boxuan Li, Yufan Song, Frank F. Xu, Xiangru Tang, Mingchen Zhuge, Jiayi Pan, Yueqi Song, Bowen Li, Jaskirat Singh, Hoang H. Tran, Fuqiang Li, Ren Ma, Mingzhang Zheng, Bill Qian, Yanjun Shao, Niklas Muennighoff, Yizhe Zhang, Binyuan Hui, Junyang Lin, Robert Brennan, Hao Peng, Heng Ji, and Graham Neubig. 2024. *OpenHands: An Open Platform for AI Software Developers as Generalist Agents*. arXiv preprint [arXiv:2407.16741](https://arxiv.org/abs/2407.16741).

2. **RepairAgent (Autonomous FSM & Confidence-Gated Program Repair)**  
   Islem Bouzenia, Premkumar Devanbu, and Michael Pradel. 2024. *RepairAgent: An Autonomous, LLM-Based Agent for Program Repair*. arXiv preprint [arXiv:2403.17134](https://arxiv.org/abs/2403.17134).

3. **Understanding Software Engineering Agents (TAR Trajectory Evaluation & Failure Taxonomy)**  
   Islem Bouzenia and Michael Pradel. 2025. *Understanding Software Engineering Agents: A Study of Thought-Action-Result Trajectories*. arXiv preprint [arXiv:2506.18824](https://arxiv.org/abs/2506.18824).

4. **AutoCodeRover (AST Context Retrieval & Automated Patch Validation)**  
   Yuntong Zhang, Haifeng Ruan, Zhiyu Fan, and Abhik Roychoudhury. 2024. *AutoCodeRover: Autonomous Program Improvement*. In Proceedings of the 33rd ACM SIGSOFT International Symposium on Software Testing and Analysis (ISSTA 2024), [arXiv:2404.05427](https://arxiv.org/abs/2404.05427).

5. **SWE-agent (Agent-Computer Interface Design & Linter-Guarded Atomic Tools)**  
   John Yang, Carlos E. Jimenez, Alexander Wettig, Kilian Lieret, Shunyu Yao, Karthik Narasimhan, and Ofir Press. 2024. *SWE-agent: Agent-Computer Interfaces Enable Automated Software Engineering*. In Advances in Neural Information Processing Systems (NeurIPS 2024), [arXiv:2405.15793](https://arxiv.org/abs/2405.15793).

6. **Core Open-Source Frameworks & Runtime Documentation**  
   * Google DeepMind. 2026. *Gemma 4 Open-Weight Model Family on Ollama*. [https://ollama.com/library/gemma4](https://ollama.com/library/gemma4) and [https://ai.google.dev/gemma/docs/integrations/ollama](https://ai.google.dev/gemma/docs/integrations/ollama).  
   * Pydantic Team. 2026. *Pydantic v2 Data Validation and JSON Schema Enforcement*. [https://docs.pydantic.dev/latest/](https://www.google.com/search?q=https://docs.pydantic.dev/latest/).  
   * Cloudflare. 2026. *TryCloudflare Keyless Quick Tunnels (`cloudflared`)*. [https://developers.cloudflare.com/cloudflare-one/connections/connect-networks/do-more-with-tunnels/trycloudflare/](https://developers.cloudflare.com/cloudflare-one/connections/connect-networks/do-more-with-tunnels/trycloudflare/).
