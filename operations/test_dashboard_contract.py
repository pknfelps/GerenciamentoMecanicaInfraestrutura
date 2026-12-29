from copy import deepcopy
from pathlib import Path
import unittest

from dashboard_contract import load_dashboards, validate_dashboards

ROOT = Path(__file__).resolve().parents[1]


class DashboardContractTests(unittest.TestCase):
    def setUp(self):
        self.dashboards = load_dashboards(ROOT, account_id=42)

    def queries(self, dashboard, page=None):
        for item in self.dashboards[dashboard]['pages']:
            if page and item['name'] != page:
                continue
            for widget in item['widgets']:
                yield from widget['rawConfiguration'].get('nrqlQueries', [])

    def test_all_templates_preserve_the_three_persistent_resources(self):
        report = validate_dashboards(self.dashboards, 42)
        self.assertEqual(report['result'], 'passed')
        self.assertEqual(report['nrql_execution'], 'pending New Relic')
        source = (ROOT / 'observability/newrelic/main.tf').read_text(encoding='utf-8')
        workflow = (ROOT / '.github/workflows/newrelic-provision.yml').read_text(encoding='utf-8')
        for name in ['operations', 'orders', 'integrations']:
            self.assertIn(f'resource "newrelic_one_dashboard_json" "{name}"', source)
            self.assertIn(f'dashboards/{name}.json.tftpl', source)
        self.assertEqual(source.count('prevent_destroy = true'), 3)
        self.assertIn('observability/newrelic', workflow)
        self.assertIn('terraform apply', workflow)

    def test_http_service_selector_covers_the_five_workloads(self):
        variable = next(item for item in self.dashboards['operations']['variables'] if item['name'] == 'service')
        self.assertEqual({item['value'] for item in variable['items']}, {'atendimento', 'os', 'catalogo-estoque', 'pagamento', 'compositor'})
        queries = list(self.queries('operations'))
        self.assertFalse(any('mecanica-api' in query['query'] for query in queries))
        self.assertTrue(any('`k8s.deployment.name` = {{service}}' in query['query'] for query in queries))
        self.assertTrue(any('percentile(`http.server.request.duration`, 95)' in query['query'] for query in queries))

    def test_quotes_have_freshness_and_replica_identity_without_summing_the_global_gauges(self):
        queries = [item['query'] for item in self.queries('orders', 'Espera de orçamento')]
        for name in ['count', 'oldest.age', 'snapshot.age']:
            self.assertTrue(any(f'latest(`mecanica.quotes.awaiting.{name}`)' in sql and 'FACET `k8s.pod.name`, `k8s.pod.uid`' in sql for sql in queries))
        self.assertTrue(any('latest(timestamp)' in sql for sql in queries))
        self.assertTrue(any('FACET outcome' in sql and 'decision.wait.duration' in sql for sql in queries))

    def test_native_sqs_queries_cover_both_environments_and_every_provisioned_queue(self):
        import json
        manifest = json.loads((ROOT / 'config/sqs-queues.json').read_text(encoding='utf-8'))
        variable = next(item for item in self.dashboards['integrations']['variables'] if item['name'] == 'queue')
        self.assertEqual({item['value'] for item in variable['items']}, {queue['name_suffix'] for queue in manifest['queues'].values()})
        queries = [item['query'] for item in self.queries('integrations', 'Mensageria')]
        for metric in ['ApproximateAgeOfOldestMessage', 'ApproximateNumberOfMessagesVisible']:
            self.assertTrue(any(f'max(`amazonaws.com/AWS/SQS/{metric}`)' in sql for sql in queries))
        self.assertTrue(any('QueueName, metricName' in sql and 'latest(timestamp)' in sql for sql in queries))

    def test_order_queries_use_distributed_milestones_without_rejected_delivery_samples(self):
        queries = [query['query'] for query in self.queries('orders')]
        self.assertFalse(any('budget_rejected' in query for query in queries))
        self.assertFalse(any('mecanica.orders.processing.failures' in query for query in queries))
        notes = ' '.join(widget['rawConfiguration'].get('text', '')
                         for page in self.dashboards['orders']['pages'] for widget in page['widgets'])
        self.assertIn('WaitingForQuote/DiagnosisCompleted', notes)
        self.assertIn('WaitingForPayment/ServiceCompleted', notes)
        self.assertIn('não estoque atual', notes)

    def test_case_navigation_keeps_ids_in_logs_and_spans(self):
        queries = [item['query'] for item in self.queries('integrations', 'Mensageria')]
        for source in ['Log', 'Span']:
            self.assertTrue(any(f'FROM {source}' in sql and 'order_id = {{order_id}}' in sql and '`service.name` IN ({{services}})' in sql for sql in queries))
        self.assertTrue(any('message_id' in sql and 'trace_id' in sql for sql in queries))

    def test_rejects_environment_leakage(self):
        query = next(self.queries('operations'))
        query['query'] = query['query'].replace('`deployment.environment.name` = {{environment}}', 'true')
        with self.assertRaisesRegex(ValueError, 'environment filter'):
            validate_dashboards(self.dashboards, 42)

    def test_rejects_missing_service_or_queue_scope(self):
        for old, new, pattern in [('`service.name` IN ({{services}})', 'true', 'service selection'), ('{{queue}}', "'foreign'", 'queue selection')]:
            altered = deepcopy(self.dashboards)
            for page in altered['integrations']['pages']:
                if page['name'] == 'Mensageria':
                    for widget in page['widgets']:
                        for query in widget['rawConfiguration'].get('nrqlQueries', []):
                            query['query'] = query['query'].replace(old, new)
            with self.assertRaisesRegex(ValueError, pattern):
                validate_dashboards(altered, 42)

    def test_rejects_summing_sqs_or_quote_gauges(self):
        for name, needle in [('orders', 'latest(`mecanica.quotes.awaiting.count`)'), ('integrations', 'max(`amazonaws.com/AWS/SQS/ApproximateNumberOfMessagesVisible`)')]:
            original = deepcopy(self.dashboards)
            for query in self.queries(name):
                query['query'] = query['query'].replace(needle, 'sum' + needle[needle.index('('):])
            with self.assertRaisesRegex(ValueError, 'gauge must not'):
                validate_dashboards(self.dashboards, 42)
            self.dashboards = original

    def test_rejects_business_id_dimensions_in_metrics(self):
        query = next(self.queries('operations'))
        query['query'] += ' FACET order_id'
        with self.assertRaisesRegex(ValueError, 'business ID'):
            validate_dashboards(self.dashboards, 42)

    def test_rejects_another_owner_for_order_and_quote_metrics(self):
        for owner in ['mecanica-os', 'mecanica-pagamento']:
            original = deepcopy(self.dashboards)
            for query in self.queries('orders'):
                query['query'] = query['query'].replace(owner, 'mecanica-api')
            with self.assertRaisesRegex(ValueError, 'wrong .* owner'):
                validate_dashboards(self.dashboards, 42)
            self.dashboards = original

    def test_rejects_wrong_statistic_or_unbound_variable(self):
        for old, new, pattern in [("stat = 'Maximum'", "stat = 'Sum'", 'native statistic'), ('{{services}}', '{{unknown}}', 'undefined variable')]:
            original = deepcopy(self.dashboards)
            for query in self.queries('integrations', 'Mensageria'):
                query['query'] = query['query'].replace(old, new)
            with self.assertRaisesRegex(ValueError, pattern):
                validate_dashboards(self.dashboards, 42)
            self.dashboards = original

    def test_rejects_overlapping_widgets_and_wrong_account(self):
        widgets = self.dashboards['operations']['pages'][0]['widgets']
        widgets[1]['layout'] = widgets[0]['layout'].copy()
        with self.assertRaisesRegex(ValueError, 'overlapping'):
            validate_dashboards(self.dashboards, 42)
        self.dashboards = load_dashboards(ROOT, 42)
        next(self.queries('orders'))['accountId'] = 43
        with self.assertRaisesRegex(ValueError, 'wrong account'):
            validate_dashboards(self.dashboards, 42)

    def test_sqs_selection_keeps_the_dlq_inside_the_same_environment_boundary(self):
        queries = [item['query'] for item in self.queries('integrations', 'Mensageria')]
        pair_queries = [sql for sql in queries if 'ApproximateAgeOfOldestMessage' in sql and 'QueueName = concat' in sql]
        self.assertEqual(len(pair_queries), 2)
        for sql in pair_queries:
            with self.subTest(query=sql):
                self.assertIn("AND (QueueName = concat('mecanica-', {{environment}}, '-', {{queue}}) OR QueueName = concat('mecanica-', {{environment}}, '-', {{queue}}, '-dlq'))", sql)
                self.assertIn("`cloud.account.id` = '121754142617'", sql)
                self.assertIn("`cloud.region` = 'us-east-1'", sql)
                self.assertIn('`deployment.environment.name` = {{environment}}', sql)
                self.assertIn("stat = 'Maximum'", sql)

    def test_rejects_the_two_sqs_in_concat_queries_observed_in_hom(self):
        fixed = "(QueueName = concat('mecanica-', {{environment}}, '-', {{queue}}) OR QueueName = concat('mecanica-', {{environment}}, '-', {{queue}}, '-dlq'))"
        broken = "QueueName IN (concat('mecanica-', {{environment}}, '-', {{queue}}), concat('mecanica-', {{environment}}, '-', {{queue}}, '-dlq'))"
        affected = [item for item in self.queries('integrations', 'Mensageria') if fixed in item['query']]
        self.assertEqual(len(affected), 2)
        for query in affected:
            original = query['query']
            with self.subTest(query=original):
                query['query'] = original.replace(fixed, broken)
                with self.assertRaisesRegex(ValueError, 'concat is unsupported inside IN'):
                    validate_dashboards(self.dashboards, 42)
            query['query'] = original

    def test_span_identity_uses_id_while_logs_keep_their_normalized_span_id(self):
        queries = [item['query'] for item in self.queries('integrations', 'Mensageria')]
        spans = [sql for sql in queries if 'FROM Span' in sql]
        logs = [sql for sql in queries if 'FROM Log' in sql]
        self.assertEqual(len(spans), 1)
        self.assertIn('`trace.id`, id, name', spans[0])
        self.assertNotIn('`span.id`', spans[0])
        self.assertTrue(any('`span.id`' in sql for sql in logs))
        validate_dashboards(self.dashboards, 42)

    def test_rejects_an_unknown_or_missing_span_identifier(self):
        query = next(item for item in self.queries('integrations', 'Mensageria') if 'FROM Span' in item['query'])
        original = query['query']
        for replacement, message in [('`span.id`, name', 'Span identifier is id'), ('name', 'missing Span id')]:
            with self.subTest(replacement=replacement):
                query['query'] = original.replace('id, name', replacement)
                with self.assertRaisesRegex(ValueError, message):
                    validate_dashboards(self.dashboards, 42)
        query['query'] = original


if __name__ == '__main__':
    unittest.main()
