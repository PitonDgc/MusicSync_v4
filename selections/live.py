"""Live-события модуля «Подборки» через общую SSE-шину events.hub."""
import events


def emit_updated(day=None, **extra):
    events.hub.emit("selections_updated", day=day, **extra)


def emit_progress(day, stage, done, total, message=""):
    events.hub.emit(
        "selections_progress",
        day=day, stage=stage, done=done, total=total, message=message,
    )
