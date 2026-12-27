"""Real, isolated MCP integration scenarios, with per-class geometry disk cache."""
import asyncio
from functools import wraps
import os
from pathlib import Path
import sys
import tempfile
import unittest

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client


class MCPScenarioTestCase(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cache = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cache.cleanup)
        cls.cache = cache.name
        cls.ldraw = Path(os.environ['LDRAW_ROOT']).resolve()


def mcp_scenario(test):
    """Run one async test with its own server, session and in-memory models.

    Only the on-disk geometry cache is reused within a test class. Enter and
    exit the MCP/AnyIO contexts in the same async task, even after an assertion.
    """
    @wraps(test)
    def run(self):
        async def scenario():
            params = StdioServerParameters(
                command=sys.executable,
                args=['-m', 'lego_engine.mcp_server', '--ldraw', str(self.ldraw),
                      '--cache', self.cache],
                env={'PYTHONPATH': os.environ['PYTHONPATH']},
            )
            async with stdio_client(params) as (read, write), ClientSession(read, write) as session:
                await session.initialize()

                async def call(name, expect_error=None, **args):
                    if name == 'find_placements':
                        args.setdefault('compact', False)  # Tests read contacts and checks.
                    result = await session.call_tool(name, args)
                    if expect_error:
                        self.assertTrue(result.isError, name)
                        self.assertIn(expect_error, result.content[0].text)
                        return
                    self.assertFalse(result.isError, f'{name}: {result.content}')
                    return result.structuredContent

                await test(self, call, session, self.ldraw)
        asyncio.run(scenario())
    return run


async def seed_first(call, *, part_id, color=16, expect_error=None, **model):
    """Place the first part with build_step and return its row and the revision.

    With expect_error the part must be refused, by an error or a diagnostic.
    """
    args = dict(model, parts=[{'ref': 'seed', 'part_id': part_id, 'color': color}], dry_run=False)
    result = await call('build_step', **args)
    if expect_error:
        diagnostic = result['diagnostic']
        assert expect_error in f"{diagnostic['reason']} {diagnostic.get('message', '')}", diagnostic
        return
    assert result['applied'], result
    return {**result['parts'][0], 'revision': result['revision']}
