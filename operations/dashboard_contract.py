"""Offline checks for versioned dashboard JSON and telemetry query contracts.

This checks structure and known query invariants, not the New Relic NRQL parser.
"""
import argparse
import json
from pathlib import Path
import re

ROOT = Path(__file__).resolve().parents[1]
NAMES = ('operations', 'orders', 'integrations')
GAUGES = ('mecanica.quotes.awaiting.', 'amazonaws.com/AWS/SQS/')
CASE_IDS = re.compile(r'\b(order_id|message_id|operation_id|charge_id|quote_version)\b')
VARIABLE = re.compile(r'{{\s*(\w+)\s*}}')


def load_dashboards(root=ROOT, account_id=1):
    if not isinstance(account_id, int) or isinstance(account_id, bool) or account_id <= 0:
        raise ValueError('Account ID must be a positive integer.')
    result = {}
    for name in NAMES:
        text = (root / 'observability/newrelic/dashboards' / (name + '.json.tftpl')).read_text(encoding='utf-8')
        text = text.replace('${account_id}', str(account_id))
        if '${' in text:
            raise ValueError('Unsupported template expansion; validate with Terraform.')
        result[name] = json.loads(text)
    return result


def require(condition, message):
    if not condition:
        raise ValueError(message)


def validate_dashboards(dashboards, account_id=1):
    require(set(dashboards) == set(NAMES), 'Keep exactly the three existing dashboards.')
    report = {'result': 'passed', 'scope': 'offline JSON, layout and telemetry query contracts',
              'nrql_execution': 'pending New Relic', 'dashboards': {}}
    for name, dashboard in dashboards.items():
        require(dashboard.get('permissions') == 'PUBLIC_READ_ONLY', f'{name}: permissions changed.')
        variables = dashboard.get('variables', [])
        by_name = {variable['name']: variable for variable in variables}
        require(len(by_name) == len(variables), f'{name}: duplicate variable.')
        environment = by_name.get('environment', {})
        require(environment.get('type') == 'ENUM' and not environment.get('isMultiSelection'), f'{name}: environment must be single select.')
        require({item['value'] for item in environment.get('items', [])} == {'hom', 'prd'}, f'{name}: invalid environments.')
        require(environment.get('replacementStrategy') == 'STRING', f'{name}: environment must be a quoted string.')
        for variable in variables:
            require(variable.get('replacementStrategy') == 'STRING', f'{name}: unsafe variable replacement.')
            require(variable.get('type') in ('ENUM', 'STRING'), f'{name}: unexpected variable type.')
            defaults = [item['value']['string'] for item in variable.get('defaultValues', [])]
            require(bool(defaults), f'{name}: missing default.')
            if variable['type'] == 'ENUM':
                choices = {item['value'] for item in variable['items']}
                require(set(defaults) <= choices, f'{name}: invalid default.')
        pages = dashboard.get('pages', [])
        require(pages, f'{name}: missing pages.')
        require(len({page['name'] for page in pages}) == len(pages), f'{name}: duplicate page.')
        query_count = 0
        for page in pages:
            occupied = set()
            for widget in page['widgets']:
                label = f"{name}/{page['name']}/{widget['title']}"
                layout = widget['layout']
                row, column, width, height = (layout[key] for key in ['row', 'column', 'width', 'height'])
                require(all(isinstance(value, int) and value > 0 for value in [row, column, width, height]), label + ': invalid layout.')
                require(column + width <= 13, label + ': widget outside grid.')
                cells = {(r, c) for r in range(row, row + height) for c in range(column, column + width)}
                require(not occupied.intersection(cells), label + ': overlapping widgets.')
                occupied.update(cells)
                config = widget['rawConfiguration']
                if widget['visualization']['id'] == 'viz.markdown':
                    require(bool(config.get('text')), label + ': empty explanation.')
                    continue
                require(config.get('nrqlQueries'), label + ': no query.')
                for query in config['nrqlQueries']:
                    query_count += 1
                    sql = query['query']
                    require(query.get('accountId') == account_id, label + ': wrong account binding.')
                    require(set(VARIABLE.findall(sql)) <= set(by_name), label + ': undefined variable.')
                    # Known runtime incompatibility; this is not a general NRQL parser.
                    require(not re.search(r'\bIN\s*\(\s*concat\s*\(', sql, re.IGNORECASE),
                            label + ': concat is unsupported inside IN; use equality predicates.')
                    require('`deployment.environment.name` = {{environment}}' in sql, label + ': missing environment filter.')
                    if re.search(r'\bFROM\s+Metric\b', sql, re.IGNORECASE):
                        require(not CASE_IDS.search(sql), label + ': business ID in metric query.')
                        for aggregate, metric in re.findall(r'\b(sum|latest|average|percentile|count|max|min)\(\s*`([^`]+)`', sql):
                            if metric.startswith(GAUGES):
                                require(aggregate in ('latest', 'max'), label + ': gauge must not be summed or counted.')
                        if name == 'orders':
                            if 'mecanica.orders.' in sql:
                                require("`service.name` = 'mecanica-os'" in sql, label + ': wrong OS owner.')
                            if 'mecanica.quotes.' in sql:
                                require("`service.name` = 'mecanica-pagamento'" in sql, label + ': wrong quote owner.')
                        if 'amazonaws.com/AWS/SQS/' in sql:
                            require("Namespace = 'AWS/SQS'" in sql and "stat = 'Maximum'" in sql, label + ': invalid native statistic.')
                            require("`cloud.region` = 'us-east-1'" in sql and "`cloud.account.id` = '121754142617'" in sql, label + ': missing AWS boundary.')
                            require('QueueName' in sql and '{{queue}}' in sql, label + ': missing queue selection.')
                        if 'mecanica.operations.' in sql and name == 'integrations' and page['name'] == 'Mensageria':
                            require('`service.name` IN ({{services}})' in sql, label + ': missing service selection.')
                    else:
                        require(re.search(r'\bFROM\s+(Log|Span)\b', sql, re.IGNORECASE), label + ': unsupported data source.')
                        span_projection = re.search(r'\bSELECT\s+(.+?)\s+FROM\s+Span\b', sql, re.IGNORECASE)
                        if span_projection:
                            columns = [column.strip().strip('`') for column in span_projection[1].split(',')]
                            require('span.id' not in columns, label + ': Span identifier is id, not span.id.')
                            require('id' in columns, label + ': missing Span id projection.')
                        if name == 'orders' or page['name'] == 'Mensageria':
                            require('order_id = {{order_id}}' in sql, label + ': missing case selector.')
        report['dashboards'][name] = {'pages': len(pages), 'widgets': sum(len(page['widgets']) for page in pages), 'queries': query_count}
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--account-id', type=int, default=1)
    parser.add_argument('--output', type=Path)
    arguments = parser.parse_args()
    result = validate_dashboards(load_dashboards(account_id=arguments.account_id), arguments.account_id)
    content = json.dumps(result, ensure_ascii=False, indent=2) + '\n'
    if arguments.output:
        arguments.output.parent.mkdir(parents=True, exist_ok=True)
        arguments.output.write_text(content, encoding='utf-8')
    print(content, end='')


if __name__ == '__main__':
    main()
