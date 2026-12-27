"""Protect coordinator workflow wiring and owner boundaries without cloud credentials."""
from pathlib import Path
import unittest
import yaml

ROOT = Path(__file__).resolve().parents[1]

def load(name):
    return yaml.load((ROOT / '.github/workflows' / name).read_text(encoding='utf-8'), Loader=yaml.BaseLoader)

class CycleWorkflowTests(unittest.TestCase):
    def test_coordinator_and_readiness_oidc_jobs_always_run_through_reusable_workflows(self):
        for wrapper, reusable in [('environment-cycle.yml','reusable-environment-cycle.yml'),('verify-readiness.yml','reusable-readiness.yml')]:
            self.assertIn('workflow_dispatch', load(wrapper)['on'])
            self.assertNotIn('workflow_dispatch', load(reusable)['on'])
            self.assertTrue(any(job.get('uses') == './.github/workflows/'+reusable for job in load(wrapper)['jobs'].values()))

    def test_plan_mode_skips_both_credential_providers(self):
        steps=load('reusable-environment-cycle.yml')['jobs']['coordinate']['steps']
        providers=[step for step in steps if step.get('uses','').startswith(('actions/create-github-app-token@','aws-actions/configure-aws-credentials@'))]
        self.assertEqual(len(providers),2)
        self.assertTrue(all(step['if'] == "inputs.mode != 'plan'" for step in providers))
        app=providers[0]['with']
        self.assertEqual(app['permission-actions'],'write')
        self.assertEqual(app['permission-contents'],'read')
        self.assertEqual(len(app['repositories'].split(',')),7)

    def test_resource_apply_uses_saved_plan_after_protected_approval_and_lease_verification(self):
        jobs=load('reusable-service-deploy.yml')['jobs']
        self.assertIn('resources_approval',jobs['resources_apply']['needs'])
        self.assertIn('-approval',jobs['resources_approval']['environment'])
        for name in ['resources_plan','resources_apply']:
            steps=jobs[name]['steps']
            runs=[step.get('run','') for step in steps]
            guard=next(i for i,run in enumerate(runs) if 'cycle_lease.py' in run)
            terraform=next(i for i,run in enumerate(runs) if 'terraform -chdir=' in run)
            self.assertLess(guard,terraform)
            self.assertTrue(any('cycle_resources.py' in run for run in runs))
        runs='\n'.join(step.get('run','') for step in jobs['resources_apply']['steps'])
        self.assertIn('tfplan',runs)
        self.assertNotIn('terraform -chdir=terraform plan',runs)

    def test_disabled_automatic_gateway_deploy_cannot_acquire_a_lock(self):
        jobs=load('gateway-provision.yml')['jobs']
        self.assertEqual(jobs['lease']['if'],jobs['plan']['if'])
        self.assertIn("vars.DEPLOY_AUTO_HOM == 'true'", jobs['lease']['if'])
        self.assertIn("vars.DEPLOY_AUTO_PRD == 'true'", jobs['lease']['if'])

    def test_every_infrastructure_mutator_is_behind_the_operation_lease(self):
        for name in ['base-provision.yml','gateway-provision.yml','gateway-destroy.yml']:
            jobs=load(name)['jobs']
            for jobname in ['plan','apply']:
                if jobname not in jobs:
                    continue
                self.assertIn('lease',jobs[jobname]['needs'])
                self.assertTrue(any('cycle_lease.py' in step.get('run','') for step in jobs[jobname]['steps']),name+':'+jobname)
        for name in ['base-destroy.yml','base-provision.yml','gateway-provision.yml','gateway-destroy.yml']:
            release=load(name)['jobs']['release']
            self.assertIn('owned_receipt',release['if'])
            self.assertIn('success',release['if'])

if __name__ == '__main__':
    unittest.main()
