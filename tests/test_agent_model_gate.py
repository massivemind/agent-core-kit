"""gated_models apply to the model a subagent actually runs on: an Agent call without a model is resolved through the
agent's frontmatter (project, user and kit agent folders) and Claude Code's model mapping before the approval check,
so a role that selects a gated model asks just like an explicit model does."""
import os
import shutil
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from helpers import TEST_CONFIG, make_local, run_hook  # noqa: E402


def agent_file(folder, name, model):
    os.makedirs(folder, exist_ok=True)
    with open(os.path.join(folder, name + '.md'), 'w') as fh:
        fh.write('---\nname: %s\ndescription: test role\n%s---\nDo the work.\n' % (name, 'model: %s\n' % model if model else ''))


class AgentModels(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix='akit-agents-')
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.home = os.path.join(self.tmp, 'home')
        self.project = os.path.join(self.tmp, 'project')
        os.makedirs(os.path.join(self.project, '.git'))
        os.makedirs(self.home)

    def agent(self, tool_input, gated=('fable',), **env):
        local = make_local(dict(TEST_CONFIG, gated_models=list(gated)))
        env = dict({'HOME': self.home, 'CLAUDE_CODE_SUBAGENT_MODEL': '', 'ANTHROPIC_DEFAULT_SONNET_MODEL': '',
                    'CLAUDE_CONFIG_DIR': ''}, **env)
        out = run_hook('guard.py', {'tool_name': 'Agent', 'tool_input': tool_input, 'cwd': self.project}, env=env,
                       local=local)
        return out and out['hookSpecificOutput']['permissionDecision']

    def test_a_kit_role_that_selects_a_gated_model_asks(self):
        self.assertEqual(self.agent({'subagent_type': 'reviewer', 'prompt': 'x'}, gated=('opus',)), 'ask')
        self.assertEqual(self.agent({'subagent_type': 'curator', 'prompt': 'x'}, gated=('opus',)), 'ask')

    def test_project_and_user_agents_are_resolved(self):
        agent_file(os.path.join(self.project, '.claude', 'agents'), 'deep-thinker', 'fable')
        agent_file(os.path.join(self.home, '.claude', 'agents'), 'night-owl', 'claude-fable-5-1')
        self.assertEqual(self.agent({'subagent_type': 'deep-thinker', 'prompt': 'x'}), 'ask')
        self.assertEqual(self.agent({'subagent_type': 'night-owl', 'prompt': 'x'}), 'ask')

    def test_the_project_definition_wins_over_the_user_one(self):
        agent_file(os.path.join(self.project, '.claude', 'agents'), 'helper', 'fable')
        agent_file(os.path.join(self.home, '.claude', 'agents'), 'helper', 'sonnet')
        self.assertEqual(self.agent({'subagent_type': 'helper', 'prompt': 'x'}), 'ask')

    def test_an_unpinned_agent_follows_the_subagent_default_and_the_alias_mapping(self):
        agent_file(os.path.join(self.project, '.claude', 'agents'), 'plain', None)
        agent_file(os.path.join(self.project, '.claude', 'agents'), 'aliased', 'sonnet')
        self.assertEqual(self.agent({'subagent_type': 'plain', 'prompt': 'x'}, CLAUDE_CODE_SUBAGENT_MODEL='fable'), 'ask')
        self.assertEqual(self.agent({'subagent_type': 'aliased', 'prompt': 'x'},
                                    ANTHROPIC_DEFAULT_SONNET_MODEL='claude-fable-5-1'), 'ask')

    def test_ungated_models_and_an_explicit_model_pass(self):
        agent_file(os.path.join(self.project, '.claude', 'agents'), 'quick', 'sonnet')
        self.assertIsNone(self.agent({'subagent_type': 'quick', 'prompt': 'x'}))
        self.assertIsNone(self.agent({'subagent_type': 'reviewer', 'model': 'sonnet', 'prompt': 'x'}, gated=('opus',)))
        # a name, never a path: nothing is read outside the agent folders, and a name nothing defines asks
        self.assertEqual(self.agent({'subagent_type': '../../etc/passwd', 'prompt': 'x'}), 'ask')
        self.assertIsNone(self.agent({'subagent_type': 'worker', 'prompt': 'x'}))


if __name__ == '__main__':
    unittest.main()
