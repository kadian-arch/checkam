"""Requests run side by side. Each must read its own row: a query from another request never answers in its place."""
import threading

from checkam import store


def test_two_requests_never_get_each_others_row():
    with store._lock:
        for i in range(8):
            store.conn().execute("INSERT OR REPLACE INTO settings VALUES (?, ?)", (f"race-{i}", str(i)))
        store.conn().commit()
    wrong = []

    def read(i):
        for _ in range(1500):
            try:
                row = store.conn().execute("SELECT value FROM settings WHERE key = ?", (f"race-{i}",)).fetchone()
                if row is None or row[0] != str(i):
                    wrong.append((i, row and row[0]))
            except Exception as e:
                wrong.append((i, type(e).__name__))
    people = [threading.Thread(target=read, args=(i,)) for i in range(8)]
    [p.start() for p in people]
    [p.join() for p in people]
    assert wrong == []


def test_what_one_thread_writes_the_next_one_reads():
    seen = []
    store.set_setting("race-w", "new")
    t = threading.Thread(target=lambda: seen.append(store.get_setting("race-w")))
    t.start()
    t.join()
    assert seen == ["new"]
