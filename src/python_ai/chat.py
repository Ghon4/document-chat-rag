def build_mock_reply(message: str) -> str:
    """Return a deterministic mock acknowledgment for the given message."""
    return f"Mock reply: I received your message ({len(message)} characters)."
