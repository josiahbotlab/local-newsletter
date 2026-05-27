"""
Ollama Client for Local LLM Integration

Provides a simple interface to Ollama for newsletter content generation.
Zero recurring costs - runs entirely locally.
"""

import json
import sys
from pathlib import Path
from typing import Any, Generator

import requests

sys.path.insert(0, str(Path(__file__).parent.parent))

from utils.config import get_config
from utils.logging_setup import get_logger


class OllamaClient:
    """
    Client for interacting with local Ollama instance.

    Kronos philosophy: zero recurring costs, everything runs locally.
    """

    def __init__(
        self,
        base_url: str | None = None,
        model: str | None = None,
        timeout: int = 120
    ):
        """
        Initialize Ollama client.

        Args:
            base_url: Ollama API URL (default: http://localhost:11434)
            model: Model to use (default: llama3.1:8b)
            timeout: Request timeout in seconds
        """
        self.logger = get_logger('ollama')

        try:
            config = get_config()
            ollama_config = config.get('ollama', {})
            self.base_url = base_url or ollama_config.get('base_url', 'http://localhost:11434')
            self.model = model or ollama_config.get('models', {}).get('primary', 'llama3.1:8b')
            self.fallback_model = ollama_config.get('models', {}).get('fallback', 'mistral:7b')
            self.temperature = ollama_config.get('temperature', 0.7)
            self.max_tokens = ollama_config.get('max_tokens', 4096)
        except Exception:
            self.base_url = base_url or 'http://localhost:11434'
            self.model = model or 'llama3.1:8b'
            self.fallback_model = 'mistral:7b'
            self.temperature = 0.7
            self.max_tokens = 4096

        self.timeout = timeout

    def is_available(self) -> bool:
        """Check if Ollama is running and accessible."""
        try:
            response = requests.get(
                f"{self.base_url}/api/tags",
                timeout=5
            )
            return response.status_code == 200
        except Exception:
            return False

    def list_models(self) -> list[str]:
        """List available models."""
        try:
            response = requests.get(
                f"{self.base_url}/api/tags",
                timeout=10
            )
            if response.status_code == 200:
                data = response.json()
                return [m['name'] for m in data.get('models', [])]
        except Exception as e:
            self.logger.warning(f"Failed to list models: {e}")
        return []

    def ensure_model(self, model: str | None = None) -> bool:
        """
        Ensure the specified model is available, pulling if necessary.

        Args:
            model: Model name to check/pull

        Returns:
            True if model is available
        """
        model = model or self.model
        available = self.list_models()

        # Check if model is already available (exact or partial match)
        for m in available:
            if model in m or m in model:
                return True

        # Try to pull the model
        self.logger.info(f"Model {model} not found, attempting to pull...")
        try:
            response = requests.post(
                f"{self.base_url}/api/pull",
                json={"name": model},
                timeout=600,  # Pulling can take a while
                stream=True
            )

            for line in response.iter_lines():
                if line:
                    data = json.loads(line)
                    status = data.get('status', '')
                    if status:
                        self.logger.info(f"Pull status: {status}")

            return True

        except Exception as e:
            self.logger.error(f"Failed to pull model {model}: {e}")
            return False

    def generate(
        self,
        prompt: str,
        system: str | None = None,
        model: str | None = None,
        temperature: float | None = None,
        max_tokens: int | None = None,
        stream: bool = False
    ) -> str | Generator[str, None, None]:
        """
        Generate text using Ollama.

        Args:
            prompt: The user prompt
            system: Optional system prompt
            model: Model to use (default: instance default)
            temperature: Generation temperature
            max_tokens: Maximum tokens to generate
            stream: Whether to stream the response

        Returns:
            Generated text (or generator if streaming)
        """
        model = model or self.model
        temperature = temperature if temperature is not None else self.temperature
        max_tokens = max_tokens or self.max_tokens

        payload = {
            "model": model,
            "prompt": prompt,
            "stream": stream,
            "options": {
                "temperature": temperature,
                "num_predict": max_tokens,
            }
        }

        if system:
            payload["system"] = system

        try:
            if stream:
                return self._generate_stream(payload)
            else:
                return self._generate_sync(payload, model)

        except Exception as e:
            self.logger.error(f"Generation failed: {e}")
            raise

    def _generate_sync(self, payload: dict, model: str) -> str:
        """Synchronous generation."""
        response = requests.post(
            f"{self.base_url}/api/generate",
            json=payload,
            timeout=self.timeout
        )

        if response.status_code != 200:
            # Try fallback model
            if model != self.fallback_model:
                self.logger.warning(f"Primary model failed, trying {self.fallback_model}")
                payload["model"] = self.fallback_model
                response = requests.post(
                    f"{self.base_url}/api/generate",
                    json=payload,
                    timeout=self.timeout
                )

        if response.status_code != 200:
            raise Exception(f"Ollama error: {response.status_code} - {response.text}")

        data = response.json()
        return data.get("response", "")

    def _generate_stream(self, payload: dict) -> Generator[str, None, None]:
        """Streaming generation."""
        response = requests.post(
            f"{self.base_url}/api/generate",
            json=payload,
            timeout=self.timeout,
            stream=True
        )

        for line in response.iter_lines():
            if line:
                try:
                    data = json.loads(line)
                    if "response" in data:
                        yield data["response"]
                except json.JSONDecodeError:
                    continue

    def chat(
        self,
        messages: list[dict[str, str]],
        model: str | None = None,
        temperature: float | None = None
    ) -> str:
        """
        Chat completion using Ollama.

        Args:
            messages: List of {"role": "user|assistant|system", "content": "..."}
            model: Model to use
            temperature: Generation temperature

        Returns:
            Assistant's response
        """
        model = model or self.model
        temperature = temperature if temperature is not None else self.temperature

        payload = {
            "model": model,
            "messages": messages,
            "stream": False,
            "options": {
                "temperature": temperature,
            }
        }

        try:
            response = requests.post(
                f"{self.base_url}/api/chat",
                json=payload,
                timeout=self.timeout
            )

            if response.status_code != 200:
                # Try fallback
                if model != self.fallback_model:
                    self.logger.warning(f"Primary model failed, trying {self.fallback_model}")
                    payload["model"] = self.fallback_model
                    response = requests.post(
                        f"{self.base_url}/api/chat",
                        json=payload,
                        timeout=self.timeout
                    )

            if response.status_code != 200:
                raise Exception(f"Ollama error: {response.status_code}")

            data = response.json()
            return data.get("message", {}).get("content", "")

        except Exception as e:
            self.logger.error(f"Chat failed: {e}")
            raise

    def generate_with_json(
        self,
        prompt: str,
        system: str | None = None,
        model: str | None = None
    ) -> dict[str, Any]:
        """
        Generate and parse JSON response.

        Args:
            prompt: Prompt requesting JSON output
            system: System prompt
            model: Model to use

        Returns:
            Parsed JSON as dictionary
        """
        # Add JSON formatting instruction
        json_system = (system or "") + "\n\nIMPORTANT: Respond with valid JSON only. No explanations."

        response = self.generate(
            prompt=prompt,
            system=json_system,
            model=model
        )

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
            self.logger.debug(f"Raw response: {response}")
            return {}


def test_ollama():
    """Test Ollama connection and generation."""
    client = OllamaClient()

    print("Testing Ollama connection...")
    if not client.is_available():
        print("ERROR: Ollama is not running. Start it with: ollama serve")
        return False

    print("Ollama is available!")
    print(f"Available models: {client.list_models()}")

    print(f"\nTesting generation with {client.model}...")
    response = client.generate(
        prompt="Write a one-sentence description of Fresno, California for homeowners.",
        system="You are a friendly local newsletter writer."
    )
    print(f"Response: {response}")

    return True


if __name__ == "__main__":
    test_ollama()
