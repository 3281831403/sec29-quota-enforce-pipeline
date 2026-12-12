"""Bounded store for answered row lists.

Keys are the triple a caller asks with.  A stored list never leaves the store by
reference: take and hold both copy the rows, so a caller that edits what it
received (or the row dicts inside it) cannot steer a later answer.  The oldest
key leaves once the store is full; a capacity of zero stores nothing.
"""

from __future__ import annotations

from collections import OrderedDict


class Memo:
    """A bounded LRU store for assembled answers."""

    def __init__(self, capacity=4):
        self.capacity = int(capacity)
        self._items = OrderedDict()
        self.hits = 0
        self.misses = 0

    @staticmethod
    def _copy_rows(rows):
        # Rows are flat dicts of immutable values; a shallow copy of each row
        # plus a fresh outer list fully isolates caller and store.
        return [dict(row) for row in rows]

    def take(self, key):
        if key in self._items:
            self.hits += 1
            self._items.move_to_end(key)
            return self._copy_rows(self._items[key])
        self.misses += 1
        return None

    def hold(self, key, rows):
        if self.capacity <= 0:
            return
        if key in self._items:
            self._items.move_to_end(key)
        self._items[key] = self._copy_rows(rows)
        while len(self._items) > self.capacity:
            self._items.popitem(last=False)

    def stats(self):
        return {"hits": self.hits, "misses": self.misses, "size": len(self._items)}
