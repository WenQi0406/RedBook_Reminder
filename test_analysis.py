import json
import os
import unittest
from unittest.mock import patch

from analysis import (
    AnalysisResult,
    OllamaAnalysisProvider,
    OpenAICompatibleAnalysisProvider,
    create_analysis_provider,
)


SYNTHETIC_LISTINGS = (
    {
        'title': 'Sunnyvale studio ADU entire unit $1,950/month. Cats allowed. Full kitchen and stove available. Washer/dryer in unit.',
        'rent_amount': 1950,
        'pets': 'allowed',
        'cooking': 'allowed',
        'laundry': 'in_unit',
        'space_layout': 'studio',
        'space_housing_type': 'adu',
        'space_arrangement': 'entire_unit',
    },
    {
        'title': 'San Jose furnished 1B1B apartment entire unit $2,400/month. No pets. Kitchen use is not allowed. Laundry is shared.',
        'rent_amount': 2400,
        'pets': 'not_allowed',
        'cooking': 'not_allowed',
        'laundry': 'shared',
        'space_layout': '1b1b',
        'space_housing_type': 'apartment',
        'space_arrangement': 'entire_unit',
    },
    {
        'title': 'Cupertino private bedroom (not shared) in a house with roommates $1,800/month. Small dog considered with approval. Cooking allowed only with host approval. Laundry details not provided.',
        'rent_amount': 1800,
        'pets': 'conditional',
        'cooking': 'conditional',
        'laundry': 'unknown',
        'space_layout': 'room',
        'space_housing_type': 'house',
        'space_arrangement': 'private_room',
    },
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
    def test_synthetic_listing_expectations_use_supported_statuses(self):
        self.assertEqual([item['rent_amount'] for item in SYNTHETIC_LISTINGS], [1950, 2400, 1800])
        for item in SYNTHETIC_LISTINGS:
            self.assertIn(item['pets'], {'allowed', 'not_allowed', 'conditional', 'unknown'})
            self.assertIn(item['cooking'], {'allowed', 'not_allowed', 'conditional', 'unknown'})
            self.assertIn(item['laundry'], {'in_unit', 'shared', 'none', 'unknown'})
            self.assertIn(item['space_layout'], {'studio', '1b1b', '2b2b', 'room', 'unknown'})
            self.assertIn(item['space_housing_type'], {'adu', 'apartment', 'house', 'condo', 'unknown'})
            self.assertIn(item['space_arrangement'], {'entire_unit', 'private_room', 'shared_room', 'unknown'})

    def test_analysis_result_normalizes_unknown_values(self):
        result = AnalysisResult.from_payload({
            'rent': {'amount': '2000', 'currency': 'EUR', 'period': 'monthly', 'status': 'explicit', 'evidence': 1},
            'pets': {'status': 'maybe', 'evidence': '不确定'},
        })
        self.assertIsNone(result.rent_amount)
        self.assertEqual(result.rent_currency, 'unknown')
        self.assertEqual(result.pets_status, 'unknown')
        self.assertIn('租金待核实', result.summary(2000))

    def test_space_type_is_structured_and_shown_in_summary(self):
        result = AnalysisResult.from_payload({
            'space': {
                'layout': '1b1b',
                'housing_type': 'adu',
                'arrangement': 'entire_unit',
                'evidence': '1B1B ADU entire unit',
            }
        })
        self.assertEqual(result.space_layout, '1b1b')
        self.assertEqual(result.space_housing_type, 'adu')
        self.assertEqual(result.space_arrangement, 'entire_unit')
        self.assertIn('房型 1B1B · ADU · 整租', result.summary(2000))

    def test_provider_rejects_partial_rent_amount_from_model_evidence(self):
        response_payload = {'response': json.dumps({
            'rent': {'amount': 400, 'currency': 'USD', 'period': 'monthly', 'status': 'explicit', 'evidence': '400/month'},
            'pets': {'status': 'unknown', 'evidence': ''},
            'cooking': {'status': 'unknown', 'evidence': ''},
            'laundry': {'status': 'unknown', 'evidence': ''},
        })}
        with patch('analysis.urlopen', return_value=Response(response_payload)):
            result = OllamaAnalysisProvider(model='local-test').analyze('San Jose room $2,400/month')
        self.assertEqual(result.rent_status, 'unknown')
        self.assertIsNone(result.rent_amount)

    def test_ollama_provider_requests_json_schema(self):
        response_payload = {'response': json.dumps({
            'rent': {'amount': 2000, 'currency': 'USD', 'period': 'monthly', 'status': 'explicit', 'evidence': '$2,000'},
            'pets': {'status': 'conditional', 'evidence': 'small pets considered'},
            'cooking': {'status': 'allowed', 'evidence': 'kitchen available'},
            'laundry': {'status': 'in_unit', 'evidence': 'washer/dryer in unit'},
            'space': {'layout': '1b1b', 'housing_type': 'apartment', 'arrangement': 'entire_unit', 'evidence': '1B1B apartment entire unit'},
        })}
        with patch('analysis.urlopen', return_value=Response(response_payload)) as open_url:
            result = OllamaAnalysisProvider(model='local-test').analyze('Sunnyvale 1B1B apartment entire unit $2,000; washer/dryer in unit')
        request = open_url.call_args.args[0]
        body = json.loads(request.data.decode('utf-8'))
        self.assertEqual(request.full_url, 'http://127.0.0.1:11434/api/generate')
        self.assertEqual(body['model'], 'local-test')
        self.assertFalse(body['stream'])
        self.assertEqual(body['format']['type'], 'object')
        self.assertEqual(result.rent_amount, 2000)
        self.assertEqual(result.laundry_status, 'in_unit')
        self.assertEqual(result.space_layout, '1b1b')

    def test_openai_compatible_provider_is_extensible(self):
        response_payload = {'choices': [{'message': {'content': json.dumps({
            'rent': {'amount': None, 'currency': 'unknown', 'period': 'unknown', 'status': 'unknown', 'evidence': ''},
            'pets': {'status': 'unknown', 'evidence': ''},
            'cooking': {'status': 'unknown', 'evidence': ''},
            'laundry': {'status': 'shared', 'evidence': 'shared laundry'},
            'space': {'layout': 'room', 'housing_type': 'house', 'arrangement': 'private_room', 'evidence': 'private room house'},
        })}}]}
        with patch('analysis.urlopen', return_value=Response(response_payload)) as open_url:
            result = OpenAICompatibleAnalysisProvider(
                'http://provider.test', 'model-x', api_key_env='TEST_ANALYSIS_KEY'
            ).analyze('private room house listing with shared laundry')
        request = open_url.call_args.args[0]
        self.assertEqual(request.full_url, 'http://provider.test/v1/chat/completions')
        self.assertEqual(result.laundry_status, 'shared')
        self.assertEqual(result.space_arrangement, 'private_room')

    def test_body_analysis_preserves_total_split_and_lease_evidence(self):
        title = '东湾整套2B2B'
        body = '整套 $3,600/月。两人分摊每人约 $1,800/月。2027年2月1日可入住。租约到2027年7月31日。水电另计。有开放式厨房。'
        response = {'response': json.dumps({
            'rent': {'status': 'explicit', 'amount': 3600, 'currency': 'USD', 'period': 'monthly',
                     'evidence': '整套 $3,600/月'},
            'space': {'layout': '2b2b', 'arrangement': 'entire_unit', 'evidence': title},
            'cooking': {'status': 'allowed', 'evidence': '有开放式厨房'},
            'details': {'per_person_monthly_usd': 1800, 'per_person_evidence': '每人约 $1,800/月',
                        'move_in': '2027年2月1日可入住', 'lease_end': '租约到2027年7月31日',
                        'utilities': '水电另计'},
        })}
        with patch('analysis.urlopen', return_value=Response(response)) as request:
            result = OllamaAnalysisProvider().analyze(title, body)
        payload = json.loads(request.call_args.args[0].data)
        self.assertIn(body, payload['prompt'])
        self.assertIn('details', payload['format']['required'])
        summary = result.summary(2000)
        self.assertEqual(result.cooking_status, 'unknown')
        for phrase in ('2B2B · 整租', '$3,600/月', '每人约 $1,800/月', '2027年2月1日',
                       '2027年7月31日', '水电另计'):
            self.assertIn(phrase, summary)
        self.assertEqual(AnalysisResult.from_dict(result.to_dict()), result)

    def test_provider_factory_is_disabled_by_default(self):
        self.assertIsNone(create_analysis_provider({}))
        self.assertEqual(create_analysis_provider({'enabled': True, 'provider': 'ollama'}).provider_name, 'ollama')
        with self.assertRaises(ValueError):
            create_analysis_provider({'enabled': True, 'provider': 'not-supported'})

    @unittest.skipUnless(os.getenv('BAYRENT_RUN_OLLAMA_TEST') == '1', 'set BAYRENT_RUN_OLLAMA_TEST=1 for local model test')
    def test_local_ollama_classifies_synthetic_listings(self):
        provider = OllamaAnalysisProvider(model=os.getenv('BAYRENT_OLLAMA_MODEL', 'gemma3:4b'), timeout=180)
        for listing in SYNTHETIC_LISTINGS:
            with self.subTest(title=listing['title']):
                result = provider.analyze(listing['title'])
                self.assertEqual(result.rent_status, 'explicit')
                self.assertEqual(result.rent_amount, listing['rent_amount'])
                self.assertEqual(result.pets_status, listing['pets'])
                self.assertEqual(result.cooking_status, listing['cooking'])
                self.assertEqual(result.laundry_status, listing['laundry'])
                self.assertEqual(result.space_layout, listing['space_layout'])
                self.assertEqual(result.space_housing_type, listing['space_housing_type'])
                self.assertEqual(result.space_arrangement, listing['space_arrangement'])
                self.assertTrue(result.rent_evidence or result.pets_evidence or result.cooking_evidence)


if __name__ == '__main__':
    unittest.main()
