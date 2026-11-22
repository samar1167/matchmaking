from unittest.mock import Mock, patch
from decimal import Decimal

from django.test import SimpleTestCase, override_settings

from matchmaking.searie.service import reply


@override_settings(
    ANTHROPIC_API_KEY='test-key',
    ANTHROPIC_MODEL='test-model',
    ANTHROPIC_SUMMARY_MODEL='test-summary-model',
    SEARIE_MODEL_PRICING={'test-model': {'input': 3, 'output': 15}},
    SEARIE_INITIAL_MAX_TOKENS=450,
    SEARIE_REPLY_MAX_TOKENS=350,
    SEARIE_SUMMARY_MAX_TOKENS=300,
    SEARIE_TIMEOUT_SECONDS=10,
)
class SearieServiceTests(SimpleTestCase):
    @patch('matchmaking.searie.service.requests.post')
    def test_reply_uses_static_and_automatic_prompt_caching(self, post):
        response = Mock(ok=True)
        response.json.return_value = {
            'content': [{'type': 'text', 'text': 'A reading.'}],
            'usage': {
                'input_tokens': 100,
                'cache_read_input_tokens': 90,
                'cache_creation_input_tokens': 10,
                'output_tokens': 20,
            },
        }
        post.return_value = response

        result = reply(
            couple={'chart_type': 'T'},
            history=[{'role': 'user', 'content': 'Give me my reading.'}],
            summary='The user is considering a long-distance relationship.',
        )

        body = post.call_args.kwargs['json']
        self.assertEqual(result.text, 'A reading.')
        self.assertEqual(result.cache_read_input_tokens, 90)
        self.assertEqual(result.estimated_cost_usd, Decimal('0.0006645'))
        self.assertEqual(body['cache_control'], {'type': 'ephemeral'})
        self.assertEqual(body['system'][0]['cache_control'], {'type': 'ephemeral'})
        self.assertEqual(body['system'][1]['cache_control'], {'type': 'ephemeral'})
        self.assertIn('Timed headline scores', body['system'][1]['text'])
        self.assertNotIn('cache_control', body['system'][2])
        self.assertEqual(body['system'][3]['text'].split('\n', 1)[0], '## Conversation memory')

    @patch('matchmaking.searie.service.requests.post')
    def test_reply_adds_detail_module_only_when_payload_has_detail(self, post):
        response = Mock(ok=True)
        response.json.return_value = {
            'content': [{'type': 'text', 'text': 'A reading.'}], 'usage': {},
        }
        post.return_value = response

        reply(
            couple={'chart_type': 'T', 'scores': {'karmic_glue': {'grid': {'craving': {}}}}},
            history=[{'role': 'user', 'content': 'Give me my reading.'}],
        )

        system = post.call_args.kwargs['json']['system']
        self.assertEqual(len(system), 3)
        self.assertIn('Karmic Glue grid detail', system[1]['text'])
        self.assertEqual(system[1]['cache_control'], {'type': 'ephemeral'})
        self.assertTrue(system[2]['text'].startswith('## This couple'))

    @patch('matchmaking.searie.service.requests.post')
    def test_reply_selects_not_timed_headline_rules(self, post):
        response = Mock(ok=True)
        response.json.return_value = {
            'content': [{'type': 'text', 'text': 'A reading.'}], 'usage': {},
        }
        post.return_value = response

        reply(
            couple={'chart_type': 'NT', 'scores': {'compatibility': 58, 'durability': 64}},
            history=[{'role': 'user', 'content': 'Give me my reading.'}],
        )

        system = post.call_args.kwargs['json']['system']
        self.assertIn('Not-Timed headline scores', system[1]['text'])
        self.assertNotIn('# Timed headline scores', system[1]['text'])
