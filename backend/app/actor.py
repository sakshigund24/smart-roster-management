"""Who is performing the current request (sent by the UI in the X-Actor header). Used for the audit trail."""
from contextvars import ContextVar
from urllib.parse import unquote

DEFAULT_ACTOR = "Operations Manager"
current_actor: ContextVar[str] = ContextVar("actor", default=DEFAULT_ACTOR)


class ActorMiddleware:
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] == "http":
            raw = dict(scope["headers"]).get(b"x-actor", b"").decode("latin-1")
            token = current_actor.set(unquote(raw).strip()[:60] or DEFAULT_ACTOR)
            try:
                await self.app(scope, receive, send)
            finally:
                current_actor.reset(token)
        else:
            await self.app(scope, receive, send)
