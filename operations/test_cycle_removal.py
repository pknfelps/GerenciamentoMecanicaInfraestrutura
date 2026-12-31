"""Exercise the coordinator with real removal checks while Email still exists."""
from contextlib import redirect_stdout
import io
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from cycle import begin
from cycle_model import CHECKS, facts_from_documents, graph
from environment_removal import RemovalCheck, report
from test_cycle import Lease, MemoryStore, Owners, RUN, plan
from test_environment_removal import FakeCloud


class RemovalOwners(Owners):
    def __init__(self, selected, store, cloud, remove_email=True):
        super().__init__(selected, store)
        self.cloud, self.remove_email = cloud, remove_email
        self.observed_gates = []

    def run(self, owner, identifier):
        result = super().run(owner, identifier)
        if result.get('step') == 'email' and result.get('conclusion') == 'success' and self.remove_email:
            self.cloud.responses['lambda', 'list-functions'] = {'Functions': []}
        if result.get('step') == 'base' and result.get('conclusion') == 'success':
            self.cloud.errors['eks', 'describe-cluster'] = 'ResourceNotFoundException'
        return result

    def documents(self, state, step, run_id, attempt):
        if step not in CHECKS:
            return super().documents(state, step, run_id, attempt)
        stage = graph(state['plan'])[step]['inputs']['stage']
        with TemporaryDirectory() as directory:
            destination = Path(directory) / 'removal.json'
            observed = RemovalCheck('hom', self.cloud, Path(directory) / 'kubeconfig').check(stage)
            with redirect_stdout(io.StringIO()):
                report('hom', stage, observed, destination)
            document = json.loads(destination.read_text(encoding='utf-8'))
        self.observed_gates.append((step, document))
        return {'removal.json': document}


class CoordinatorRemovalTests(unittest.TestCase):
    def execute(self, extra_function=None, remove_email=True, workload=False):
        cloud = FakeCloud()
        functions = ['mecanica-hom-email'] + ([extra_function] if extra_function else [])
        cloud.responses['lambda', 'list-functions'] = {'Functions': [{'FunctionName': name} for name in functions]}
        if workload:
            cloud.objects['os'] = [{'kind': 'Deployment', 'metadata': {'name': 'os'}}]
        store, lock = MemoryStore(), Lease()
        owners = RemovalOwners(plan('destroy'), store, cloud, remove_email)
        engine = begin(owners.plan, owners, lock, RUN, store_factory=lambda *_: store)
        for _ in range(30):
            status = engine.tick()
            if status in ('complete', 'blocked'):
                break
        return engine, owners, lock

    def test_email_present_does_not_deadlock_its_own_removal_and_full_destroy_completes(self):
        engine, owners, lock = self.execute()
        self.assertEqual(engine.state['status'], 'complete')
        gates = dict(owners.observed_gates)
        self.assertEqual(gates['consumers-removed']['stage'], 'email-prereqs')
        self.assertEqual(gates['consumers-removed']['result'], 'passed')
        self.assertFalse(any(row['resource'] == 'Lambda/mecanica-hom-email' for row in gates['consumers-removed']['observations']))
        self.assertEqual(gates['email-removed']['result'], 'passed')
        order = [post[2]['operation_step'] for post in owners.posts]
        self.assertLess(order.index('consumers-removed'), order.index('email'))
        self.assertLess(order.index('email-removed'), order.index('resources-pagamento'))
        self.assertEqual(lock.releases, 1)

    def test_auth_and_authorizer_still_block_before_email(self):
        for name in ('mecanica-hom-auth', 'mecanica-hom-jwt-authorizer'):
            with self.subTest(function=name):
                engine, owners, lock = self.execute(extra_function=name)
                self.assertEqual(engine.state['status'], 'blocked')
                self.assertEqual(dict(owners.observed_gates)['consumers-removed']['result'], 'blocked')
                self.assertNotIn('email', [post[2]['operation_step'] for post in owners.posts])
                self.assertEqual(lock.releases, 0)

    def test_remaining_workload_still_blocks_before_email(self):
        engine, owners, _ = self.execute(workload=True)
        self.assertEqual(engine.state['status'], 'blocked')
        self.assertNotIn('email', [post[2]['operation_step'] for post in owners.posts])

    def test_email_remaining_after_owner_success_still_blocks_data_and_base(self):
        engine, owners, lock = self.execute(remove_email=False)
        self.assertEqual(engine.state['status'], 'blocked')
        self.assertEqual(dict(owners.observed_gates)['email-removed']['result'], 'blocked')
        order = [post[2]['operation_step'] for post in owners.posts]
        self.assertIn('email', order)
        self.assertFalse(any(step.startswith('resources-') or step in ('database', 'base') for step in order))
        self.assertEqual(lock.releases, 0)

    def test_previous_stricter_stage_report_cannot_prove_the_new_selected_gate(self):
        engine, _, _ = self.execute()
        with self.assertRaisesRegex(ValueError, 'selected stage'):
            facts_from_documents(engine.state, 'consumers-removed', {'removal.json': {
                'environment': 'hom', 'stage': 'consumers-removed', 'result': 'passed'}})


if __name__ == '__main__':
    unittest.main()
