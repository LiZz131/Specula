"""A lease that one client holds at a time."""

import threading


class Lease:
    def __init__(self, ttl):
        self.ttl = ttl
        self.owner = None
        self.until = 0
        self.lock = threading.Lock()

    def acquire(self, client, now):
        """Take the lease if it is free or has run out. Returns the time until which CLIENT holds it, or None."""
        with self.lock:
            if self.owner is not None and self.owner != client and now < self.until:
                return None
            self.owner = client
            self.until = now + self.ttl
            return self.until

    def release(self, client):
        with self.lock:
            if self.owner == client:
                self.owner = None

    def renew(self, client, now):
        """Hold the lease longer without giving it up. Returns the new end, or None if CLIENT lost the lease."""
        if self.owner != client:
            return None
        with self.lock:
            self.until = now + self.ttl
            return self.until
