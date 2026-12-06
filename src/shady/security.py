"""Bounded, thread-safe sliding-window request limiter."""
from collections import deque
from threading import Lock
from time import monotonic


class RateLimiter:
    def __init__(self, limit=30, window=60, max_clients=4096, clock=monotonic):
        if min(limit, window, max_clients) <= 0:
            raise ValueError("Rate limits must be positive")
        self.limit = limit
        self.window = window
        self.max_clients = max_clients
        self.clock = clock
        self.clients = {}
        self.lock = Lock()

    def allow(self, client):
        with self.lock:
            now = self.clock()
            for key in list(self.clients):
                if now - self.clients[key][-1] >= self.window:
                    del self.clients[key]
            if client not in self.clients:
                if len(self.clients) >= self.max_clients:
                    return False
                self.clients[client] = deque()
            history = self.clients[client]
            while history and now - history[0] >= self.window:
                history.popleft()
            if len(history) >= self.limit:
                return False
            history.append(now)
            return True
