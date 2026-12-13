"""The start-up status warm-up (gui._warm_status_reads): the first chat turn reads every KI's
status, so serve reads them once in a background thread to keep turn 1 as fast as later turns."""
from __future__ import annotations

from types import SimpleNamespace

from kiss_cli import gui


def test_warm_up_reads_every_ki_status_on_a_request_less_handler(monkeypatch):
    seen = []

    def fake_status_for(self, ki, *, include_setup_job=True):
        assert isinstance(self, gui.Handler)
        # the per-request caches handle_one_request resets start empty here too
        assert self._install_location_index is None or seen
        seen.append(ki.name)
        if ki.name == "Broken":
            raise RuntimeError("cannot read this one")
        return {"label": "Installed"}

    monkeypatch.setattr(gui.Handler, "_status_for", fake_status_for)
    catalog = [SimpleNamespace(name=n) for n in ("Alpha", "Broken", "Gamma")]
    gui._warm_status_reads(catalog)           # one failed read never stops the rest
    assert seen == ["Alpha", "Broken", "Gamma"]


def test_serve_starts_the_status_warm_up_beside_the_ripgrep_warm_up():
    import inspect
    source = inspect.getsource(gui.serve)
    assert "target=_warm_status_reads" in source and "target=filetools.warm_ripgrep" in source
