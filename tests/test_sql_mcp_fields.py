"""A matched SQL MCP tool is judged on every string of its input, nested objects and lists included, not on four flat
field names: a connector can carry its SQL under any name."""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from helpers import tool  # noqa: E402

TOOL = 'mcp__db__execute_sql'


class SqlFields(unittest.TestCase):
    def test_sql_under_another_name_is_denied(self):
        for tool_input in ({'command': 'DROP TABLE users'}, {'sqlText': 'truncate table events'},
                           {'body': 'ALTER TABLE t DROP COLUMN email'}):
            self.assertEqual(tool(TOOL, tool_input)[0], 'deny', tool_input)

    def test_nested_sql_is_denied(self):
        for tool_input in ({'params': {'query': 'drop database prod'}},
                           {'statements': ['select 1', 'drop schema public cascade']},
                           {'batch': [{'args': {'text': 'TRUNCATE orders'}}]}):
            self.assertEqual(tool('mcp__Supabase__apply_migration', tool_input)[0], 'deny', tool_input)

    def test_input_nested_deeper_than_the_guard_reads_is_refused(self):
        deep = {'q': 'select 1'}
        for _ in range(200):
            deep = {'next': deep}
        self.assertEqual(tool(TOOL, deep)[0], 'deny')

    def test_reads_still_pass(self):
        for tool_input in ({'params': {'query': 'select * from users'}}, {'statements': ['select 1', 'select 2']},
                           {'project_id': 'x', 'query': 'select count(*) from t', 'limit': 5, 'flags': [True, None]}):
            self.assertIsNone(tool(TOOL, tool_input)[0], tool_input)


if __name__ == '__main__':
    unittest.main()
