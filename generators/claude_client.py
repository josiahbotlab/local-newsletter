"""
Claude CLI Client for LLM Integration

Drop-in replacement for OllamaClient that uses the Claude CLI
(claude -p) instead of a local Ollama instance.
"""

import json
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).parent.parent))

from utils.config import get_config
from utils.logging_setup import get_logger


class ClaudeCLIClient:
    """
    Client for generating text via the Claude CLI.

    Uses: claude -p <prompt> --no-input
    """

    def __init__(self, timeout: int = 120):
        self.logger = get_logger('claude_cli')
        self.timeout = timeout

        try:
            config = get_config()
            self.timeout = config.get('claude_cli', {}).get('timeout', timeout)
        except Exception:
            pass

    @property
    def model(self):
        return "claude_cli"

    CLAUDE_BIN = "/home/agent/.nvm/versions/node/v22.22.0/bin/claude"

    def is_available(self) -> bool:
        """Check if the claude CLI is installed and accessible."""
        return Path(self.CLAUDE_BIN).exists() or shutil.which("claude") is not None

    def _run_claude(self, prompt: str, timeout: int | None = None) -> str:
        """Run the claude CLI with the given prompt and return its stdout."""
        timeout = timeout or self.timeout
        claude_bin = self.CLAUDE_BIN if Path(self.CLAUDE_BIN).exists() else "claude"
        try:
            result = subprocess.run(
                [claude_bin, "-p", prompt],
                capture_output=True,
                text=True,
                timeout=timeout,
            )
            if result.returncode != 0:
                self.logger.error(f"Claude CLI error (rc={result.returncode}): {result.stderr[:500]}")
                raise RuntimeError(f"Claude CLI exited with code {result.returncode}: {result.stderr[:200]}")
            return result.stdout.strip()
        except subprocess.TimeoutExpired:
            self.logger.error(f"Claude CLI timed out after {timeout}s")
            raise
        except FileNotFoundError:
            self.logger.error("Claude CLI not found. Install it first.")
            raise

    def generate(
        self,
        prompt: str,
        system: str | None = None,
        model: str | None = None,
        temperature: float | None = None,
        max_tokens: int | None = None,
        stream: bool = False,
    ) -> str:
        """
        Generate text using the Claude CLI.

        Args:
            prompt: The user prompt
            system: Optional system prompt (prepended to prompt)
            model: Ignored (CLI uses its own model)
            temperature: Ignored (CLI manages this)
            max_tokens: Ignored (CLI manages this)
            stream: Ignored (CLI doesn't support streaming)

        Returns:
            Generated text
        """
        full_prompt = prompt
        if system:
            full_prompt = f"{system}\n\n{prompt}"

        return self._run_claude(full_prompt)

    def chat(
        self,
        messages: list[dict[str, str]],
        model: str | None = None,
        temperature: float | None = None,
    ) -> str:
        """
        Chat completion using Claude CLI.

        Flattens messages into a single prompt since the CLI
        doesn't support multi-turn natively.

        Args:
            messages: List of {"role": "...", "content": "..."}
            model: Ignored
            temperature: Ignored

        Returns:
            Assistant's response
        """
        parts = []
        for msg in messages:
            role = msg.get("role", "user")
            content = msg.get("content", "")
            if role == "system":
                parts.insert(0, content)
            elif role == "user":
                parts.append(content)
            elif role == "assistant":
                parts.append(f"[Previous assistant response: {content}]")

        full_prompt = "\n\n".join(parts)
        return self._run_claude(full_prompt)

    def generate_with_json(
        self,
        prompt: str,
        system: str | None = None,
        model: str | None = None,
    ) -> dict[str, Any]:
        """
        Generate and parse JSON response.

        Args:
            prompt: Prompt requesting JSON output
            system: System prompt
            model: Ignored

        Returns:
            Parsed JSON as dictionary
        """
        json_system = (system or "") + "\n\nIMPORTANT: Respond with valid JSON only. No explanations."

        response = self.generate(prompt=prompt, system=json_system)

        # Try to extract JSON from response
        response = response.strip()

        # Handle markdown code blocks
        if "```json" in response:
            start = response.find("```json") + 7
            end = response.find("```", start)
            response = response[start:end].strip()
        elif "```" in response:
            start = response.find("```") + 3
            end = response.find("```", start)
            response = response[start:end].strip()

        try:
            return json.loads(response)
        except json.JSONDecodeError as e:
            self.logger.warning(f"Failed to parse JSON response: {e}")
            self.logger.debug(f"Raw response: {response[:500]}")
            return {}
