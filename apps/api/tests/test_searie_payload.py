from types import SimpleNamespace

from django.core.exceptions import ValidationError
from django.test import SimpleTestCase

from matchmaking.searie.payload import build_searie_payload


def person(name, gender, birth_time):
    return SimpleNamespace(
        user=SimpleNamespace(get_full_name=lambda: name, username=name),
        gender=gender,
        time_of_birth=birth_time,
    )


class SeariePayloadTests(SimpleTestCase):
    def test_timed_payload_maps_petal_scores_and_orders_woman_first(self):
        owner = person('Dev', 'male', __import__('datetime').time(10, 30))
        target = person('Cara', 'female', __import__('datetime').time(8, 15))
        score = SimpleNamespace(
            user=owner,
            api_response={
                'total_relationship': 86, 'long_term': 86, 'waity': 118,
                'sex_rsc': 100, 'sex_total': 100, 'dealmaker_total': 4.5,
            },
            get_match_target=lambda: target,
        )

        payload = build_searie_payload(score, relationship_context='committed')

        self.assertEqual(payload['chart_type'], 'T')
        self.assertEqual(payload['person_a']['name'], 'Cara')
        self.assertEqual(payload['scores']['sizzle'], {'raw': 100, 'long_term': 100})
        self.assertEqual(payload['dealmaker_total'], 4.5)

    def test_untimed_payload_omits_timed_only_scores(self):
        owner = person('Cara', 'female', None)
        target = person('Dev', 'male', __import__('datetime').time(8, 15))
        score = SimpleNamespace(
            user=owner,
            api_response={
                'total_relationship': 65, 'compatibility': 42, 'durability': 110,
                'waity': 118, 'long_term': 86,
            },
            get_match_target=lambda: target,
        )

        payload = build_searie_payload(score, relationship_context='dating')

        self.assertEqual(payload['chart_type'], 'NT')
        self.assertEqual(payload['scores'], {
            'total_relationship': 65, 'compatibility': 42, 'durability': 110,
        })

    def test_missing_gender_is_rejected(self):
        score = SimpleNamespace(
            user=person('Cara', 'female', __import__('datetime').time(8, 15)),
            api_response={'total_relationship': 65},
            get_match_target=lambda: person('Unknown', '', __import__('datetime').time(8, 15)),
        )

        with self.assertRaises(ValidationError):
            build_searie_payload(score, relationship_context='dating')
