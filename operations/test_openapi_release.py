import copy
import json
import io
from contextlib import redirect_stdout
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from openapi_release import (consolidate, encode, main, namespaced, pinned_file, pointer,
                             sha256, validate_formally, validate_references, DEFAULT)


class CandidateContractTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.root = Path(self.directory.name)
        self.source = {
            'openapi': '3.0.3', 'info': {'title': 'Test API', 'version': '1'},
            'paths': {'/Test': {'get': {'operationId': 'get', 'security': [{'Bearer': []}],
                'responses': {'200': {'description': 'OK', 'content': {'application/json': {
                    'schema': {'$ref': '#/components/schemas/Result'}}}}}}}},
            'components': {'schemas': {'Result': {'type': 'object', 'properties': {
                'next': {'$ref': '#/components/schemas/Result'}}}},
                'securitySchemes': {'Bearer': {'type': 'http', 'scheme': 'bearer'}}}}
        self.mapping = {name: {'repository': f'pknfelps/{name}',
                               'routes': {f'GET /{name}': ['Mechanic']}}
                        for name in ('alpha', 'beta')}
        self.manifest = {'schemaVersion': 1, 'version': 'test-rc1', 'status': 'candidate',
            'routeMap': self.record('routes.json', 'pknfelps/GerenciamentoMecanicaInfraestrutura', self.mapping),
            'sources': {}}
        for name in self.mapping:
            document = copy.deepcopy(self.source)
            document['paths'][f'/{name}'] = document['paths'].pop('/Test')
            self.manifest['sources'][name] = self.record(f'{name}.json', f'pknfelps/{name}', document)
        self.save_manifest()

    def record(self, filename, repository, document):
        raw = encode(document)
        (self.root / filename).write_bytes(raw)
        return {'revision': 'a' * 40, 'file': filename, 'repository': repository,
                'sha256': sha256(raw), 'sourcePath': 'src/api.csproj', 'kind': 'dotnet-generated'}

    def save_manifest(self):
        self.path = self.root / 'manifest.json'
        self.path.write_bytes(encode(self.manifest))

    def change_source(self, name, mutation):
        record = self.manifest['sources'][name]
        document = json.loads((self.root / record['file']).read_bytes())
        mutation(document)
        self.manifest['sources'][name] = self.record(record['file'], record['repository'], document)
        self.save_manifest()

    def test_namespaced_recursive_schemas_and_operation_ids_preserve_both_sources(self):
        result = consolidate(self.path)
        validate_formally(result)
        for name in self.mapping:
            schema = result['components']['schemas'][f'{name}_Result']
            self.assertEqual(schema['properties']['next']['$ref'], f'#/components/schemas/{name}_Result')
            self.assertEqual(result['paths'][f'/{name}']['get']['operationId'], f'{name}_get')
        self.assertEqual(len(result['components']['securitySchemes']), 1)

    def test_deterministic_and_does_not_mutate_sources(self):
        before = {p.name: p.read_bytes() for p in self.root.iterdir()}
        first = encode(consolidate(self.path))
        self.manifest['sources'] = dict(reversed(list(self.manifest['sources'].items())))
        self.save_manifest()
        self.assertEqual(first, encode(consolidate(self.path)))
        for name, raw in before.items():
            if name != 'manifest.json':
                self.assertEqual((self.root / name).read_bytes(), raw)

    def test_tampered_source_rejected(self):
        (self.root / 'alpha.json').write_bytes(b'{}')
        with self.assertRaisesRegex(ValueError, 'Checksum mismatch'):
            consolidate(self.path)

    def test_wrong_repository_and_short_revision_rejected(self):
        for field, value, message in [('repository', 'pknfelps/other', 'Unexpected repository'),
                                       ('revision', 'abcdef0', 'full git SHA')]:
            with self.subTest(field=field):
                original = self.manifest['sources']['alpha'][field]
                self.manifest['sources']['alpha'][field] = value
                self.save_manifest()
                with self.assertRaisesRegex(ValueError, message):
                    consolidate(self.path)
                self.manifest['sources']['alpha'][field] = original

    def test_route_map_tampering_and_directory_escape_rejected(self):
        record = copy.deepcopy(self.manifest['routeMap'])
        record['file'] = '../outside.json'
        with self.assertRaisesRegex(ValueError, 'escapes'):
            pinned_file(self.root, record)
        (self.root / 'routes.json').write_bytes(b'{}')
        with self.assertRaisesRegex(ValueError, 'Checksum mismatch'):
            consolidate(self.path)

    def test_partial_and_unexpected_components_rejected(self):
        self.manifest['sources'].pop('alpha')
        self.save_manifest()
        with self.assertRaisesRegex(ValueError, 'every mapped component'):
            consolidate(self.path)

    def test_extra_internal_route_rejected(self):
        self.change_source('alpha', lambda d: d['paths'].update({'/internal/ping': {}}))
        with self.assertRaisesRegex(ValueError, 'Invalid public route'):
            consolidate(self.path)

    def test_missing_operation_and_removed_security_rejected(self):
        self.change_source('alpha', lambda d: d['paths']['/alpha']['get'].update({'security': []}))
        with self.assertRaisesRegex(ValueError, 'must require Bearer'):
            consolidate(self.path)
        self.change_source('alpha', lambda d: d['paths'].clear())
        with self.assertRaisesRegex(ValueError, 'Public route mismatch'):
            consolidate(self.path)

    def test_public_operations_do_not_inherit_bearer(self):
        self.mapping['alpha']['routes']['GET /alpha'] = []
        self.manifest['routeMap'] = self.record('routes.json', self.manifest['routeMap']['repository'], self.mapping)
        self.change_source('alpha', lambda d: d['paths']['/alpha']['get'].update({'security': []}))
        result = consolidate(self.path)
        self.assertEqual(result['paths']['/alpha']['get']['security'], [])
        self.assertEqual(result['paths']['/alpha']['get']['x-allowed-roles'], [])

    def test_inherited_security_materialized_per_operation(self):
        def change(document):
            document['security'] = document['paths']['/alpha']['get'].pop('security')
        self.change_source('alpha', change)
        self.assertEqual(consolidate(self.path)['paths']['/alpha']['get']['security'], [{'Bearer': []}])

    def test_role_mismatch_rejected(self):
        self.change_source('alpha', lambda d: d['paths']['/alpha']['get'].update({'x-allowed-roles': ['Admin']}))
        with self.assertRaisesRegex(ValueError, 'Profile mismatch'):
            consolidate(self.path)

    def test_broken_and_external_references_rejected(self):
        for ref in ('#/components/schemas/Missing', 'https://example.invalid/schema.json'):
            with self.subTest(ref=ref):
                self.change_source('alpha', lambda d: d['components']['schemas']['Result'].update({'$ref': ref}))
                with self.assertRaises(ValueError):
                    consolidate(self.path)

    def test_discriminator_and_escaped_nested_pointer_rewritten(self):
        document = copy.deepcopy(self.source)
        document['components']['schemas']['A/B~C'] = {'type': 'string'}
        document['components']['schemas']['Result']['discriminator'] = {
            'propertyName': 'kind', 'mapping': {'result': '#/components/schemas/A~1B~0C'}}
        document['components']['schemas']['Child'] = {
            '$ref': '#/components/schemas/Result/properties/next'}
        transformed = namespaced(document, 'alpha')
        validate_references(transformed)
        self.assertEqual(transformed['components']['schemas']['alpha_Result']['discriminator']['mapping']['result'],
                         '#/components/schemas/alpha_A~1B~0C')
        self.assertEqual(transformed['components']['schemas']['alpha_Child']['$ref'],
                         '#/components/schemas/alpha_Result/properties/next')

    def test_path_parameters_inherited_and_operation_override_preserved(self):
        def change(document):
            item = document['paths']['/alpha']
            item['parameters'] = [{'name': 'q', 'in': 'query', 'schema': {'type': 'string'}}]
            item['get']['parameters'] = [{'name': 'q', 'in': 'query', 'schema': {'type': 'integer'}}]
        self.change_source('alpha', change)
        parameters = consolidate(self.path)['paths']['/alpha']['get']['parameters']
        self.assertEqual(len(parameters), 1)
        self.assertEqual(parameters[0]['schema']['type'], 'integer')

    def test_conflicting_shared_bearer_rejected(self):
        self.change_source('alpha', lambda d: d['components']['securitySchemes']['Bearer'].update({'description': 'different'}))
        with self.assertRaisesRegex(ValueError, 'Conflicting component'):
            consolidate(self.path)

    def test_server_overrides_and_callbacks_rejected(self):
        for key, value in [('servers', [{'url': 'https://internal.invalid'}]), ('callbacks', {})]:
            document = copy.deepcopy(self.source)
            document['paths']['/Test']['get'][key] = value
            with self.assertRaises(ValueError):
                namespaced(document, 'alpha')

    def test_release_claim_rejected_without_deployment_evidence(self):
        self.manifest['status'] = 'released'
        self.save_manifest()
        with self.assertRaisesRegex(ValueError, 'candidate'):
            consolidate(self.path)

    def test_duplicate_operation_ids_rejected(self):
        self.mapping['alpha']['routes']['POST /alpha'] = ['Mechanic']
        self.manifest['routeMap'] = self.record('routes.json', self.manifest['routeMap']['repository'], self.mapping)
        self.change_source('alpha', lambda d: d['paths']['/alpha'].update({'post': copy.deepcopy(d['paths']['/alpha']['get'])}))
        with self.assertRaisesRegex(ValueError, 'Duplicate operationId'):
            consolidate(self.path)

    def test_formal_validator_catches_invalid_response(self):
        document = consolidate(self.path)
        del document['paths']['/alpha']['get']['responses']['200']['description']
        with self.assertRaises(Exception):
            validate_formally(document)

    def run_cli(self, command):
        with patch('sys.argv', ['openapi_release.py', command, '--manifest', str(self.path),
                               '--route-map', str(self.root / 'routes.json')]), redirect_stdout(io.StringIO()):
            main()

    def test_cli_rejects_outdated_route_map(self):
        current = self.root / 'current-routes.json'
        current.write_bytes(b'{}')
        with patch('sys.argv', ['openapi_release.py', 'build', '--manifest', str(self.path), '--route-map', str(current)]):
            with self.assertRaisesRegex(ValueError, 'Current route map differs'):
                main()

    def test_cli_build_verify_and_tampered_output_or_checksum(self):
        self.run_cli('build')
        self.run_cli('verify')
        for filename in ('openapi.json', 'openapi.json.sha256'):
            with self.subTest(filename=filename):
                self.run_cli('build')
                (self.root / filename).write_bytes(b'tampered')
                with self.assertRaisesRegex(ValueError, 'bytes/checksum differ'):
                    self.run_cli('verify')

    def test_cli_rejects_invalid_source_schema_before_writing_output(self):
        self.change_source('alpha', lambda d: d['components']['schemas']['Result'].update({'type': 'invalid'}))
        with self.assertRaises(Exception):
            self.run_cli('build')
        self.assertFalse((self.root / 'openapi.json').exists())

    def test_duplicate_json_keys_rejected_even_with_matching_digest(self):
        record = self.manifest['sources']['alpha']
        raw = b'{"openapi":"3.0.3","openapi":"3.1.0"}'
        (self.root / record['file']).write_bytes(raw)
        record['sha256'] = sha256(raw)
        self.save_manifest()
        with self.assertRaisesRegex(ValueError, 'Duplicate JSON key'):
            consolidate(self.path)

    def test_historical_compatibility_hash_matches_current_candidate(self):
        report = json.loads((DEFAULT.parent / 'hom-contract-compatibility.json').read_bytes())
        manifest = json.loads(DEFAULT.read_bytes())
        for name, evidence in report['components'].items():
            with self.subTest(component=name):
                current = json.loads((DEFAULT.parent / manifest['sources'][name]['file']).read_bytes())
                canonical = (json.dumps(current, ensure_ascii=False, sort_keys=True, separators=(',', ':')) + '\n').encode()
                self.assertEqual(sha256(canonical), evidence['canonicalJsonSha256'])
                self.assertEqual(evidence['currentRevision'], manifest['sources'][name]['revision'])
                self.assertTrue(evidence['jsonEqual'])

    def test_preserved_candidate_is_valid_and_exactly_matches_generated_bytes(self):
        result = consolidate(DEFAULT)
        validate_formally(result)
        self.assertEqual(encode(result), (DEFAULT.parent / 'openapi.json').read_bytes())
        self.assertEqual(sum(len(item) for item in result['paths'].values()), 43)


if __name__ == '__main__':
    unittest.main()
