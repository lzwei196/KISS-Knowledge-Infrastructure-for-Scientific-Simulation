"""GeoForge host package.

Importing it serialises ``ast.parse`` for the whole process (see ``ast_serial``):
the Desktop runs setup jobs concurrently and CPython 3.11.0 cannot parse from two
threads at once without corrupting its AST recursion counter.
"""
from . import ast_serial as _ast_serial

_ast_serial.install()
