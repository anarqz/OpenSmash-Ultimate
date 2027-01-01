"""tools/modmanager/make_installer.py: the standalone Mods installer replaces the mod manager's files in an OpenSmash
folder that may be older than it, so it must bring every tools module they import that such a folder lacks."""
import ast
import importlib.util
from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parent.parent
TOOLS = ROOT / 'tools'
# (tools modules every OpenSmash folder the installer accepts already has: part of the game's own tools)
IN_EVERY_FOLDER = {'arc', 'nca', 'csk', 'skyline', 'std_plugins', 'hdr'}


def payload():
    spec = importlib.util.spec_from_file_location('make_installer', TOOLS / 'modmanager' / 'make_installer.py')
    tree = ast.parse(spec.loader.get_source('make_installer'))
    for node in tree.body:
        if isinstance(node, ast.Assign) and any(getattr(t, 'id', None) == 'PAYLOAD' for t in node.targets):
            return set(ast.literal_eval(node.value))
    raise AssertionError('make_installer.py has no PAYLOAD')


def module_imports(path):
    """the top-level modules a file imports outside functions and classes (what loading it needs)"""
    names = set()

    def visit(nodes):
        for node in nodes:
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                continue
            if isinstance(node, ast.Import):
                names.update(a.name.split('.')[0] for a in node.names)
            elif isinstance(node, ast.ImportFrom) and node.module and not node.level:
                names.add(node.module.split('.')[0])
            visit(ast.iter_child_nodes(node))

    visit(ast.parse(path.read_text(encoding='utf-8')).body)
    return names


class ModsInstaller(unittest.TestCase):
    def test_it_brings_the_tools_modules_its_files_import(self):
        brought = payload()
        for rel in sorted(r for r in brought if r.startswith('tools/') and r.endswith('.py')):
            for name in module_imports(ROOT / rel):
                if (TOOLS / f'{name}.py').is_file() and name not in IN_EVERY_FOLDER:
                    self.assertIn(f'tools/{name}.py', brought, f'{rel} imports {name}')


if __name__ == '__main__':
    unittest.main()
