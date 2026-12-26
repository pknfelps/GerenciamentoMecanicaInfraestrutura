"""Testa overlays e o Collector real. Requer Docker, kubectl e PyYAML; sem AWS."""
import gzip
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import subprocess
import sys
import threading
import time
import unittest
from urllib.error import URLError
from urllib.parse import urlsplit, parse_qs
from urllib.request import Request, urlopen
import uuid

if '--fixture' not in sys.argv:
    import yaml


ROOT = Path('/tmp') if '--fixture' in sys.argv else Path(__file__).resolve().parents[1]
OUTPUT = ROOT / 'artifacts/collector'
SERVICES = ['atendimento', 'os', 'catalogo-estoque', 'pagamento', 'compositor']
SIGNALS = {'traces': ('resourceSpans', 'scopeSpans', 'spans'),
           'metrics': ('resourceMetrics', 'scopeMetrics', 'metrics'),
           'logs': ('resourceLogs', 'scopeLogs', 'logRecords')}


def command(*args):
    result = subprocess.run(args, cwd=ROOT, text=True, encoding='utf-8', errors='replace',
                            capture_output=True, timeout=90)
    if result.returncode:
        raise AssertionError(f'{args[0]} {args[1]} failed: {result.stdout[-3000:]} {result.stderr[-3000:]}')
    return result.stdout.strip()


def attributes(values):
    return [{'key': key, 'value': {'stringValue': str(value)}} for key, value in values.items()]


def pod(service):
    namespace = 'os' if service == 'compositor' else service
    return {'apiVersion': 'v1', 'kind': 'Pod',
            'metadata': {'name': service + '-test', 'namespace': namespace,
                         'uid': str(uuid.uuid5(uuid.NAMESPACE_DNS, service)), 'resourceVersion': '1',
                         'labels': {'app.kubernetes.io/name': service, 'app.kubernetes.io/version': 'test-revision', 'pod-template-hash': '1234567890'},
                         'ownerReferences': [{'apiVersion': 'apps/v1', 'kind': 'ReplicaSet',
                                              'name': service + '-1234567890', 'uid': str(uuid.uuid4()), 'controller': True}]},
            'spec': {'nodeName': 'test-node', 'containers': [{'name': service, 'image': service + ':test-revision'}]},
            'status': {'phase': 'Running', 'podIP': '10.20.0.' + str(SERVICES.index(service) + 10),
                       'containerStatuses': [{'name': service, 'containerID': 'containerd://' + uuid.uuid5(uuid.NAMESPACE_DNS, service).hex * 2,
                                              'image': service + ':test-revision', 'imageID': 'synthetic-image', 'ready': True, 'restartCount': 0}]}}


PODS = [pod(service) for service in SERVICES]


class FixtureHandler(BaseHTTPRequestHandler):
    def log_message(self, *_):
        pass

    def send_json(self, value):
        data = json.dumps(value).encode()
        self.send_response(200)
        self.send_header('Content-Type', 'application/json')
        self.send_header('Content-Length', str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        path = urlsplit(self.path)
        if path.path != '/records':
            print(self.path, flush=True)
        if path.path == '/records':
            with self.server.records_lock:
                self.send_json(self.server.records)
            return
        if path.path == '/version':
            self.send_json({'major': '1', 'minor': '36', 'gitVersion': 'v1.36.0'})
            return
        if path.path == '/api':
            self.send_json({'apiVersion': 'v1', 'kind': 'APIVersions', 'versions': ['v1']})
            return
        if path.path == '/apis':
            self.send_json({'apiVersion': 'v1', 'kind': 'APIGroupList', 'groups': [{'name': 'apps', 'versions': [{'groupVersion': 'apps/v1', 'version': 'v1'}], 'preferredVersion': {'groupVersion': 'apps/v1', 'version': 'v1'}}]})
            return
        if path.path in ['/api/v1', '/apis/apps/v1']:
            kinds = {'pods': 'Pod', 'namespaces': 'Namespace', 'nodes': 'Node'} if path.path == '/api/v1' else {'replicasets': 'ReplicaSet', 'deployments': 'Deployment'}
            self.send_json({'apiVersion': 'v1', 'kind': 'APIResourceList', 'groupVersion': 'v1' if path.path == '/api/v1' else 'apps/v1', 'resources': [{'name': key, 'kind': kind, 'namespaced': key not in ['nodes', 'namespaces'], 'verbs': ['get', 'list', 'watch']} for key, kind in kinds.items()]})
            return
        if parse_qs(path.query).get('watch') == ['true']:
            self.send_response(200)
            self.send_header('Content-Type', 'application/json')
            self.end_headers()
            if parse_qs(path.query).get('sendInitialEvents') == ['true']:
                items = PODS if path.path.endswith('/pods') else []
                for item in items:
                    self.wfile.write((json.dumps({'type': 'ADDED', 'object': item}) + '\n').encode())
                self.wfile.write((json.dumps({'type': 'BOOKMARK', 'object': {'apiVersion': 'v1', 'kind': 'Pod', 'metadata': {'resourceVersion': '1', 'annotations': {'k8s.io/initial-events-end': 'true'}}}}) + '\n').encode())
                self.wfile.flush()
            time.sleep(1)
            return
        resource = path.path.rsplit('/', 1)[-1]
        if resource == 'pods':
            self.send_json({'apiVersion': 'v1', 'kind': 'PodList', 'metadata': {'resourceVersion': '1'}, 'items': PODS})
        elif resource == 'namespaces':
            self.send_json({'apiVersion': 'v1', 'kind': 'NamespaceList', 'metadata': {'resourceVersion': '1'},
                            'items': [{'apiVersion': 'v1', 'kind': 'Namespace', 'metadata': {'name': name, 'uid': name}}
                                      for name in SERVICES if name != 'compositor']})
        else:
            self.send_json({'apiVersion': 'v1', 'kind': 'List', 'metadata': {'resourceVersion': '1'}, 'items': []})

    def do_POST(self):
        data = self.rfile.read(int(self.headers['Content-Length']))
        if self.headers.get('Content-Encoding') == 'gzip':
            data = gzip.decompress(data)
        payload = json.loads(data)
        with self.server.records_lock:
            self.server.records.append((self.path, payload, self.headers.get('api-key')))
        self.send_json({})


def render(environment):
    objects = list(yaml.safe_load_all(command('kubectl', 'kustomize', f'kubernetes/observability/{environment}')))
    deployment = next(obj for obj in objects if obj['kind'] == 'Deployment')
    container = deployment['spec']['template']['spec']['containers'][0]
    values = {item['name']: item['value'] for item in container['env'] if 'value' in item}
    values['K8S_NODE_NAME'] = 'test-node'
    cm = next(obj for obj in objects if obj['kind'] == 'ConfigMap')
    return objects, container, values, cm['data']


def substitute(config, values):
    text = yaml.safe_dump(config, sort_keys=False)
    for name, value in values.items():
        text = text.replace('${env:' + name + '}', value)
    # The native secretsmanager provider would access AWS while loading config.
    text = text.replace('${secretsmanager:' + values['NEW_RELIC_LICENSE_KEY_SECRET'] + '}', 'synthetic-local-only')
    return yaml.safe_load(text)


def payload(signal, run_id):
    now = time.time_ns()
    resources = []
    for service in SERVICES:
        for mode in ['sdk', 'fallback']:
            values = {'k8s.pod.uid': PODS[SERVICES.index(service)]['metadata']['uid'],
                      'k8s.container.name': service, 'validation.run_id': run_id, 'validation.mode': mode}
            if mode == 'sdk':
                values.update({'service.name': 'mecanica-' + service, 'service.version': 'sdk-version',
                               'service.namespace': 'sdk-namespace', 'deployment.environment.name': 'wrong', 'k8s.cluster.name': 'wrong'})
            if signal == 'traces':
                record = {'traceId': uuid.uuid4().hex, 'spanId': uuid.uuid4().hex[:16], 'name': 'collector-validation',
                          'kind': 1, 'startTimeUnixNano': str(now), 'endTimeUnixNano': str(now + 1000)}
            elif signal == 'metrics':
                record = {'name': 'mecanica.collector.validation', 'unit': '1',
                          'gauge': {'dataPoints': [{'timeUnixNano': str(now), 'asInt': '1'}]}}
            else:
                record = {'timeUnixNano': str(now), 'severityNumber': 9, 'severityText': 'INFO',
                          'body': {'stringValue': 'Synthetic Collector validation.'}}
            _, scopes, records = SIGNALS[signal]
            resources.append({'resource': {'attributes': attributes(values)}, scopes: [{'scope': {'name': 'collector-test'}, records: [record]}]})
    return {SIGNALS[signal][0]: resources}


def sqs_series(environment):
    """Expected native CloudWatch series, derived from the provisioning contract."""
    manifest = json.loads((ROOT / 'config/sqs-queues.json').read_text(encoding='utf-8'))
    series = []
    for queue in manifest['queues'].values():
        for suffix in [queue['name_suffix'], queue['dlq_suffix']]:
            series.append(('ApproximateAgeOfOldestMessage', f'mecanica-{environment}-{suffix}'))
        series.append(('ApproximateNumberOfMessagesVisible', f"mecanica-{environment}-{queue['dlq_suffix']}"))
    return series


def sqs_payload(environment):
    """Native receiver output shape; does not simulate GetMetricData or live AWS."""
    metrics = []
    for index, (metric, queue) in enumerate(sqs_series(environment)):
        values = attributes({'Namespace': 'AWS/SQS', 'MetricName': metric, 'stat': 'Maximum',
                             'private': 'PRIVATE_DO_NOT_EXPORT'})
        values.append({'key': 'Dimensions', 'value': {'kvlistValue': {'values': attributes({
            'QueueName': queue, 'private': 'PRIVATE_DO_NOT_EXPORT'})}}})
        metrics.append({'name': 'amazonaws.com/AWS/SQS/' + metric, 'unit': 'wrong',
                        'gauge': {'dataPoints': [{'timeUnixNano': str(time.time_ns()),
                                                  'asDouble': index, 'attributes': values}]}})
    return {'resourceMetrics': [{'resource': {'attributes': attributes({
        'deployment.environment.name': 'wrong', 'cloud.region': 'wrong'})},
        'scopeMetrics': [{'scope': {'name': 'cloudwatch-native-shape-fixture'}, 'metrics': metrics}]}]}


class CollectorTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        OUTPUT.mkdir(parents=True, exist_ok=True)
        command('docker', 'info', '--format', '{{.ServerVersion}}')
        cls.report = {'target': 'local-collector-with-mock-kubernetes-and-otlp-destination', 'environments': {}, 'external_newrelic': 'pending'}

    @classmethod
    def tearDownClass(cls):
        cls.report['result'] = 'passed' if all(
            all(cls.report['environments'].get(environment, {}).get(key) == 'passed'
                for key in ['overlay', 'native_validation', 'runtime', 'sqs_contract', 'sqs_runtime']) for environment in ['hom', 'prd']) else 'failed'
        (OUTPUT / 'verification.json').write_text(json.dumps(cls.report, indent=2), encoding='utf-8')

    def test_overlays_and_base_lifecycle(self):
        provision = (ROOT / '.github/workflows/base-provision.yml').read_text(encoding='utf-8')
        removal = (ROOT / '.github/workflows/reusable-terraform-destroy.yml').read_text(encoding='utf-8')
        self.assertIn('kubectl apply -k "kubernetes/observability/$TARGET_ENVIRONMENT"', provision)
        self.assertIn('rollout restart deployment/otel-collector', provision)
        self.assertIn('kubectl delete -k "kubernetes/observability/$TARGET_ENVIRONMENT"', removal)
        self.assertNotIn('observability/newrelic', removal)
        for environment in ['hom', 'prd']:
            with self.subTest(environment=environment):
                objects, container, values, files = render(environment)
                self.assertEqual(values['DEPLOYMENT_ENVIRONMENT'], environment)
                self.assertEqual(values['K8S_CLUSTER_NAME'], f'mecanica-{environment}-eks')
                self.assertEqual(values['NEW_RELIC_LICENSE_KEY_SECRET'], f'/mecanica/{environment}/observability/newrelic-license-key')
                config = yaml.safe_load(files['collector.yaml'])
                self.assertEqual(config['exporters']['otlphttp/newrelic']['endpoint'], 'https://otlp.nr-data.net')
                cloudwatch = yaml.safe_load(files['collector-cloudwatch.yaml'])
                self.assertEqual(list(cloudwatch['receivers']['aws_cloudwatch/gateway']['logs']['groups']['named']), [f'/aws/apigateway/mecanica-{environment}-gateway'])
                self.assertEqual(next(obj for obj in objects if obj['kind'] == 'Service')['spec']['type'], 'ClusterIP')
                self.assertFalse(any(obj['kind'] == 'Secret' for obj in objects))
                self.report['environments'][environment] = {'image': container['image'], 'overlay': 'passed'}

    def test_sqs_queries_cover_the_provisioned_queues_and_dlqs(self):
        for environment in ['hom', 'prd']:
            with self.subTest(environment=environment):
                _, _, values, files = render(environment)
                config = substitute(yaml.safe_load(files['collector.yaml']), values)
                metrics = config['receivers']['aws_cloudwatch/metrics']['metrics']
                self.assertEqual(metrics['collection_interval'], '60s')
                self.assertEqual(metrics['period'], '60s')
                self.assertEqual(metrics['delay'], '10m')
                self.assertNotIn('discovery', metrics)
                queries = [query for query in metrics['queries'] if query['namespace'] == 'AWS/SQS']
                self.assertCountEqual([(query['metric_name'], query['dimensions']['QueueName'])
                                       for query in queries], sqs_series(environment))
                for query in queries:
                    self.assertEqual(query['stats'], ['Maximum'])
                    self.assertEqual(set(query['dimensions']), {'QueueName'})
                self.assertIn('aws_cloudwatch/metrics', config['service']['pipelines']['metrics/cloudwatch']['receivers'])
                self.report['environments'].setdefault(environment, {})['sqs_contract'] = 'passed'

    def test_real_collector_validates_complete_overlays(self):
        for environment in ['hom', 'prd']:
            with self.subTest(environment=environment):
                _, container, values, files = render(environment)
                directory = OUTPUT / environment
                directory.mkdir(exist_ok=True)
                (directory / 'synthetic-token').write_text('synthetic-local-only', encoding='utf-8')
                args = []
                for name, text in files.items():
                    config = substitute(yaml.safe_load(text), values)
                    if 'kubeletstats' in config.get('receivers', {}):
                        # Validate component construction using the image's public CA bundle.
                        # The real projected Kubernetes CA is unavailable outside the cluster.
                        config['receivers']['kubeletstats']['ca_file'] = '/etc/ssl/certs/ca-certificates.crt'
                    (directory / name).write_text(yaml.safe_dump(config, sort_keys=False), encoding='utf-8')
                    args.extend(['--config=/etc/collector-test/' + name])
                result = command('docker', 'run', '--rm', '--network', 'none',
                                 '-e', 'KUBERNETES_SERVICE_HOST=127.0.0.1', '-e', 'KUBERNETES_SERVICE_PORT=443',
                                 '-e', 'AWS_ACCESS_KEY_ID=synthetic', '-e', 'AWS_SECRET_ACCESS_KEY=synthetic',
                                 '-e', 'AWS_EC2_METADATA_DISABLED=true',
                                 '-v', f'{directory.as_posix()}:/etc/collector-test:ro',
                                 '-v', f'{directory.as_posix()}/synthetic-token:/var/run/secrets/kubernetes.io/serviceaccount/token:ro',
                                 container['image'], 'validate', *args)
                (directory / 'validate.log').write_text(result, encoding='utf-8')
                self.report['environments'].setdefault(environment, {})['native_validation'] = 'passed'

    def test_real_collector_exports_all_signals_and_identities(self):
        for environment in ['hom', 'prd']:
            with self.subTest(environment=environment):
                self.exercise(environment)

    def test_real_collector_exports_sqs_gauges_and_queue_dimensions(self):
        for environment in ['hom', 'prd']:
            with self.subTest(environment=environment):
                self.exercise(environment, cloudwatch=True)

    def exercise(self, environment, cloudwatch=False):
        name = ('req1008-test-' if cloudwatch else 'req1001-test-') + uuid.uuid4().hex[:10]
        fixture_name = name + '-fixture'
        network = name + '-network'
        try:
            command('docker', 'network', 'create', network)
            command('docker', 'run', '-d', '--name', fixture_name, '--network', network, '--network-alias', 'fixture',
                    '-p', '127.0.0.1::8080', '-v', f'{Path(__file__).resolve().as_posix()}:/test.py:ro',
                    'python:3.14.0-slim', 'python', '/test.py', '--fixture')
            fixture_port = command('docker', 'port', fixture_name, '8080/tcp').rsplit(':', 1)[-1]
            _, container, values, files = render(environment)
            config = substitute(yaml.safe_load(files['collector.yaml']), values)
            # Keep actual OTLP processors, receiver and exporter. Replace only external dependencies.
            config['receivers'] = {'otlp': config['receivers']['otlp']}
            if cloudwatch:
                pipeline = config['service']['pipelines']['metrics/cloudwatch']
                pipeline['receivers'] = ['otlp']
                config['service']['pipelines'] = {'metrics/cloudwatch': pipeline}
            else:
                config['service']['pipelines'] = {key: config['service']['pipelines'][key] for key in SIGNALS}
            needed = {processor for pipeline in config['service']['pipelines'].values() for processor in pipeline['processors']}
            config['processors'] = {key: value for key, value in config['processors'].items() if key in needed}
            if 'k8sattributes' in config['processors']:
                config['processors']['k8sattributes']['auth_type'] = 'kubeConfig'
            destination = 'http://fixture:8080'
            config['exporters']['otlphttp/newrelic'].update(endpoint=destination, encoding='json')
            directory = OUTPUT / environment / ('sqs' if cloudwatch else '.')
            directory.mkdir(parents=True, exist_ok=True)
            (directory / 'runtime.yaml').write_text(yaml.safe_dump(config, sort_keys=False), encoding='utf-8')
            kubeconfig = {'apiVersion': 'v1', 'kind': 'Config', 'clusters': [{'name': 'test', 'cluster': {'server': destination}}],
                          'contexts': [{'name': 'test', 'context': {'cluster': 'test', 'user': 'test'}}], 'current-context': 'test',
                          'users': [{'name': 'test', 'user': {}}]}
            (directory / 'kubeconfig.yaml').write_text(yaml.safe_dump(kubeconfig), encoding='utf-8')
            command('docker', 'run', '-d', '--name', name, '--network', network, '-p', '127.0.0.1::4318', '-p', '127.0.0.1::13133',
                    '-e', 'KUBECONFIG=/etc/collector-test/kubeconfig.yaml',
                    '-v', f'{directory.as_posix()}:/etc/collector-test:ro', container['image'], '--config=/etc/collector-test/runtime.yaml')
            port = command('docker', 'port', name, '4318/tcp').rsplit(':', 1)[-1]
            health = command('docker', 'port', name, '13133/tcp').rsplit(':', 1)[-1]
            deadline = time.monotonic() + 25
            while True:
                try:
                    with urlopen(f'http://127.0.0.1:{health}/', timeout=1) as response:
                        self.assertEqual(response.status, 200)
                    break
                except (URLError, OSError) as error:
                    if hasattr(error, 'close'):
                        error.close()
                    if time.monotonic() >= deadline:
                        self.fail('Collector did not become ready: ' + command('docker', 'logs', name)[-2000:])
                    time.sleep(0.2)
            run_id = uuid.uuid4().hex
            for signal in (['metrics'] if cloudwatch else SIGNALS):
                body = sqs_payload(environment) if cloudwatch else payload(signal, run_id)
                request = Request(f'http://127.0.0.1:{port}/v1/{signal}', data=json.dumps(body).encode(), headers={'Content-Type': 'application/json'})
                with urlopen(request, timeout=5) as response:
                    self.assertEqual(response.status, 200)
                    ack = json.load(response)
                    partial = ack.get('partialSuccess', {})
                    self.assertFalse(partial.get('errorMessage'))
                    for key in ['rejectedSpans', 'rejectedDataPoints', 'rejectedLogRecords']:
                        self.assertEqual(int(partial.get(key, 0)), 0)
            found = set()
            deadline = time.monotonic() + 12
            expected = len(sqs_series(environment)) if cloudwatch else 30
            while len(found) < expected and time.monotonic() < deadline:
                with urlopen(f'http://127.0.0.1:{fixture_port}/records', timeout=3) as response:
                    received = json.load(response)
                for route, data, api_key in received:
                    self.assertEqual(api_key, 'synthetic-local-only')
                    signal = route.rsplit('/', 1)[-1]
                    self.assertIn(signal, SIGNALS)
                    for resource in data[SIGNALS[signal][0]]:
                        attrs = {item['key']: item['value'].get('stringValue') for item in resource['resource']['attributes']}
                        if cloudwatch:
                            self.inspect_sqs_resource(resource, environment, found)
                            continue
                        self.assertEqual(attrs['validation.run_id'], run_id)
                        self.assertEqual(attrs['deployment.environment.name'], environment)
                        self.assertEqual(attrs['k8s.cluster.name'], f'mecanica-{environment}-eks')
                        service = attrs['k8s.pod.name'].removesuffix('-test')
                        self.assertIn(service, SERVICES)
                        self.assertEqual(attrs['k8s.namespace.name'], 'os' if service == 'compositor' else service)
                        self.assertEqual(attrs['k8s.deployment.name'], service)
                        mode = attrs['validation.mode']
                        self.assertEqual(attrs['service.name'], 'mecanica-' + service if mode == 'sdk' else service)
                        self.assertEqual(attrs['service.namespace'], 'sdk-namespace' if mode == 'sdk' else 'mecanica')
                        self.assertEqual(attrs['service.version'], 'sdk-version' if mode == 'sdk' else 'test-revision')
                        self.assertTrue(attrs.get('service.instance.id'))
                        _, scopes, records = SIGNALS[signal]
                        self.assertEqual(sum(len(scope[records]) for scope in resource[scopes]), 1)
                        found.add((signal, service, mode))
                time.sleep(0.1)
            self.assertEqual(len(found), expected, f'Missing signals: {found}')
            if cloudwatch:
                self.assertEqual(found, set(sqs_series(environment)))
                self.report['environments'].setdefault(environment, {}).update(sqs_runtime='passed', sqs_series=len(found))
            else:
                self.report['environments'].setdefault(environment, {}).update(runtime='passed', exported_signal_cases=len(found), services=SERVICES)
        finally:
            logs = subprocess.run(['docker', 'logs', name], capture_output=True, text=True, encoding='utf-8', errors='replace', timeout=20)
            directory = OUTPUT / environment / ('sqs' if cloudwatch else '.')
            directory.mkdir(parents=True, exist_ok=True)
            (directory / 'runtime.log').write_text(logs.stdout + logs.stderr, encoding='utf-8')
            fixture_logs = subprocess.run(['docker', 'logs', fixture_name], capture_output=True, text=True, encoding='utf-8', errors='replace', timeout=20)
            (directory / 'fixture.log').write_text(fixture_logs.stdout + fixture_logs.stderr, encoding='utf-8')
            subprocess.run(['docker', 'rm', '-f', name, fixture_name], capture_output=True, timeout=30)
            subprocess.run(['docker', 'network', 'rm', network], capture_output=True, timeout=20)


    def inspect_sqs_resource(self, resource, environment, found):
        attrs = {item['key']: item['value'].get('stringValue') for item in resource['resource']['attributes']}
        self.assertEqual(attrs['deployment.environment.name'], environment)
        self.assertEqual(attrs['cloud.region'], 'us-east-1')
        self.assertEqual(attrs['cloud.provider'], 'aws')
        self.assertEqual(attrs['cloud.account.id'], '121754142617')
        expected = sqs_series(environment)
        self.assertNotIn('PRIVATE_DO_NOT_EXPORT', json.dumps(resource))
        for scope in resource['scopeMetrics']:
            for metric in scope['metrics']:
                self.assertTrue(metric['name'].startswith('amazonaws.com/AWS/SQS/'))
                native = metric['name'].removeprefix('amazonaws.com/AWS/SQS/')
                self.assertEqual(metric['unit'], 's' if native == 'ApproximateAgeOfOldestMessage' else '1')
                self.assertIn('gauge', metric)
                for point in metric['gauge']['dataPoints']:
                    values = {item['key']: item['value'].get('stringValue') for item in point['attributes']}
                    self.assertEqual(set(values), {'Namespace', 'MetricName', 'stat', 'QueueName'})
                    self.assertEqual(values['Namespace'], 'AWS/SQS')
                    self.assertEqual(values['MetricName'], native)
                    self.assertEqual(values['stat'], 'Maximum')
                    key = (native, values['QueueName'])
                    self.assertIn(key, expected)
                    self.assertEqual(float(point.get('asDouble', point.get('asInt', -1))), expected.index(key))
                    found.add(key)


if __name__ == '__main__':
    if '--fixture' in sys.argv:
        server = ThreadingHTTPServer(('0.0.0.0', 8080), FixtureHandler)
        server.records, server.records_lock = [], threading.Lock()
        server.serve_forever()
    else:
        unittest.main(verbosity=2)
