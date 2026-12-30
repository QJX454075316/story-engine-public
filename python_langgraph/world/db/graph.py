"""Fact graph table-domain helpers for WorldStateDB."""

import json
from typing import List


class GraphDBMixin:
    """CRUD helpers for graph_nodes and graph_edges tables."""

    def upsert_graph_node(self, work_id: str, node_data: dict) -> str:
        from ..world_state_db import _now, _uid

        node_id = node_data.get("node_id", _uid("gnode"))
        now = _now()
        with self.write_transaction() as conn:
            existing = conn.execute("SELECT id FROM graph_nodes WHERE id=?", (node_id,)).fetchone()
            if existing:
                conn.execute(
                    "UPDATE graph_nodes SET label=?, properties=?, node_type=? WHERE id=?",
                    (node_data.get("label", ""), json.dumps(node_data.get("properties", {}), ensure_ascii=False),
                     node_data.get("node_type", "event"), node_id),
                )
            else:
                conn.execute(
                    "INSERT INTO graph_nodes (id, work_id, node_type, label, properties, created_at) VALUES (?, ?, ?, ?, ?, ?)",
                    (node_id, work_id, node_data.get("node_type", "event"),
                     node_data.get("label", ""), json.dumps(node_data.get("properties", {}), ensure_ascii=False), now),
                )
        return node_id

    def get_graph_nodes(self, work_id: str, node_type: str = None) -> List[dict]:
        conn = self.get_conn()
        if node_type:
            rows = conn.execute(
                "SELECT * FROM graph_nodes WHERE work_id=? AND node_type=?", (work_id, node_type)
            ).fetchall()
        else:
            rows = conn.execute(
                "SELECT * FROM graph_nodes WHERE work_id=?", (work_id,)
            ).fetchall()
        return [{k: (json.loads(r[k]) if k == "properties" else r[k]) for k in r.keys()} for r in rows]

    def upsert_graph_edge(self, work_id: str, edge_data: dict) -> str:
        from ..world_state_db import _now, _uid

        edge_id = edge_data.get("edge_id", _uid("gedge"))
        now = _now()
        with self.write_transaction() as conn:
            existing = conn.execute("SELECT id FROM graph_edges WHERE id=?", (edge_id,)).fetchone()
            if existing:
                conn.execute(
                    "UPDATE graph_edges SET source_id=?, target_id=?, relation_type=?, properties=? WHERE id=?",
                    (edge_data.get("source_id", ""), edge_data.get("target_id", ""),
                     edge_data.get("relation_type", "connects_to"),
                     json.dumps(edge_data.get("properties", {}), ensure_ascii=False), edge_id),
                )
            else:
                conn.execute(
                    "INSERT INTO graph_edges (id, work_id, source_id, target_id, relation_type, properties, created_at) VALUES (?, ?, ?, ?, ?, ?, ?)",
                    (edge_id, work_id, edge_data.get("source_id", ""), edge_data.get("target_id", ""),
                     edge_data.get("relation_type", "connects_to"),
                     json.dumps(edge_data.get("properties", {}), ensure_ascii=False), now),
                )
        return edge_id

    def get_graph_edges(self, work_id: str) -> List[dict]:
        conn = self.get_conn()
        rows = conn.execute("SELECT * FROM graph_edges WHERE work_id=?", (work_id,)).fetchall()
        return [{k: (json.loads(r[k]) if k == "properties" else r[k]) for k in r.keys()} for r in rows]
