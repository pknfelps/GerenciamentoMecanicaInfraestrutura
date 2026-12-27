"""Local coordinator integration: real model/runner, synthetic GitHub/S3/owner proofs."""
from copy import deepcopy
import hashlib
import io
import json
import os
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from urllib.error import HTTPError
from zipfile import ZipFile

from cycle import Coordinator, begin, main
from cycle_model import CHECKS, COMPONENTS, REPOSITORIES, contract, expanded_revisions, fingerprint, graph, readiness_expectations, step_inputs
from cycle_github import GitHub, NoRedirect
from cycle_lease import operate, selection
from cycle_resources import check as check_resources
from cycle_state import StateStore
from environment_lock import S3Error
from environment_removal import ACCOUNT, REGION


OP = '11111111-1111-4111-8111-111111111111'
RUN = 'https://github.com/pknfelps/GerenciamentoMecanicaInfraestrutura/actions/runs/100'


def plan(operation='provision'):
    return {'schemaVersion':1,'environment':'hom','operation':operation,
            'revisions':{owner: character*40 for owner, character in zip(REPOSITORIES, 'abcdef1')}}


class MemoryStore:
    def __init__(self):
        self.saved = []
    def save(self, value):
        self.saved.append(deepcopy(value))


class Lease:
    def __init__(self):
        self.current = None
        self.releases = 0
    def acquire(self, operation, run_url, revisions):
        if self.current:
            raise ValueError('Environment occupied')
        self.current = {'operation_id':OP,'etag':'"one"','operation':operation,'run_url':run_url,'revisions':revisions,'environment':'hom'}
        return deepcopy(self.current)
    def verify(self, receipt, required_revision=None):
        if not self.current or receipt['operation_id'] != self.current['operation_id'] or receipt['etag'] != self.current['etag']:
            raise ValueError('Lease changed')
        if required_revision and self.current['revisions'].get(required_revision[0]) != required_revision[1]:
            raise ValueError('Revision changed')
        return deepcopy(self.current)
    def inspect(self):
        if self.current is None:
            raise S3Error('get-object','An error occurred (NoSuchKey)')
        return deepcopy(self.current)
    def release(self, receipt):
        self.verify(receipt)
        self.current = None
        self.releases += 1


class Owners:
    def __init__(self, selected, store):
        self.plan, self.store = selected, store
        self.heads = deepcopy(selected['revisions'])
        self.runs, self.posts = {}, []
        self.auto_complete = True
        self.fail = None
        self.timeout_dispatch = False
    def head(self, owner, branch):
        return self.heads[owner]
    def dispatch(self, owner, workflow, branch, inputs):
        step = inputs['operation_step']
        assert self.store.saved[-1]['steps'][step]['status'] == 'dispatching'
        self.posts.append((owner, workflow, deepcopy(inputs)))
        identifier = len(self.posts) + 1000
        self.runs[identifier] = {'id':identifier, 'repository':{'full_name':'pknfelps/'+REPOSITORIES[owner]},
            'head_repository':{'full_name':'pknfelps/'+REPOSITORIES[owner]},'head_sha':self.plan['revisions'][owner],
            'head_branch':branch,'path':'.github/workflows/'+workflow,'event':'workflow_dispatch',
            'display_title':f'cycle:{OP}:{step}','run_attempt':1,'status':'in_progress','step':step}
        if self.timeout_dispatch:
            raise TimeoutError('Unknown POST outcome')
        return identifier
    def run(self, owner, identifier):
        if identifier in (100, 101):
            return {'status':'completed'}
        value = deepcopy(self.runs[identifier])
        if self.auto_complete:
            value.update(status='completed',conclusion='failure' if value['step']==self.fail else 'success')
        return value
    def documents(self, state, step, run_id, attempt):
        selected, env = state['plan'], state['plan']['environment']
        if step in CHECKS:
            stage = graph(selected)[step]['inputs']['stage']
            if step.endswith('ready'):
                expected = readiness_expectations(state, stage)
                return {'readiness.json':{'result':'ready','environment':env,'stage':stage,
                        'expectationsSha256':hashlib.sha256(json.dumps(expected,sort_keys=True).encode()).hexdigest()}}
            return {'removal.json':{'result':'passed','environment':env,'stage':stage}}
        if selected['operation']=='destroy':
            return {}
        if step=='base':
            return {'readiness.json':{'result':'ready','environment':env,'stage':'base',
                    'expected':{'base':{'revision':selected['revisions']['infrastructure'],'kubernetesVersion':'1.36'}}}}
        if step=='database':
            return {'database-readiness.json':{'sourceRevision':selected['revisions']['database'],'environment':env,'jobComplete':True,'jobUid':'db-job'}}
        if step in COMPONENTS:
            sha = expanded_revisions(selected)[step]
            return {'service-deploy.json':{'commit':sha,'environment':env,'deployment':step+'/'+step,'rollout':'verified',
                        'repository':'pknfelps/'+REPOSITORIES['os' if step=='compositor' else step],
                        'image':f'{ACCOUNT}.dkr.ecr.{REGION}.amazonaws.com/mecanica/{step}@sha256:'+'2'*64},
                    'schema-readiness.json':{'sourceRevision':sha,'component':step,'environment':env,'jobComplete':True,'schemaAndSeedVerified':True,'schemaSha256':'3'*64}}
        if step in ('auth','email'):
            return {'serverless-deploy.json':{'artifactCommit':selected['revisions']['serverless'],'component':step,'environment':env,'version':'1','authorizerVersion':'2'}}
        if step=='gateway':
            return {'gateway-readiness.json':{'result':'ready','environment':env,'expected':{
                'componentRevisions':{name:expanded_revisions(selected)[name] for name in ('auth',*COMPONENTS)},
                'gateway':{'apiId':'api123','deploymentId':'dep123','vpcLinkId':'link123'}}}}
        component = step.removeprefix('resources-')
        return {'owner-data-readiness.json':{'result':'ready','environment':env,'expected':{'component':component,'revision':selected['revisions'][component]}}}


def coordinator(operation='provision'):
    store, lock = MemoryStore(), Lease()
    owners = Owners(plan(operation), store)
    instance = begin(owners.plan, owners, lock, RUN, store_factory=lambda *_:store)
    return instance, owners, store, lock


class CoordinatorTests(unittest.TestCase):
    def test_provision_and_update_complete_exact_owner_graph_with_versioned_proofs(self):
        for operation in ('provision','update'):
            engine, owners, store, lock = coordinator(operation)
            for _ in range(30):
                status = engine.tick()
                if status=='complete':
                    break
            self.assertEqual(status,'complete')
            self.assertEqual(len(owners.posts),len(graph(plan(operation))))
            self.assertEqual(lock.releases,1)
            order = [item[2]['operation_step'] for item in owners.posts]
            self.assertLess(order.index('base-ready'),order.index('database'))
            self.assertLess(order.index('database'),order.index('atendimento'))
            self.assertLess(order.index('resources-pagamento'),order.index('pagamento'))
            self.assertLess(order.index('applications-ready'),order.index('gateway'))
            self.assertEqual(order[-1],'public-ready')
            self.assertTrue(all(post[2]['expected_revision']==owners.plan['revisions'][post[0]] for post in owners.posts))

    def test_destroy_waits_for_gateway_consumers_email_data_and_base_and_preserves_bootstrap(self):
        engine, owners, _, lock = coordinator('destroy')
        for _ in range(30):
            if engine.tick()=='complete':
                break
        self.assertEqual(engine.state['status'],'complete')
        order = [item[2]['operation_step'] for item in owners.posts]
        self.assertLess(order.index('gateway-removed'),order.index('os'))
        self.assertLess(order.index('consumers-removed'),order.index('email'))
        self.assertLess(order.index('email-removed'),order.index('database'))
        self.assertLess(order.index('resources-pagamento'),order.index('base'))
        self.assertEqual(order[-1],'base-removed')
        self.assertFalse(any('bootstrap' in post[1] or 'newrelic' in post[1] for post in owners.posts))
        self.assertEqual(lock.releases,1)

    def test_destroy_dispatch_preserves_the_boolean_input_type(self):
        engine, _, _, _ = coordinator('destroy')
        self.assertIs(step_inputs(engine.state, 'gateway')['phase4'], True)

    def test_parallel_dispatch_is_bounded_and_only_independent_nodes_are_eligible(self):
        engine, owners, _, _ = coordinator()
        owners.auto_complete = False
        engine.tick()
        self.assertEqual(len(owners.posts),1)
        owners.auto_complete = True
        engine.tick()
        engine.tick()
        owners.auto_complete = False
        self.assertLessEqual(sum(entry['status']=='running' for entry in engine.state['steps'].values()),4)
        self.assertNotIn('gateway',[post[2]['operation_step'] for post in owners.posts])

    def test_branch_mismatch_before_acquire_has_no_side_effects(self):
        store, lock = MemoryStore(), Lease()
        owners = Owners(plan(),store)
        owners.heads['pagamento']='0'*40
        with self.assertRaises(ValueError):
            begin(plan(),owners,lock,RUN,store_factory=lambda *_:store)
        self.assertIsNone(lock.current)
        self.assertFalse(owners.posts)

    def test_branch_advance_during_operation_keeps_lease_and_stops_dependents(self):
        engine, owners, _, lock = coordinator()
        engine.tick()
        owners.heads['os']='0'*40
        with self.assertRaises(ValueError):
            engine.tick()
        self.assertEqual(len(owners.posts),1)
        self.assertIsNotNone(lock.current)

    def test_failed_child_suspends_dependents_and_does_not_release(self):
        engine, owners, _, lock = coordinator()
        owners.fail='pagamento'
        for _ in range(30):
            if engine.tick()=='blocked':
                break
        self.assertEqual(engine.state['steps']['pagamento']['status'],'failed')
        self.assertNotIn('gateway',[post[2]['operation_step'] for post in owners.posts])
        self.assertIsNotNone(lock.current)

    def test_ambiguous_dispatch_is_durable_and_never_repeated_without_exact_adoption(self):
        engine, owners, store, lock = coordinator()
        owners.timeout_dispatch=True
        self.assertEqual(engine.tick(),'blocked')
        self.assertEqual(store.saved[-1]['steps']['base']['status'],'uncertain')
        self.assertEqual(engine.tick(),'blocked')
        self.assertEqual(len(owners.posts),1)
        with self.assertRaises(ValueError):
            engine.resume(RUN,retry_steps=['base'],reason='Cloud state checked by owner')
        owners.timeout_dispatch=False
        engine.resume(RUN,recovery_runs={'base':1001})
        engine.tick()
        self.assertEqual(sum(post[2]['operation_step']=='base' for post in owners.posts),1)
        self.assertIsNotNone(lock.current)

    def test_historical_gate_cannot_be_adopted_after_another_dispatch_was_interrupted(self):
        engine, owners, _, _ = coordinator()
        for _ in range(3):
            engine.tick()
        old_id = engine.state['steps']['base-ready']['run_id']
        engine.resume(RUN)
        owners.timeout_dispatch = True
        engine.tick()
        self.assertEqual(engine.state['steps']['base-ready']['status'], 'uncertain')
        with self.assertRaises(ValueError):
            engine.resume(RUN, recovery_runs={'base-ready':old_id})

    def test_wrong_run_sha_workflow_attempt_event_or_correlation_cannot_be_adopted(self):
        for key, wrong in (('head_sha','0'*40),('path','.github/workflows/ci.yml'),('event','push'),('run_attempt',2),('display_title','unrelated')):
            engine, owners, _, _ = coordinator()
            owners.timeout_dispatch=True
            engine.tick()
            owners.runs[1001][key]=wrong
            with self.assertRaises(ValueError):
                engine.resume(RUN,recovery_runs={'base':1001})

    def test_resume_rechecks_successful_gates_but_not_successful_mutations(self):
        engine, owners, _, _ = coordinator()
        for _ in range(4):
            engine.tick()
        count = sum(post[2]['operation_step']=='base' for post in owners.posts)
        engine.resume(RUN)
        self.assertEqual(engine.state['steps']['base-ready']['status'],'pending')
        engine.tick()
        self.assertEqual(sum(post[2]['operation_step']=='base' for post in owners.posts),count)

    def test_failed_retry_requires_terminal_run_and_an_owner_verification_record(self):
        engine, owners, _, _ = coordinator()
        owners.fail='base'
        engine.tick(); engine.tick()
        with self.assertRaises(ValueError):
            engine.resume(RUN,retry_steps=['base'])
        engine.resume(RUN,retry_steps=['base'],reason='Owner confirmed no remaining Terraform or CloudFormation operation')
        self.assertEqual(engine.state['steps']['base']['status'],'pending')
        self.assertEqual(len(engine.state['steps']['base']['history']),1)

    def test_resuming_a_running_gate_requires_another_fresh_gate_after_its_result(self):
        engine, owners, _, _ = coordinator()
        engine.tick(); engine.tick()
        self.assertEqual(engine.state['steps']['base-ready']['status'],'running')
        engine.resume(RUN)
        engine.tick()
        self.assertEqual(sum(post[2]['operation_step']=='base-ready' for post in owners.posts),2)
        self.assertFalse(any(post[2]['operation_step']=='database' for post in owners.posts))

    def test_interrupted_final_release_is_recoverable_without_deleting_a_new_lease(self):
        engine, owners, _, lock = coordinator()
        for _ in range(30):
            if engine.tick()=='complete': break
        engine.state['status']='releasing'
        engine.finish_release()
        self.assertEqual(lock.releases,1)
        lock.current={'operation_id':'22222222-2222-4222-8222-222222222222','etag':'"new"'}
        engine.state['status']='releasing'
        engine.finish_release()
        self.assertEqual(lock.releases,1)
        self.assertEqual(lock.current['etag'],'"new"')

    def test_missing_or_wrong_artifact_blocks_without_repeating_child(self):
        engine, owners, _, lock = coordinator()
        owners.documents=lambda *_:{}
        engine.tick(); engine.tick()
        self.assertEqual(engine.state['steps']['base']['status'],'uncertain')
        self.assertEqual(len(owners.posts),1)
        self.assertIsNotNone(lock.current)

    def test_lost_or_replaced_lease_blocks_dispatch(self):
        engine, owners, _, lock = coordinator()
        lock.current['etag']='"changed"'
        with self.assertRaises(ValueError):
            engine.tick()
        self.assertFalse(owners.posts)

    def test_second_operation_cannot_acquire_the_same_environment(self):
        engine, owners, store, lock = coordinator()
        with self.assertRaises(ValueError):
            begin(plan(),owners,lock,RUN,store_factory=lambda *_:store)
        self.assertFalse(owners.posts)

    def test_plan_command_does_not_construct_aws_or_github_clients(self):
        with TemporaryDirectory() as directory:
            source, report = Path(directory)/'plan.json', Path(directory)/'report.json'
            source.write_text(json.dumps(plan()))
            with patch('sys.argv',['cycle.py','plan','--plan',str(source),'--report',str(report)]),patch('sys.stdout',io.StringIO()), \
                    patch('cycle.GitHub') as github, patch('cycle.EnvironmentLock') as aws:
                self.assertEqual(main(),0)
            github.assert_not_called(); aws.assert_not_called()
            self.assertEqual(json.loads(report.read_text())['kind'],'plan-only')


class OwnerLeaseTests(unittest.TestCase):
    def context(self):
        return {'GITHUB_REPOSITORY':'pknfelps/GerenciamentoMecanicaOS','GITHUB_REF':'refs/heads/develop','GITHUB_SHA':'e'*40,'GITHUB_RUN_ID':'77','GITHUB_RUN_ATTEMPT':'1'}
    def test_standalone_acquires_and_releases_its_own_receipt(self):
        lock=Lease()
        receipt, owned=operate('acquire','hom','os','deploy',None,'e'*40,self.context(),lock)
        self.assertEqual(receipt,owned)
        operate('release','hom','os','deploy',owned,'e'*40,self.context(),lock)
        self.assertEqual(lock.releases,1)
    def test_inherited_lease_is_verified_but_never_owned_or_released_by_child(self):
        lock=Lease(); receipt=lock.acquire('provision',RUN,expanded_revisions(plan()))
        verified, owned=operate('acquire','hom','os','deploy',receipt,'e'*40,self.context(),lock)
        self.assertIsNone(owned)
        with self.assertRaises(ValueError):
            operate('release','hom','os','deploy',receipt,'e'*40,self.context(),lock)
        self.assertEqual(lock.releases,0)
    def test_owner_branch_sha_and_operation_boundaries_are_required(self):
        for key, value in (('GITHUB_REPOSITORY','attacker/repository'),('GITHUB_REF','refs/heads/main'),('GITHUB_SHA','f'*40)):
            context=self.context();context[key]=value
            with self.assertRaises(ValueError):
                selection('hom','os','e'*40,context)
        lock=Lease(); receipt=lock.acquire('destroy',RUN,expanded_revisions(plan('destroy')))
        with self.assertRaises(ValueError):
            operate('verify','hom','os','deploy',receipt,'e'*40,self.context(),lock)


class ProvisionBoundaryTests(unittest.TestCase):
    def proposed(self):
        return {'variables':{'environment':{'value':'hom'}},'resource_changes':[{'mode':'managed','address':'aws_sqs_queue.integration_inbox','type':'aws_sqs_queue',
                 'change':{'actions':['create'],'after':{'name':'mecanica-hom-os-inbox','tags':{'Environment':'hom'}}}}]}
    def test_create_update_and_no_op_are_allowed_only_for_owner(self):
        for action in ('create','update','no-op'):
            value=self.proposed();value['resource_changes'][0]['change']['actions']=[action]
            self.assertEqual(check_resources(value,'os','hom')['result'],'passed')
    def test_delete_replace_persistent_foreign_environment_or_account_are_blocked(self):
        for mutate in (lambda obj:obj['change'].update(actions=['delete']),lambda obj:obj['change'].update(actions=['delete','create']),
                       lambda obj:obj.update(address='aws_s3_bucket.shared'),lambda obj:obj['change']['after'].update(name='mecanica-prd-os-inbox'),
                       lambda obj:obj['change']['after'].update(arn='arn:aws:sqs:us-east-1:999999999999:queue')):
            value=self.proposed();mutate(value['resource_changes'][0])
            with self.assertRaises(ValueError):
                check_resources(value,'os','hom')


class TransportAndCheckpointTests(unittest.TestCase):
    def test_dispatch_uses_versioned_api_and_does_not_retry_204_or_ambiguous_post(self):
        class Response(io.BytesIO):
            code=200
        class Opener:
            def __init__(self): self.calls=[]
            def open(self,request,timeout):
                self.calls.append(request)
                return Response(json.dumps({'workflow_run_id':99,'html_url':'https://github.com/pknfelps/GerenciamentoMecanicaOS/actions/runs/99'}).encode())
        opener=Opener();client=GitHub('DO_NOT_COPY',opener)
        self.assertEqual(client.dispatch('os','deploy.yml','develop',{}),99)
        self.assertEqual(opener.calls[0].get_header('X-github-api-version'),'2026-03-10')
        with self.assertRaises(ValueError): client.request('POST',REPOSITORIES['os'],'actions/runs/99/pending_deployments',{})
        with self.assertRaises(ValueError): client.request('GET','attacker','branches/main')
        self.assertEqual(len(opener.calls),1)
    def test_204_and_timeout_never_retry_post_or_guess_a_run(self):
        class Response(io.BytesIO):
            code = 204
        class Opener:
            def __init__(self, timeout=False): self.calls=0; self.timeout=timeout
            def open(self, request, timeout):
                self.calls += 1
                if self.timeout:
                    raise TimeoutError('ambiguous')
                return Response(b'')
        for timeout in (False, True):
            opener = Opener(timeout)
            with self.assertRaises((ValueError, TimeoutError)):
                GitHub('DO_NOT_COPY', opener).dispatch('os', 'deploy.yml', 'develop', {})
            self.assertEqual(opener.calls, 1)

    def test_artifact_redirect_never_forwards_authentication_and_untrusted_hosts_are_rejected(self):
        class Response(io.BytesIO): code=200
        class Opener:
            def __init__(self,location): self.calls=[];self.location=location
            def open(self,request,timeout):
                self.calls.append(request)
                if len(self.calls)==1:
                    raise HTTPError(request.full_url,302,'redirect',{'Location':self.location},None)
                return Response(b'zip')
        opener=Opener('https://test.blob.core.windows.net/signed?token=value')
        self.assertEqual(GitHub('DO_NOT_COPY',opener).request('GET',REPOSITORIES['os'],'actions/artifacts/1/zip',artifact=True),b'zip')
        self.assertIsNone(opener.calls[1].get_header('Authorization'))
        for url in ('http://test.blob.core.windows.net/file','https://attacker.example/file'):
            with self.assertRaises(ValueError):
                GitHub('DO_NOT_COPY',Opener(url)).request('GET',REPOSITORIES['os'],'actions/artifacts/1/zip',artifact=True)
    def test_checkpoint_writes_are_conditional_and_never_delete(self):
        store=StateStore('hom',OP)
        calls=[]
        def request(operation,*options):
            calls.append((operation,options));return {'ETag':'"one"' if len(calls)==1 else '"two"'}
        store.request=request
        store.save({'status':'waiting'});store.save({'status':'blocked'})
        self.assertIn('--if-none-match',calls[0][1]);self.assertIn('--if-match',calls[1][1])
        self.assertTrue(all(call[0]=='put-object' for call in calls))
    def test_checkpoint_conflict_cannot_overwrite_other_state(self):
        store=StateStore('hom',OP)
        store.request=lambda *_:(_ for _ in ()).throw(S3Error('put-object','An error occurred (PreconditionFailed)'))
        store.load=lambda:{'status':'other'}
        with self.assertRaises(ValueError): store.save({'status':'waiting'})


if __name__=='__main__':
    unittest.main()
