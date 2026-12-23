import json
import unittest
from unittest.mock import patch

from analysis import (
    AnalysisResult,
    OllamaAnalysisProvider,
    OpenAICompatibleAnalysisProvider,
    create_analysis_provider,
)


class Response:
    def __init__(self, payload):
        self.payload = json.dumps(payload).encode('utf-8')

    def __enter__(self):
        return self

    def __exit__(self, *_):
        return False

    def read(self):
        return self.payload


class AnalysisTests(unittest.TestCase):
    def test_analysis_result_normalizes_unknown_values(self):
        result = AnalysisResult.from_payload({
            'rent': {'amount': '2000', 'currency': 'EUR', 'period': 'monthly', 'status': 'explicit', 'evidence': 1},
            'pets': {'status': 'maybe', 'evidence': '不确定'},
        })
        self.assertIsNone(result.rent_amount)
        self.assertEqual(result.rent_currency, 'unknown')
        self.assertEqual(result.pets_status, 'unknown')
        self.assertIn('租金待核实', result.summary(2000))

    def test_ollama_provider_requests_json_schema(self):
        response_payload = {'response': json.dumps({
            'rent': {'amount': 2000, 'currency': 'USD', 'period': 'monthly', 'status': 'explicit', 'evidence': '$2,000'},
            'pets': {'status': 'conditional', 'evidence': 'small pets considered'},
            'cooking': {'status': 'allowed', 'evidence': 'kitchen available'},
            'laundry': {'status': 'in_unit', 'evidence': 'washer/dryer in unit'},
        })}
        with patch('analysis.urlopen', return_value=Response(response_payload)) as open_url:
            result = OllamaAnalysisProvider(model='local-test').analyze('Sunnyvale $2,000')
        request = open_url.call_args.args[0]
        body = json.loads(request.data.decode('utf-8'))
        self.assertEqual(request.full_url, 'http://127.0.0.1:11434/api/generate')
        self.assertEqual(body['model'], 'local-test')
        self.assertFalse(body['stream'])
        self.assertEqual(body['format']['type'], 'object')
        self.assertEqual(result.rent_amount, 2000)
        self.assertEqual(result.laundry_status, 'in_unit')

    def test_openai_compatible_provider_is_extensible(self):
        response_payload = {'choices': [{'message': {'content': json.dumps({
            'rent': {'amount': None, 'currency': 'unknown', 'period': 'unknown', 'status': 'unknown', 'evidence': ''},
            'pets': {'status': 'unknown', 'evidence': ''},
            'cooking': {'status': 'unknown', 'evidence': ''},
            'laundry': {'status': 'shared', 'evidence': 'shared laundry'},
        })}}]}
        with patch('analysis.urlopen', return_value=Response(response_payload)) as open_url:
            result = OpenAICompatibleAnalysisProvider(
                'http://provider.test', 'model-x', api_key_env='TEST_ANALYSIS_KEY'
            ).analyze('listing')
        request = open_url.call_args.args[0]
        self.assertEqual(request.full_url, 'http://provider.test/v1/chat/completions')
        self.assertEqual(result.laundry_status, 'shared')

    def test_provider_factory_is_disabled_by_default(self):
        self.assertIsNone(create_analysis_provider({}))
        self.assertEqual(create_analysis_provider({'enabled': True, 'provider': 'ollama'}).provider_name, 'ollama')
        with self.assertRaises(ValueError):
            create_analysis_provider({'enabled': True, 'provider': 'not-supported'})


if __name__ == '__main__':
    unittest.main()
