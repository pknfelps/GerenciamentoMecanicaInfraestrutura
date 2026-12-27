"""Valida o YAML v3 e exporta somente artefatos locais para o runner de testes."""
import argparse
import hashlib
import json
from pathlib import Path
import re
from urllib.parse import urlsplit
from urllib.request import urlopen

import yaml
from jsonschema import Draft7Validator

from contract_lock import load_locked_contract


def require(condition, message):
    if not condition:
        raise ValueError(message)


def load_collection(directory, root=True):
    """Normaliza a estrutura nativa v3 para validação e exportação local."""
    definition = directory / '.resources/definition.yaml'
    collection = yaml.safe_load(definition.read_text(encoding='utf-8'))
    require(collection['$kind'] == 'collection', f'Definição inválida: {definition}')
    if not root:
        collection['name'] = collection.get('name', directory.name)
    collection['items'] = []
    for path in directory.iterdir():
        if path.name == '.resources':
            continue
        if path.is_dir():
            item = load_collection(path, root=False)
        elif path.name.endswith('.request.yaml'):
            item = yaml.safe_load(path.read_text(encoding='utf-8'))
            require(item['$kind'] == 'http-request', f'Requisição inválida: {path}')
            item['name'] = item.get('name', path.name.removesuffix('.request.yaml'))
            item['headers'] = [{'key': key, 'value': value} for key, value in item.get('headers', {}).items()]
            if item.get('auth'):
                item['auth']['credentials'] = [
                    {'key': key, 'value': value} for key, value in item['auth'].get('credentials', {}).items()
                ]
        else:
            continue
        require(isinstance(item.get('order'), int), f'Ordem ausente ou inválida: {path}')
        collection['items'].append(item)
    orders = [item['order'] for item in collection['items']]
    require(len(orders) == len(set(orders)), f'Ordem duplicada: {directory}')
    collection['items'].sort(key=lambda item: item['order'])
    for item in collection['items']:
        del item['order']
    return collection


def walk(item):
    for child in item.get('items', []):
        if child['$kind'] == 'http-request':
            yield child
        else:
            yield from walk(child)


def convert(item, root=False):
    events = [{'listen': 'prerequest' if script['type'].endswith('beforeRequest') else 'test',
               'script': {'type': 'text/javascript', 'exec': script['code'].splitlines()}}
              for script in item.get('scripts', [])]
    result = {'name': item['name']}
    if 'id' in item:
        result['id'] = item['id']
    if item.get('description'):
        result['description'] = item['description']
    if events:
        result['event'] = events
    if item['$kind'] == 'http-request':
        request = {'method': item['method'], 'url': item['url'], 'header': item.get('headers', [])}
        if item.get('auth'):
            request['auth'] = {'type': item['auth']['type'], item['auth']['type']: item['auth'].get('credentials', [])}
        if item.get('body'):
            request['body'] = {'mode': 'raw', 'raw': item['body']['content'], 'options': {'raw': {'language': 'json'}}}
        result['request'] = request
    else:
        result['item'] = [convert(child) for child in item['items']]
    if root:
        result['info'] = {'name': result.pop('name'), '_postman_id': result.pop('id'),
                          'schema': 'https://schema.getpostman.com/json/collection/v2.1.0/collection.json',
                          'description': result.pop('description', '')}
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--schema', type=Path)
    parser.add_argument('--root', type=Path, default=Path(__file__).resolve().parent)
    parser.add_argument('--output', type=Path)
    args = parser.parse_args()
    root = args.root.resolve()
    output = (args.output or root.parent / 'artifacts/postman').resolve()
    output.mkdir(parents=True, exist_ok=True)
    lock = json.loads((root / 'contract-lock.json').read_text(encoding='utf-8'))
    schema_file = args.schema or output / 'collection-v3.schema.json'
    if not schema_file.exists():
        with urlopen(lock['format_schema'], timeout=30) as response:
            schema_file.write_bytes(response.read())
    require(hashlib.sha256(schema_file.read_bytes()).hexdigest() == lock['format_schema_sha256'], 'Schema Postman diferente da revisão conferida.')
    schema = json.loads(schema_file.read_bytes())
    collection = load_collection(root / 'Fase4')
    Draft7Validator.check_schema(schema)
    Draft7Validator(schema).validate(collection)
    environment = yaml.safe_load((root / 'environments/Hom.environment.yaml').read_text(encoding='utf-8'))
    Draft7Validator(schema).evolve(schema={'$ref': '#/definitions/v3-variables'}).validate(environment['values'])
    variables = {item['key']: item.get('value', '') for item in environment['values']}
    require(len(variables) == len(environment['values']), 'Variáveis duplicadas.')
    for key, value in variables.items():
        if key.endswith(('_token', '_password', '_code', '_challenge_id', '_order_id', '_quote_version', '_charge_id')) or key in ['customer_id', 'vehicle_id', 'service_id', 'material_id', 'gateway_url']:
            require(value == '', f'Dado de sessão/ambiente deve estar vazio: {key}')
    api = load_locked_contract(root, lock)
    route_bytes = (root.parent / 'config/public-routes.json').read_bytes()
    require(hashlib.sha256(route_bytes).hexdigest() == lock['route_map_sha256'], 'Mapa público mudou; reavalie a coleção e o lock.')
    route_map = json.loads(route_bytes)
    def normalized(path):
        return re.sub(r'\{[^}]+\}', '{}', path)
    public = {method + ' ' + normalized(path): roles for source in route_map.values()
              for route, roles in source['routes'].items() for method, path in [route.split(' ', 1)]}
    operation_map = {method.upper() + ' ' + normalized(path): operation for path, path_item in api['paths'].items()
                     for method, operation in path_item.items() if method in ['get', 'post', 'patch', 'delete', 'put']}
    ids, names, errors = set(), set(), []
    requests = list(walk(collection))
    samples = {key: (value or '11111111-1111-4111-8111-111111111111') for key, value in variables.items()}
    samples.update(gateway_url='https://gateway.example.invalid/hom', customer_document='662.119.730-63',
                   vehicle_plate='CVC2025', service_description='Servico de teste', material_name='Material', material_brand='Teste',
                   customer_code='12345678')
    for prefix in ['success', 'rejected', 'revision']:
        samples[prefix + '_quote_version'] = '1'
    for request in requests:
        require(request['id'] not in ids and request['name'] not in names, 'ID/nome de request duplicado.')
        ids.add(request['id']); names.add(request['name'])
        require(request['url'].startswith('{{gateway_url}}/'), f'Request fora do Gateway: {request["name"]}')
        require('/budget' not in request['url'] and '/internal/' not in request['url'] and '/health/' not in request['url'], 'Rota legada/interna fora do escopo público.')
        path = request['url'].removeprefix('{{gateway_url}}').split('?', 1)[0]
        path = re.sub(r'\{\{[^}]+\}\}', '{}', path)
        route = request['method'] + ' ' + path
        require(route in public and route in operation_map, f'Operação fora do contrato: {route}')
        roles = public[route]
        if roles:
            token = request.get('auth', {}).get('credentials', [{}])[0].get('value')
            require(any(token == '{{' + role.lower() + '_token}}' for role in roles), f'Perfil incompatível: {request["name"]}')
        else:
            require(not request.get('auth'), 'Operação anônima não deve herdar token de outro perfil.')
        if request.get('body'):
            body = request['body']['content']
            for key in re.findall(r'\{\{([^}]+)\}\}', body):
                require(key in variables or key == 'identity_body', f'Variável de corpo ausente: {key}')
            if body == '{{identity_body}}':
                payload = {'name': 'Mechanic', 'password': 'synthetic', 'role': 'Mechanic'}
            else:
                payload = json.loads(re.sub(r'\{\{([^}]+)\}\}', lambda match: str(samples[match[1]]), body))
            operation = operation_map[route]
            body_schema = operation.get('requestBody', {}).get('content', {}).get('application/json', {}).get('schema')
            require(body_schema is not None, f'Corpo não permitido: {route}')
            Draft7Validator(api).evolve(schema=body_schema).validate(payload)
        for source in [request['url'], json.dumps(request.get('auth', {}))]:
            require(all(name in variables for name in re.findall(r'\{\{([^}]+)\}\}', source)), f'Variável não declarada: {request["name"]}')
    expected_folders = ['00 Preparacao manual', '01 Aprovacao pagamento e entrega', '02 Recusa definitiva', '03 Pedido de alteracao']
    require([item['name'] for item in collection['items']] == expected_folders, 'Roteiros não organizados na mesma coleção.')
    (output / 'collection.newman.json').write_text(json.dumps(convert(collection, root=True), indent=2, ensure_ascii=False), encoding='utf-8')
    (output / 'environment.template.json').write_text(json.dumps({'name': environment['name'], 'values': environment['values']}, indent=2, ensure_ascii=False), encoding='utf-8')
    report = {'result': 'passed', 'canonical_format': 'YAML v3', 'requests': len(requests),
              'folders': expected_folders, 'request_bodies': sum('body' in request for request in requests),
              'contract_status': lock['contract']['status'], 'contract_sha256': lock['contract']['sha256'],
              'route_map_sha256': lock['route_map_sha256'], 'schema_sha256': lock['format_schema_sha256'],
              'release_status': lock['release']['status'], 'release_version': lock['release']['version'],
              'release_revision': lock['release']['revision'],
              'historical_hom': lock['hom_execution']['status'],
              'hom_execution': 'not-executed-by-local-validation'}
    (output / 'structure-verification.json').write_text(json.dumps(report, indent=2), encoding='utf-8')
    print(json.dumps(report))


if __name__ == '__main__':
    main()
