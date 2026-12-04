"""ast.parse is serialised for the whole process once kiss_cli is imported."""
import ast
import threading

import kiss_cli  # noqa: F401  (importing installs the lock)
from kiss_cli import ast_serial


def test_import_installs_the_serialised_parse():
    assert ast_serial.installed()
    assert ast.parse is ast_serial.parse
    ast_serial.install()  # idempotent
    assert ast.parse is ast_serial.parse


def test_parse_result_is_the_plain_one():
    tree = ast.parse("x = 1 + 2\n", filename="<t>", mode="exec")
    assert isinstance(tree, ast.Module)
    assert ast.dump(tree) == ast.dump(ast_serial._ORIGINAL("x = 1 + 2\n"))


def test_concurrent_deep_parses_do_not_corrupt_the_constructor():
    # Deeply nested source makes the AST constructor's recursion counter move a lot.
    deep = "x = " + "(" * 150 + "1" + ")" * 150 + "\n" + "\n".join(f"def f{i}():\n    return [{{'a': ({i} + 1) * 2}} for _ in range(3)]" for i in range(200))
    errors = []

    def work():
        try:
            for _ in range(20):
                ast.parse(deep)
        except BaseException as error:  # pragma: no cover - the failure we guard against
            errors.append(repr(error))

    threads = [threading.Thread(target=work) for _ in range(8)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert errors == []
