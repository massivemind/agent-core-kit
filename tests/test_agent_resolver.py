"""The agent resolver behind the gated_models ask finds every definition Claude Code can load (its subagent and plugin
documentation, read 27.11.2026): .claude/agents and ~/.claude/agents with their subfolders (scanned recursively; the
name: field is the identity), plugin agents as plugin:name (agents/ with subfolders joined by colons, and files a
plugin.json lists), files that start with a byte order mark, and the built-in agents with their documented models.
A named agent that nothing defines is unknown: the guard asks instead of assuming inherit."""
import json
import os
import shutil
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from helpers import TEST_CONFIG, make_local, run_hook  # noqa: E402


def agent_file(folder, name, model, bom=False, filename=None):
    os.makedirs(folder, exist_ok=True)
    text = '---\nname: %s\ndescription: test role\n%s---\nDo the work.\n' % (name, 'model: %s\n' % model if model else '')
    with open(os.path.join(folder, (filename or name) + '.md'), 'w', encoding='utf-8') as fh:
        fh.write(('﻿' if bom else '') + text)


class Resolver(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix='akit-resolve-')
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.home = os.path.join(self.tmp, 'home')
        self.project = os.path.join(self.tmp, 'project')
        os.makedirs(os.path.join(self.project, '.git'))
        os.makedirs(self.home)
        self.agents = os.path.join(self.project, '.claude', 'agents')
        self.plugins = os.path.join(self.home, '.claude', 'plugins')

    def agent(self, tool_input, gated=('fable',), **env):
        local = make_local(dict(TEST_CONFIG, gated_models=list(gated)))
        self.addCleanup(shutil.rmtree, local, True)
        env = dict({'HOME': self.home, 'CLAUDE_CODE_SUBAGENT_MODEL': '', 'ANTHROPIC_MODEL': '',
                    'ANTHROPIC_DEFAULT_OPUS_MODEL': '', 'CLAUDE_CONFIG_DIR': '', 'CLAUDE_CODE_PLUGIN_CACHE_DIR': ''},
                   **env)
        out = run_hook('guard.py', {'tool_name': 'Agent', 'tool_input': tool_input, 'cwd': self.project}, env=env,
                       local=local)
        return (out['hookSpecificOutput']['permissionDecision'], out['hookSpecificOutput']['permissionDecisionReason']) \
            if out else (None, '')

    def test_definitions_in_subfolders_of_agents_are_found(self):
        agent_file(os.path.join(self.agents, 'team'), 'nested', 'fable')
        agent_file(os.path.join(self.home, '.claude', 'agents', 'deep', 'er'), 'night-owl', 'claude-fable-5-1')
        agent_file(os.path.join(self.agents, 'team'), 'nested-sonnet', 'sonnet')
        for kind in ('nested', 'night-owl'):  # found and read: the gated-model message, not the unknown-agent one
            decision, why = self.agent({'subagent_type': kind})
            self.assertEqual(decision, 'ask', kind)
            self.assertIn('fable is gated', why, kind)
        self.assertEqual(self.agent({'subagent_type': 'nested-sonnet'}), (None, ''))  # found, so it is not unknown

    def test_a_definition_with_a_byte_order_mark_is_read(self):
        agent_file(self.agents, 'bom', 'fable', bom=True)
        self.assertEqual(self.agent({'subagent_type': 'bom'})[0], 'ask')

    def test_the_name_field_is_the_identity(self):
        agent_file(self.agents, 'renamed', 'fable', filename='some-file')
        self.assertEqual(self.agent({'subagent_type': 'renamed'})[0], 'ask')

    def test_plugin_agents_resolve_by_plugin_and_name(self):
        version = os.path.join(self.plugins, 'cache', 'market', 'toolbox', '1.2.0')
        agent_file(os.path.join(version, 'agents'), 'helper', 'fable')
        agent_file(os.path.join(version, 'agents', 'review'), 'sec', 'fable')
        agent_file(os.path.join(version, 'agents'), 'quick', 'sonnet')
        for kind in ('toolbox:helper', 'toolbox:review:sec'):  # the gated-model message, not the unknown-agent one
            decision, why = self.agent({'subagent_type': kind})
            self.assertEqual(decision, 'ask', kind)
            self.assertIn('fable is gated', why, kind)
        self.assertEqual(self.agent({'subagent_type': 'toolbox:quick'}), (None, ''))  # found in the plugin

    def test_plugin_install_paths_and_manifest_agent_lists_are_followed(self):
        root = os.path.join(self.tmp, 'elsewhere', 'kit-plugin')
        os.makedirs(os.path.join(root, '.claude-plugin'))
        with open(os.path.join(root, '.claude-plugin', 'plugin.json'), 'w') as fh:
            json.dump({'name': 'crew', 'agents': ['./custom/lead.md']}, fh)
        agent_file(os.path.join(root, 'custom'), 'lead', 'fable')
        os.makedirs(self.plugins)
        with open(os.path.join(self.plugins, 'installed_plugins.json'), 'w') as fh:
            json.dump({'version': 2, 'plugins': {'crew@local': [{'scope': 'user', 'installPath': root}]}}, fh)
        self.assertEqual(self.agent({'subagent_type': 'crew:lead'})[0], 'ask')

    def test_an_agent_nothing_defines_asks(self):
        decision, why = self.agent({'subagent_type': 'nobody-defines-this-zq'})
        self.assertEqual(decision, 'ask')
        self.assertIn('no definition', why)
        self.assertEqual(self.agent({'subagent_type': 'absent-plugin:helper'})[0], 'ask')

    def test_an_unknown_agent_with_an_explicit_model_or_no_gate_passes(self):
        self.assertIsNone(self.agent({'subagent_type': 'nobody-defines-this-zq', 'model': 'sonnet'})[0])
        self.assertIsNone(self.agent({'subagent_type': 'nobody-defines-this-zq'}, gated=())[0])

    def test_built_in_agents_use_their_documented_models(self):
        for kind in ('general-purpose', 'Plan', 'claude', 'statusline-setup', 'claude-code-guide', 'web-fetch'):
            self.assertIsNone(self.agent({'subagent_type': kind}, ANTHROPIC_MODEL='claude-sonnet-5-5')[0], kind)
        # inherit follows the main model; the fixed-model built-ins do not
        self.assertEqual(self.agent({'subagent_type': 'general-purpose'}, ANTHROPIC_MODEL='claude-fable-5-1')[0], 'ask')
        self.assertIsNone(self.agent({'subagent_type': 'claude-code-guide'}, ANTHROPIC_MODEL='claude-fable-5-1')[0])
        self.assertIsNone(self.agent({'subagent_type': 'statusline-setup'}, ANTHROPIC_MODEL='claude-fable-5-1')[0])

    def test_a_definition_replaces_the_built_in_of_the_same_name(self):
        # the kit ships Explore.md on sonnet, which replaces the built-in Explore (main model, or opus)
        self.assertIsNone(self.agent({'subagent_type': 'Explore'}, ANTHROPIC_MODEL='claude-fable-5-1')[0])


if __name__ == '__main__':
    unittest.main()
