"""Потокобезопасная шина событий для SSE-рассылки клиентам."""
import json
import queue
import threading


class EventHub:
    def __init__(self, maxsize=200):
        self._subs = set()
        self._uid = {}
        self._lock = threading.Lock()
        self._maxsize = maxsize

    def subscribe(self, user_id=None):
        q = queue.Queue(maxsize=self._maxsize)
        with self._lock:
            self._subs.add(q)
            self._uid[q] = user_id
        return q

    def unsubscribe(self, q):
        with self._lock:
            self._subs.discard(q)
            self._uid.pop(q, None)

    def emit(self, etype, user_id=None, **data):
        msg = json.dumps({"type": etype, **data}, ensure_ascii=False)
        with self._lock:
            for q in list(self._subs):
                if user_id is not None and self._uid.get(q) not in (None, user_id):
                    continue
                try:
                    q.put_nowait(msg)
                except queue.Full:
                    try:
                        q.get_nowait()
                    except queue.Empty:
                        pass
                    try:
                        q.put_nowait(msg)
                    except queue.Full:
                        pass


hub = EventHub()
