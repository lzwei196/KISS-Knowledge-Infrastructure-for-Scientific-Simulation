"""Manifest rejection agrees across subset state and approved acquisition.

All approvals, transport responses and bytes are synthetic test fixtures.
"""
import hashlib
import json
from pathlib import Path

import pytest

from kiss_cli import acquire, obs_subset
from .test_flowgate import _ki, _plan, _session
from .test_obs_subset import BODY, EST, Response, client, json_response, ready


@pytest.mark.parametrize('fault', ['wrong_job', 'part_count'])
def test_approved_acquisition_records_manifest_failure_and_retries_same_job(
        tmp_path, monkeypatch, fault):
    monkeypatch.setenv('GEOFORGE_FLOW_KEYS', str(tmp_path / 'synthetic-keys'))
    ki = _ki(tmp_path)
    project, fs = _session(tmp_path, ki, [
        ('task_received', None), ('kis_resolved', {'selected_kis': ['M']})])
    data = b'synthetic transport bytes; scientific validation pending'
    digest = hashlib.sha256(data).hexdigest()
    manifest = {
        'job_id': 'job1', 'dataset_id': BODY['dataset_id'], 'ready': True,
        'n_parts': 1, 'total_bytes': len(data),
        'parts': [{'n': 0, 'name': 'rain.dat', 'bytes': len(data), 'sha256': digest}],
    }
    private_url = 'https://private.example.invalid/manifest?token=MANIFEST_SECRET'
    rejected_manifest = {**manifest, 'url': private_url}
    if fault == 'wrong_job':
        rejected_manifest['job_id'] = private_url
    else:
        rejected_manifest['n_parts'] = 2
    c = client(json_response(EST), json_response({'job_id': 'job1'}),
               json_response({'status': 'ready'}), json_response({'status': 'ready'}),
               json_response(rejected_manifest))
    ident = ready(project, c)
    authorization = obs_subset.read(project, ident)['authorization']
    plan, inventory = _plan(ki)
    plan['steps'][0].update(command=['outputs/q.csv'], cwd='.')
    inventory['items'][0].update(
        dataset_id=BODY['dataset_id'], chosen_source=BODY['dataset_id'],
        acceptable_sources=[BODY['dataset_id']], delivery='subset', acquisition_id=ident)
    assert fs.write_plan(plan, inventory) == []
    fs.flow.approval.approve(project, by='user')
    fs.reload_artifacts()
    fs.move('plan_written', {'plan_valid': True})
    fs.move('approved', {'approval': 'OK'})
    fs.move('acquire', {'approval': 'OK'})
    approved_files = {name: (project / 'runs' / name).read_bytes()
                      for name in ('plan.json', 'data-inventory.json', 'approval.json')}

    failed = acquire.run(project, client=c)

    state = obs_subset.read(project, ident)
    assert failed['status'] == failed['items']['forcing']['status'] == 'failed'
    assert state['status'] == 'download_failed'
    assert state.get('error') and failed['items']['forcing'].get('error')
    assert acquire.status(project) == failed
    assert state['authorization'] == authorization and state['job_id'] == 'job1'
    assert not state.get('acquisition_receipt') and not state.get('bound_receipts')
    assert not failed['items']['forcing'].get('receipt')
    assert not (project / 'inputs' / 'geoforge_subsets' / ident).exists()
    assert fs.flow.receipts.inspect_downloads(
        project, fs.inventory, approval_sha256=fs.approval_id) == []
    assert len(c._provided_opener.requests) == 5
    assert not any('/parts/' in request.full_url for request, _ in c._provided_opener.requests)
    encoded = json.dumps([state, failed])
    assert 'MANIFEST_SECRET' not in encoded and 'private.example.invalid' not in encoded
    assert approved_files == {name: (project / 'runs' / name).read_bytes()
                              for name in approved_files}

    # Retry the same approved job after the server corrects its manifest.
    c._provided_opener.responses.extend([
        json_response({'status': 'ready'}), json_response({'status': 'ready'}),
        json_response(manifest), Response(data, {'X-Content-SHA256': digest}),
    ])
    retried = acquire.run(project, client=c)

    state = obs_subset.read(project, ident)
    assert retried['status'] == retried['items']['forcing']['status'] == 'done'
    assert state['status'] == 'downloaded' and not state.get('error')
    assert not retried['items']['forcing'].get('error')
    assert state['authorization'] == authorization and state['job_id'] == 'job1'
    assert state['scientific_validation'] == 'pending'
    assert (Path(state['path']) / 'rain.dat').read_bytes() == data
    receipts = fs.flow.receipts.inspect_downloads(
        project, fs.inventory, approval_sha256=fs.approval_id)
    assert len(receipts) == 1 and receipts[0].reusable and receipts[0].bound
    assert retried['items']['forcing']['receipt'] == str(receipts[0].path)
    requests = [request for request, _ in c._provided_opener.requests]
    assert sum(request.method == 'POST' and request.full_url.endswith('/subsets/jobs')
               for request in requests) == 1
    assert sum('/parts/' in request.full_url for request in requests) == 1
    assert approved_files == {name: (project / 'runs' / name).read_bytes()
                              for name in approved_files}
