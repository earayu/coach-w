"""What the coach knows about an athlete before and between runs (COCH-28).

Reads the runs kept in PostgreSQL (COCH-25) and the coach's long-term memories
(`coach_memories`): `history.py` answers the get_history tool and gathers the numbers for
`card.py`, the short runner profile card put into the coach's instructions when a session
starts; `memories.py` is what remember_preference writes.
"""
