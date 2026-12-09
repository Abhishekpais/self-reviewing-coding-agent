import json
import os
import time
from typing import Optional, Type, TypeVar

from dotenv import load_dotenv
from google import genai
from google.genai import types
from pydantic import BaseModel
import requests

from core.config import COLAB_OLLAMA_URL, OLLAMA_MODEL

load_dotenv()

_ACTIVE_PROVIDER: str = os.getenv("LLM_PROVIDER", "gemma").strip().lower()
if _ACTIVE_PROVIDER not in ("gemma", "gemini"):
    _ACTIVE_PROVIDER = "gemma"

_DEFAULT_FAST_GEMINI_MODELS = (
    "gemini-3.1-flash-lite",
    "gemini-3.5-flash",
    "gemini-3.5-flash-lite",
    "gemini-3.6-flash",
)


def set_active_provider(provider: str) -> None:
    """Switch active LLM backend globally for the current CLI run."""
    global _ACTIVE_PROVIDER
    provider = provider.strip().lower()
    if provider not in ("gemma", "gemini"):
        raise ValueError(f"Unsupported provider '{provider}'. Use 'gemma' or 'gemini'.")
    _ACTIVE_PROVIDER = provider


def get_active_provider() -> str:
    return _ACTIVE_PROVIDER


T = TypeVar("T", bound=BaseModel)


class OllamaColabClient:
    """Dual-backend structured LLM client for Colab Ollama (Gemma) and Gemini Flash API."""

    def __init__(
        self,
        base_url: str = COLAB_OLLAMA_URL,
        model: str = OLLAMA_MODEL,
        timeout_sec: Optional[int] = None,
    ) -> None:
        self.base_url = (base_url or "").rstrip("/")
        self.model = model
        self.timeout_sec = timeout_sec or int(os.getenv("OLLAMA_TIMEOUT_SEC", "60"))
        self._resolved_model: Optional[str] = None
        self.gemini_model = os.getenv("GEMINI_MODEL", "gemini-3.1-flash-lite").strip()
        self.gemini_timeout_ms = int(os.getenv("GEMINI_TIMEOUT_SEC", "15")) * 1000
        self._preferred_gemini_model: Optional[str] = None
        self._gemini_client: Optional[genai.Client] = None

    def _ensure_ollama_configured(self) -> None:
        if not self.base_url or "replace-with-your-tunnel" in self.base_url:
            raise RuntimeError(
                "COLAB_OLLAMA_URL is not configured in .env! "
                "Update COLAB_OLLAMA_URL from Colab Cell 2 or select Gemini Flash [2]."
            )

    def get_installed_models(self) -> list[str]:
        """Fetch the list of models currently installed on the Colab Ollama server."""
        self._ensure_ollama_configured()
        try:
            resp = requests.get(f"{self.base_url}/api/tags", timeout=(8, 12))
            resp.raise_for_status()
            return [m.get("name", "") for m in resp.json().get("models", []) if m.get("name")]
        except requests.RequestException as exc:
            raise RuntimeError(
                f"Cannot reach Colab Ollama server at {self.base_url}/api/tags ({exc}). "
                "Check that your Google Colab notebook is running and update COLAB_OLLAMA_URL in .env if Colab restarted."
            ) from exc

    def resolve_active_model(self) -> str:
        """Ensure self.model matches an installed model on the Colab server to prevent 404 errors."""
        if self._resolved_model:
            return self._resolved_model

        installed = self.get_installed_models()
        if not installed:
            raise RuntimeError(
                f"Connected to {self.base_url}, but 0 models are installed in Ollama! "
                "Re-run Cell 1 in Google Colab to pull gemma4:e4b / gemma4:12b."
            )

        if self.model in installed:
            self._resolved_model = self.model
            return self._resolved_model

        # Check prefix match (e.g. 'gemma4:e4b' vs 'gemma4:latest') or pick first installed model
        for candidate in installed:
            if candidate.startswith(self.model.split(":")[0]):
                print(f"[OllamaColabClient] Auto-matched model '{self.model}' -> '{candidate}' on Colab.")
                self._resolved_model = candidate
                return self._resolved_model

        print(f"[OllamaColabClient] Model '{self.model}' not found in {installed}. Using '{installed[0]}' instead.")
        self._resolved_model = installed[0]
        return self._resolved_model

    def health_check(self) -> bool:
        active = self.resolve_active_model()
        print(f"[OllamaColabClient] Connected to {self.base_url} | Active Model: {active}")
        return True

    def _get_gemini_client(self) -> genai.Client:
        if self._gemini_client is None:
            api_key = os.getenv("GEMINI_API_KEY")
            if not api_key:
                raise RuntimeError(
                    "GEMINI_API_KEY is missing. Add it to your .env file before selecting Gemini Flash."
                )
            # Disable SDK internal retries (which sleep on Retry-After: 30 during 503 spikes)
            # and bound each request tightly so fallback happens immediately.
            self._gemini_client = genai.Client(
                api_key=api_key,
                http_options={
                    "timeout": self.gemini_timeout_ms,
                    "retry_options": {"attempts": 1},
                },
            )
        return self._gemini_client

    def _get_gemini_candidate_models(self) -> list[str]:
        candidates: list[str] = []
        if self._preferred_gemini_model:
            candidates.append(self._preferred_gemini_model)
        if self.gemini_model not in candidates:
            candidates.append(self.gemini_model)
        for fallback in _DEFAULT_FAST_GEMINI_MODELS:
            if fallback not in candidates:
                candidates.append(fallback)
        return candidates

    @staticmethod
    def _build_gemini_config(
        model_name: str,
        system_prompt: str,
        response_model: Type[T],
        temperature: float,
        disable_thinking: bool = True,
    ) -> types.GenerateContentConfig:
        thinking_config: Optional[types.ThinkingConfig] = None
        if disable_thinking:
            if "3.1" in model_name or "2.5" in model_name:
                thinking_config = types.ThinkingConfig(thinking_budget=0)
            elif any(ver in model_name for ver in ("3.5", "3.6", "3.7")):
                thinking_config = types.ThinkingConfig(thinking_level="MINIMAL")

        return types.GenerateContentConfig(
            system_instruction=system_prompt,
            temperature=temperature,
            response_mime_type="application/json",
            response_schema=response_model,
            thinking_config=thinking_config,
        )

    def _call_gemini_structured(
        self,
        system_prompt: str,
        user_prompt: str,
        response_model: Type[T],
        temperature: float = 0.1,
        max_retries: int = 2,
    ) -> T:
        client = self._get_gemini_client()
        candidates = self._get_gemini_candidate_models()
        last_err: Optional[Exception] = None

        for attempt in range(1, max_retries + 1):
            for model_name in candidates:
                for disable_thinking in (True, False):
                    try:
                        config = self._build_gemini_config(
                            model_name=model_name,
                            system_prompt=system_prompt,
                            response_model=response_model,
                            temperature=temperature,
                            disable_thinking=disable_thinking,
                        )
                        resp = client.models.generate_content(
                            model=model_name,
                            contents=user_prompt,
                            config=config,
                        )
                        raw_text = (resp.text or "").strip()
                        if not raw_text:
                            raise ValueError(f"Empty response text from Gemini model '{model_name}'.")
                        if model_name != self.gemini_model and model_name != self._preferred_gemini_model:
                            print(f"[GeminiClient] Switched to '{model_name}' for fast response.", flush=True)
                        self._preferred_gemini_model = model_name
                        return response_model.model_validate_json(raw_text)
                    except Exception as err:
                        last_err = err
                        err_str = str(err)
                        # Only retry the same model without thinking_config if it rejected thinking settings
                        if disable_thinking and "400" in err_str and "thinking" in err_str.lower():
                            continue
                        break

            if attempt < max_retries:
                time.sleep(1.5)

        raise RuntimeError(
            f"Failed Gemini structured call across {candidates} after {max_retries} attempts: {last_err}"
        )

    def _call_ollama_streaming(self, payload: dict, response_model: Type[T]) -> T:
        """Stream /api/chat NDJSON chunks so Cloudflare tunnels never hit the 100s non-streaming timeout."""
        chunks: list[str] = []
        with requests.post(
            f"{self.base_url}/api/chat",
            json=payload,
            stream=True,
            timeout=(10, self.timeout_sec),
        ) as resp:
            if resp.status_code != 200:
                body = resp.text[:400]
                raise RuntimeError(f"HTTP {resp.status_code} from {self.base_url}/api/chat: {body}")

            for line in resp.iter_lines(decode_unicode=True):
                if not line:
                    continue
                data = json.loads(line)
                if data.get("error"):
                    raise RuntimeError(f"Ollama error: {data['error']}")
                piece = data.get("message", {}).get("content", "")
                if piece:
                    chunks.append(piece)
                if data.get("done"):
                    break

        raw_content = "".join(chunks).strip()
        if not raw_content:
            raise ValueError("Ollama returned an empty response.")
        return response_model.model_validate_json(raw_content)

    def chat_structured(
        self,
        system_prompt: str,
        user_prompt: str,
        response_model: Type[T],
        temperature: float = 0.1,
        max_retries: int = 2,
    ) -> T:
        """Query the active provider (Gemini Flash API or Colab Ollama) with strict JSON schema output."""
        if get_active_provider() == "gemini":
            return self._call_gemini_structured(
                system_prompt=system_prompt,
                user_prompt=user_prompt,
                response_model=response_model,
                temperature=temperature,
                max_retries=max_retries,
            )

        active_model = self.resolve_active_model()
        payload = {
            "model": active_model,
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
            "stream": True,
            "keep_alive": -1,
            "format": response_model.model_json_schema(),
            "options": {
                "temperature": temperature,
                "num_ctx": int(os.getenv("OLLAMA_NUM_CTX", "4096")),
                "num_predict": int(os.getenv("OLLAMA_NUM_PREDICT", "2048")),
            },
        }

        last_err: Optional[Exception] = None
        for attempt in range(1, max_retries + 1):
            try:
                return self._call_ollama_streaming(payload, response_model)
            except requests.ConnectionError as exc:
                # Tunnel is dead/unreachable: fail immediately instead of sleeping and retrying.
                raise RuntimeError(
                    f"Colab Ollama tunnel is unreachable at {self.base_url} ({exc}). "
                    "Update COLAB_OLLAMA_URL in .env or switch to Gemini Flash [2]."
                ) from exc
            except Exception as exc:
                last_err = exc
                err_str = str(exc)
                if "HTTP 404" in err_str or "HTTP 530" in err_str:
                    raise RuntimeError(
                        f"Colab Ollama tunnel unavailable ({err_str}). "
                        "Restart Colab Cell 2 and update COLAB_OLLAMA_URL in .env, or use Gemini Flash [2]."
                    ) from exc
                if attempt < max_retries:
                    time.sleep(1.5)

        raise RuntimeError(f"Failed structured LLM call after {max_retries} attempts: {last_err}")