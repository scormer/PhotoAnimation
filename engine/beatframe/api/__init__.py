"""FastAPI + WebSocket local server bridging the headless Python engine and React/TS Studio UI."""

from beatframe.api.server import app, create_app

__all__ = ["app", "create_app"]
