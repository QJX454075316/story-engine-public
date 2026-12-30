"""Document snapshot table-domain helpers for WorldStateDB."""

import json
from typing import List, Optional


class DocumentDBMixin:
    """CRUD helpers for profiles and document snapshot tables."""

    def save_character_profile(self, work_id: str, name: str, profile_data: dict) -> str:
        """Insert or update a character profile. Returns the profile id."""
        from ..world_state_db import _now, _uid

        self.ensure_work(work_id)
        now = _now()
        with self.write_transaction() as conn:
            existing = conn.execute(
                "SELECT id, version FROM character_profiles WHERE work_id = ? AND name = ?",
                (work_id, name),
            ).fetchone()
            if existing:
                new_version = existing["version"] + 1
                conn.execute(
                    "UPDATE character_profiles SET profile_data = ?, version = ?, updated_at = ? WHERE id = ?",
                    (json.dumps(profile_data, ensure_ascii=False), new_version, now, existing["id"]),
                )
                return existing["id"]
            else:
                pid = _uid("charprof")
                conn.execute(
                    "INSERT INTO character_profiles (id, work_id, name, profile_data, version, created_at, updated_at) VALUES (?, ?, ?, ?, 1, ?, ?)",
                    (pid, work_id, name, json.dumps(profile_data, ensure_ascii=False), now, now),
                )
                return pid

    def get_character_profiles(self, work_id: str) -> List[dict]:
        """Get all character profiles for a work."""
        rows = self.get_conn().execute(
            "SELECT * FROM character_profiles WHERE work_id = ? ORDER BY name",
            (work_id,),
        ).fetchall()
        return [{
            "id": r["id"], "work_id": r["work_id"], "name": r["name"],
            "profile_data": json.loads(r["profile_data"]),
            "version": r["version"],
            "created_at": r["created_at"], "updated_at": r["updated_at"],
        } for r in rows]

    def get_character_profile(self, work_id: str, name: str) -> Optional[dict]:
        """Get a single character profile by name."""
        row = self.get_conn().execute(
            "SELECT * FROM character_profiles WHERE work_id = ? AND name = ?",
            (work_id, name),
        ).fetchone()
        if row is None:
            return None
        return {
            "id": row["id"], "work_id": row["work_id"], "name": row["name"],
            "profile_data": json.loads(row["profile_data"]),
            "version": row["version"],
            "created_at": row["created_at"], "updated_at": row["updated_at"],
        }

    def delete_character_profile(self, work_id: str, name: str) -> bool:
        with self.write_transaction() as conn:
            conn.execute(
                "DELETE FROM character_profiles WHERE work_id = ? AND name = ?", (work_id, name)
            )
        return True

    def save_worldview(self, work_id: str, worldview_data: dict) -> str:
        """Save a worldview snapshot. Returns the snapshot id."""
        from ..world_state_db import _now, _uid

        self.ensure_work(work_id)
        now = _now()
        with self.write_transaction() as conn:
            # Get latest version
            row = conn.execute(
                "SELECT MAX(version) as max_ver FROM worldview_snapshots WHERE work_id = ?",
                (work_id,),
            ).fetchone()
            new_version = (row["max_ver"] or 0) + 1
            sid = _uid("wv")
            conn.execute(
                "INSERT INTO worldview_snapshots (id, work_id, worldview_data, version, created_at) VALUES (?, ?, ?, ?, ?)",
                (sid, work_id, json.dumps(worldview_data, ensure_ascii=False), new_version, now),
            )
        return sid

    def get_worldview(self, work_id: str) -> Optional[dict]:
        """Get the latest worldview snapshot."""
        row = self.get_conn().execute(
            "SELECT * FROM worldview_snapshots WHERE work_id = ? ORDER BY version DESC LIMIT 1",
            (work_id,),
        ).fetchone()
        if row is None:
            return None
        return {
            "id": row["id"], "work_id": row["work_id"],
            "worldview_data": json.loads(row["worldview_data"]),
            "version": row["version"], "created_at": row["created_at"],
        }

    def get_worldview_versions(self, work_id: str) -> List[dict]:
        """Get all worldview versions."""
        rows = self.get_conn().execute(
            "SELECT * FROM worldview_snapshots WHERE work_id = ? ORDER BY version DESC",
            (work_id,),
        ).fetchall()
        return [{
            "id": r["id"], "work_id": r["work_id"],
            "worldview_data": json.loads(r["worldview_data"]),
            "version": r["version"], "created_at": r["created_at"],
        } for r in rows]

    def save_timeline(self, work_id: str, timeline_data: dict) -> str:
        """Save a timeline snapshot. Returns the snapshot id."""
        from ..world_state_db import _now, _uid

        self.ensure_work(work_id)
        now = _now()
        with self.write_transaction() as conn:
            row = conn.execute(
                "SELECT MAX(version) as max_ver FROM timeline_snapshots WHERE work_id = ?",
                (work_id,),
            ).fetchone()
            new_version = (row["max_ver"] or 0) + 1
            sid = _uid("tl")
            conn.execute(
                "INSERT INTO timeline_snapshots (id, work_id, timeline_data, version, created_at) VALUES (?, ?, ?, ?, ?)",
                (sid, work_id, json.dumps(timeline_data, ensure_ascii=False), new_version, now),
            )
        return sid

    def get_timeline(self, work_id: str) -> Optional[dict]:
        """Get the latest timeline snapshot."""
        row = self.get_conn().execute(
            "SELECT * FROM timeline_snapshots WHERE work_id = ? ORDER BY version DESC LIMIT 1",
            (work_id,),
        ).fetchone()
        if row is None:
            return None
        return {
            "id": row["id"], "work_id": row["work_id"],
            "timeline_data": json.loads(row["timeline_data"]),
            "version": row["version"], "created_at": row["created_at"],
        }

    def get_timeline_versions(self, work_id: str) -> List[dict]:
        """Get all timeline versions."""
        rows = self.get_conn().execute(
            "SELECT * FROM timeline_snapshots WHERE work_id = ? ORDER BY version DESC",
            (work_id,),
        ).fetchall()
        return [{
            "id": r["id"], "work_id": r["work_id"],
            "timeline_data": json.loads(r["timeline_data"]),
            "version": r["version"], "created_at": r["created_at"],
        } for r in rows]

    def save_outline(self, work_id: str, outline_data: dict) -> str:
        """Save an outline snapshot. Returns the snapshot id."""
        from ..world_state_db import _now, _uid

        self.ensure_work(work_id)
        now = _now()
        with self.write_transaction() as conn:
            row = conn.execute(
                "SELECT MAX(version) as max_ver FROM outline_snapshots WHERE work_id = ?",
                (work_id,),
            ).fetchone()
            new_version = (row["max_ver"] or 0) + 1
            sid = _uid("ol")
            conn.execute(
                "INSERT INTO outline_snapshots (id, work_id, outline_data, version, created_at) VALUES (?, ?, ?, ?, ?)",
                (sid, work_id, json.dumps(outline_data, ensure_ascii=False), new_version, now),
            )
        return sid

    def get_outline(self, work_id: str) -> Optional[dict]:
        """Get the latest outline snapshot."""
        row = self.get_conn().execute(
            "SELECT * FROM outline_snapshots WHERE work_id = ? ORDER BY version DESC LIMIT 1",
            (work_id,),
        ).fetchone()
        if row is None:
            return None
        return {
            "id": row["id"], "work_id": row["work_id"],
            "outline_data": json.loads(row["outline_data"]),
            "version": row["version"], "created_at": row["created_at"],
        }

    def get_outline_versions(self, work_id: str) -> List[dict]:
        """Get all outline versions."""
        rows = self.get_conn().execute(
            "SELECT * FROM outline_snapshots WHERE work_id = ? ORDER BY version DESC",
            (work_id,),
        ).fetchall()
        return [{
            "id": r["id"], "work_id": r["work_id"],
            "outline_data": json.loads(r["outline_data"]),
            "version": r["version"], "created_at": r["created_at"],
        } for r in rows]
