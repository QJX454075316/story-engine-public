#!/usr/bin/env python3
"""Tests for Python chain registry."""

import unittest

from python_langgraph.task.chain_registry import format_chain_registry, get_chain_registry


class ChainRegistryTest(unittest.TestCase):
    def test_chain_registry_marks_canonical_and_experimental_chains(self):
        registry = get_chain_registry()
        statuses = {item["status"] for item in registry}

        self.assertIn("canonical", statuses)
        self.assertIn("experimental", statuses)
        self.assertIn("legacy_read_only", statuses)
        legacy = [item for item in registry if item["status"] == "legacy_read_only"]
        self.assertTrue(all(item["write_policy"] == "read_only" for item in legacy))
        self.assertTrue(any(item["name"] == "ForeshadowEngine" for item in legacy))
        self.assertIn("Python CLI Main Chain", format_chain_registry())


if __name__ == "__main__":
    unittest.main()
