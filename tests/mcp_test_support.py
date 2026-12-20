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
