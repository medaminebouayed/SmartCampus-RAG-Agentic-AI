"""Package du client LLM local (Ollama)."""

from app.llm.ollama_client import OllamaClient, OllamaError

__all__ = ["OllamaClient", "OllamaError"]
