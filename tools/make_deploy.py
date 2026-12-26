"""Builds the Studio-ready contract files from contract.py.

GenLayer Studio can fail its schema check on heavily commented files, so the
deployable copy keeps only two header lines and the code. Comments and
docstrings are removed with the AST (never with regular expressions):
the module is parsed, every docstring node is dropped, and the tree is
written back out. Comments disappear because the AST does not carry them.

    python3 tools/make_deploy.py            # writes both files
    python3 tools/make_deploy.py --check    # exits 1 if they are out of date

contract_deploy.py          the production file
contract_testnet_deploy.py  the same logic with short windows (class TwinLegTestnet)
"""
import ast
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
VERSION_LINE = "# v0.2.16"
DEPENDS_LINE = '# { "Depends": "py-genlayer:1jb45aa8ynh2a9c9xn3b7qqh8sm5q93hwfp7jqmwsfhh8jpz09h6" }'

TESTNET_WINDOWS = {
    "MIN_LEAD_SECONDS": 30,
    "ACCEPT_LEAD_SECONDS": 15,
    "EVIDENCE_WINDOW_SECONDS": 5 * 60,
    "APPEAL_WINDOW_SECONDS": 10 * 60,
    "COMMIT_WINDOW_SECONDS": 15 * 60,
    "REVEAL_WINDOW_SECONDS": 15 * 60,
    "EVIDENCE_GRACE_SECONDS": 2 * 60,
    "RESOLUTION_TIMEOUT_SECONDS": 30 * 60,
}


def _strip_docstrings(tree):
    for node in ast.walk(tree):
        if isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
            body = node.body
            if body and isinstance(body[0], ast.Expr) and isinstance(body[0].value, ast.Constant) \
                    and isinstance(body[0].value.value, str):
                node.body = body[1:] or [ast.Pass()]
    return tree


def _testnet(tree):
    for node in tree.body:
        if isinstance(node, ast.ClassDef) and node.name == "TwinLeg":
            node.name = "TwinLegTestnet"
            for stmt in node.body:
                if isinstance(stmt, ast.Assign) and len(stmt.targets) == 1 \
                        and isinstance(stmt.targets[0], ast.Name) and stmt.targets[0].id in TESTNET_WINDOWS:
                    stmt.value = ast.Constant(TESTNET_WINDOWS[stmt.targets[0].id])
    return tree


def build(testnet=False):
    with open(os.path.join(ROOT, "contract.py"), encoding="utf-8") as fh:
        tree = ast.parse(fh.read())
    tree = _strip_docstrings(tree)
    if testnet:
        tree = _testnet(tree)
    ast.fix_missing_locations(tree)
    return VERSION_LINE + "\n" + DEPENDS_LINE + "\n" + ast.unparse(tree) + "\n"


TARGETS = {"contract_deploy.py": False, "contract_testnet_deploy.py": True}


def main():
    check = "--check" in sys.argv
    stale = False
    for name, testnet in TARGETS.items():
        text = build(testnet)
        path = os.path.join(ROOT, name)
        current = open(path, encoding="utf-8").read() if os.path.exists(path) else None
        if check:
            if current != text:
                print(f"{name} is out of date")
                stale = True
        else:
            with open(path, "w", encoding="utf-8") as fh:
                fh.write(text)
            print(f"wrote {name} ({len(text.splitlines())} lines)")
    sys.exit(1 if stale else 0)


if __name__ == "__main__":
    main()
