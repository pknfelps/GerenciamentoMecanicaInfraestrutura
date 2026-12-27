"""Build/verify the external OpenAPI candidate from pinned, preserved source bytes.

This command is offline and never deploys, downloads contracts or publishes a release.
"""
import argparse
import copy
import hashlib
import json
from pathlib import Path
import re

from openapi_contract import MAP_FILE, METHODS, read_json, validate_route_map, validate_routes, validate_sha

ROOT = Path(__file__).resolve().parents[1]
DEFAULT = ROOT / 'contracts/release-candidate/manifest.json'
REPOSITORY = 'pknfelps/GerenciamentoMecanicaInfraestrutura'


def encode(value):
    return (json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True) + '\n').encode('utf-8')


def sha256(raw):
    return hashlib.sha256(raw).hexdigest()


def pinned_file(root, record):
    path = (root / record['file']).resolve()
    if not path.is_relative_to(root.resolve()):
        raise ValueError('Input file escapes the manifest directory.')
    validate_sha(record['revision'])
    if not re.fullmatch(r'[0-9a-f]{64}', record['sha256']):
        raise ValueError('Expected a full SHA-256.')
    if sha256(path.read_bytes()) != record['sha256']:
        raise ValueError(f'Checksum mismatch: {record["file"]}')
    return read_json(path)


def pointer(document, ref):
    if not isinstance(ref, str) or not ref.startswith('#/'):
        raise ValueError(f'Only local JSON references are accepted: {ref}')
    value = document
    try:
        for token in ref[2:].split('/'):
            if re.search(r'~(?![01])', token):
                raise ValueError(f'Invalid JSON pointer: {ref}')
            token = token.replace('~1', '/').replace('~0', '~')
            value = value[int(token)] if isinstance(value, list) else value[token]
    except (KeyError, IndexError, TypeError, ValueError) as error:
        raise ValueError(f'Unresolved JSON pointer: {ref}') from error
    return value


def walk(value):
    if isinstance(value, dict):
        yield value
        for child in value.values():
            yield from walk(child)
    elif isinstance(value, list):
        for child in value:
            yield from walk(child)


def validate_references(document):
    for item in walk(document):
        if '$ref' in item:
            pointer(document, item['$ref'])
        for target in item.get('discriminator', {}).get('mapping', {}).values():
            pointer(document, target)


def source_info(record):
    return {**record, 'commitUrl': f'https://github.com/{record["repository"]}/commit/{record["revision"]}'}


def namespaced(document, component):
    prefix = component.replace('-', '_') + '_'
    aliases = {}
    for kind, entries in document.get('components', {}).items():
        for name in entries:
            # Shared JWT scheme must be identical across all six sources.
            target = name if kind == 'securitySchemes' and name == 'Bearer' else prefix + name
            escape = lambda text: text.replace('~', '~0').replace('/', '~1')
            aliases[f'#/components/{kind}/{escape(name)}'] = f'#/components/{kind}/{escape(target)}'

    def reference(ref):
        pointer(document, ref)
        parts = ref.split('/')
        base = '/'.join(parts[:4])
        if base not in aliases:
            raise ValueError(f'Reference outside source components: {ref}')
        return aliases[base] + ref[len(base):]

    def rewrite(value):
        if isinstance(value, list):
            return [rewrite(child) for child in value]
        if not isinstance(value, dict):
            return value
        if 'operationRef' in value or 'callbacks' in value:
            raise ValueError('Operation references/callbacks require explicit external-contract support.')
        if 'servers' in value:
            raise ValueError('Source-level server overrides must be removed from public inputs.')
        result = {key: rewrite(child) for key, child in value.items()}
        if '$ref' in value:
            result['$ref'] = reference(value['$ref'])
        if 'discriminator' in value and 'mapping' in value['discriminator']:
            result['discriminator']['mapping'] = {
                key: reference(ref) for key, ref in value['discriminator']['mapping'].items()}
        if 'operationId' in value:
            result['operationId'] = prefix + value['operationId']
        if 'security' in value:
            result['security'] = [
                {(key if key == 'Bearer' else prefix + key): scopes for key, scopes in rule.items()}
                for rule in value['security']]
        return result

    result = rewrite({key: value for key, value in document.items() if key != 'servers'})
    result['components'] = {}
    for kind, entries in document.get('components', {}).items():
        result['components'][kind] = {
            (name if kind == 'securitySchemes' and name == 'Bearer' else prefix + name): rewrite(value)
            for name, value in entries.items()}
    return result


def consolidate(manifest_path):
    manifest = read_json(manifest_path)
    if manifest['schemaVersion'] != 1 or manifest['status'] != 'candidate':
        raise ValueError('This tool prepares a candidate; deployment/release acceptance is separate.')
    if not re.fullmatch(r'[a-zA-Z0-9][a-zA-Z0-9._-]{0,99}', manifest['version']):
        raise ValueError('Invalid candidate version.')
    root = manifest_path.parent
    route_record = manifest['routeMap']
    if route_record['repository'] != REPOSITORY:
        raise ValueError('Unexpected route-map repository.')
    route_map = pinned_file(root, route_record)
    validate_route_map(route_map)
    if manifest['sources'].keys() != route_map.keys():
        raise ValueError('Candidate must contain exactly every mapped component.')
    result = {
        'openapi': '3.0.3',
        'info': {'title': 'Mecânica — API externa', 'version': manifest['version'],
                 'description': 'Candidato de contrato. Não comprova deploy ou aceite em Hom. '
                                'Configure o endpoint do Gateway antes de executar requisições. '
                                'x-allowed-roles informa os perfis exigidos pelo mapa público. '
                                'O webhook Mercado Pago dispensa JWT e valida sua assinatura própria.'},
        'servers': [{'url': 'https://gateway.invalid/hom',
                     'description': 'Placeholder sem ambiente ativo; substituir pelo endpoint provisionado.'}],
        'paths': {}, 'components': {}, 'x-release-status': 'candidate',
        'x-route-map': source_info(route_record),
        'x-source-revisions': {name: source_info(record) for name, record in manifest['sources'].items()}}
    for component in sorted(route_map):
        record = manifest['sources'][component]
        if record['repository'] != route_map[component]['repository']:
            raise ValueError(f'Unexpected repository for {component}.')
        if record['kind'] not in ('git', 'dotnet-generated') or not record['sourcePath']:
            raise ValueError(f'Invalid source origin for {component}.')
        document = pinned_file(root, record)
        validate_routes(document, route_map[component]['routes'])
        validate_references(document)
        transformed = namespaced(document, component)
        for kind, entries in transformed.get('components', {}).items():
            destination = result['components'].setdefault(kind, {})
            for name, item in entries.items():
                if name in destination and destination[name] != item:
                    raise ValueError(f'Conflicting component: {kind}/{name}')
                destination[name] = item
        for path, item in transformed['paths'].items():
            if set(item) - METHODS - {'parameters', 'summary', 'description'}:
                raise ValueError(f'Unsupported path attributes: {path}')
            for method in sorted(item.keys() & METHODS):
                operation = copy.deepcopy(item[method])
                if 'parameters' in item:
                    # Method parameters override inherited parameters by (name, in).
                    params = {}
                    for parameter in item['parameters'] + operation.get('parameters', []):
                        resolved = pointer(transformed, parameter['$ref']) if '$ref' in parameter else parameter
                        params[(resolved['name'], resolved['in'])] = parameter
                    operation['parameters'] = list(params.values())
                for key in ('summary', 'description'):
                    if key in item:
                        operation.setdefault(key, item[key])
                roles = route_map[component]['routes'][f'{method.upper()} {path}']
                operation['security'] = operation.get('security', transformed.get('security', []))
                if 'x-allowed-roles' in operation and sorted(operation['x-allowed-roles']) != sorted(roles):
                    raise ValueError(f'Profile mismatch: {method} {path}')
                operation.update({'x-allowed-roles': roles, 'x-source-component': component,
                                  'x-source-commit': record['revision']})
                result['paths'].setdefault(path, {})[method] = operation
    expected = {operation: roles for entry in route_map.values() for operation, roles in entry['routes'].items()}
    validate_routes(result, expected)
    validate_references(result)
    ids = [operation['operationId'] for item in result['paths'].values()
           for method, operation in item.items() if method in METHODS and 'operationId' in operation]
    if len(ids) != len(set(ids)):
        raise ValueError('Duplicate operationId after consolidation.')
    return result


def validate_formally(document):
    from openapi_spec_validator import OpenAPIV30SpecValidator
    OpenAPIV30SpecValidator(document).validate()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('command', choices=('build', 'verify'))
    parser.add_argument('--manifest', type=Path, default=DEFAULT)
    parser.add_argument('--route-map', type=Path, default=MAP_FILE)
    args = parser.parse_args()
    manifest = read_json(args.manifest)
    if read_json(args.route_map) != pinned_file(args.manifest.parent, manifest['routeMap']):
        raise ValueError('Current route map differs from the candidate; regenerate and review the release.')
    document = consolidate(args.manifest)
    # Validate source documents as well as the result, without fetching external refs.
    for source in manifest['sources'].values():
        validate_formally(read_json(args.manifest.parent / source['file']))
    validate_formally(document)
    raw = encode(document)
    target = args.manifest.parent / 'openapi.json'
    checksum = args.manifest.parent / 'openapi.json.sha256'
    checksum_bytes = f'{sha256(raw)}  openapi.json\n'.encode('ascii')
    if args.command == 'build':
        target.write_bytes(raw)
        checksum.write_bytes(checksum_bytes)
    elif target.read_bytes() != raw or checksum.read_bytes() != checksum_bytes:
        raise ValueError('Consolidated bytes/checksum differ from pinned inputs; rebuild and review.')
    operations = sum(len(set(item) & METHODS) for item in document['paths'].values())
    print(json.dumps({'status': 'candidate', 'version': document['info']['version'],
                      'sources': len(document['x-source-revisions']), 'operations': operations,
                      'sha256': sha256(raw), 'formalOpenApiValidation': 'passed'}))


if __name__ == '__main__':
    main()
